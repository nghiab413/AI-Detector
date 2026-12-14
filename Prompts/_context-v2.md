# BỐI CẢNH CHUNG v2 (đọc đầu tiên trong mọi phase)

## 1. Sản phẩm
Nền tảng web **thu nhận & kiểm duyệt bài nộp**: giảng viên/ban tổ chức tạo **Workspace** (phòng ban/lớp), mở **đợt thu nhận (Campaign)**; tác giả nộp **ảnh/PDF/DOCX**; hệ thống ước lượng **% khả năng do AI tạo**, **đối chiếu tương đồng/đạo văn**, giải thích, đề xuất chỉnh sửa; **Reviewer** duyệt, ghi chú, xử lý khiếu nại; có chia sẻ, xuất báo cáo, API/Webhook, thông báo, thống kê, audit.
Nền: repo hiện có `nghiab413/AI-Detector` (xem `00-repo-audit.md`). **Tái sử dụng, không viết lại từ đầu.**

## 2. Quyết định cố định
| Hạng mục | Quyết định |
|---|---|
| Backend | Giữ **Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy 2 async + Alembic** (không đổi sang Node/Express). Kiến trúc 4 tầng ánh xạ sang Python (mục 3) |
| AI core | Vẫn là **worker tách biệt** giao tiếp qua **Redis queue (arq)** + kết quả ghi DB/RustFS; API **không bao giờ** chạy forensics/NLP nặng trong request |
| Frontend | React 19 + TS + Vite + Tailwind v4 + TanStack Query + Zod. **Giao diện thiết kế bằng Google Stitch**, chuyển thành React theo `stitch/INTEGRATION.md` |
| LLM | DeepSeek (chỉ văn bản/JSON, chỉ gọi từ backend/worker, key không rời backend) |
| DB / Storage / Proxy | PostgreSQL 16 (+ `pg_trgm`), RustFS (private, presigned), Nginx, Redis |
| Mail | SMTP qua `aiosmtplib`; dev dùng **Mailpit** (service trong compose); prod cấu hình bằng secret |
| Realtime | SSE (đã có hạ tầng) + polling dự phòng |

## 3. Kiến trúc 4 tầng (bắt buộc, có kiểm tra tự động)
```
Routes  →  Controllers  →  Services  →  Repositories/Models
(routes/)  (controllers/)  (services/)   (repositories/, models/)
```
- **routes/**: chỉ khai báo path, `response_model`, dependency (auth, rate limit), gọi **đúng một** hàm controller. Cấm import `sqlalchemy`, `forensics`, `workers`, `boto3/aioboto3`, `httpx`.
- **controllers/**: nhận DTO Pydantic đã validate, kiểm tra **quyền (policy)**, điều phối nhiều service, quản lý transaction, map sang response DTO. Không chứa SQL, không gọi AI.
- **services/**: nghiệp vụ thuần (không biết HTTP). Gọi repositories, storage, queue, deepseek. Không `import fastapi`.
- **repositories/**: nơi **duy nhất** có truy vấn SQL; luôn nhận ngữ cảnh truy cập (`user_id`, `workspace_id`) để lọc; không commit.
- **Kiểm tra**: dùng `import-linter` (contracts trong `pyproject.toml`) + test AST chặn vi phạm; chạy trong `make lint`.
- **Giao tiếp AI**: controller/service chỉ **enqueue job**; worker (`workers/`) mới gọi `forensics/`, `similarity/`, `deepseek`. Kết quả quay về qua DB + Redis pub/sub → SSE.

## 4. RBAC
- **Global role** (`users.system_role`): `admin` | `user`.
- **Workspace role** (`workspace_members.role`): `reviewer` | `author` | `member` | `guest`. Người tạo workspace là `reviewer` kèm cờ `is_owner=true` (quản lý thành viên/mã mời/xoá workspace).
- **guest**: chỉ xem tài nguyên được chia sẻ/cho phép (read-only); khách chưa đăng nhập chỉ xem qua **Secure Public Link**.
- Ma trận quyền khai báo trong **một file policy** (`app/core/policy.py`: `Permission` enum + bảng role→permission), **deny-by-default**, test tham số hoá cho toàn ma trận.

| Quyền | admin | reviewer (owner) | reviewer | author | member | guest |
|---|---|---|---|---|---|---|
| Quản lý hệ thống/user/settings/audit toàn cục | ✔ | – | – | – | – | – |
| Tạo/sửa/xoá workspace, mã mời, đổi role thành viên | ✔ | ✔ | – | – | – | – |
| Mời thành viên | ✔ | ✔ | ✔ | – | – | – |
| Tạo/sửa campaign, lịch, ngưỡng | ✔ | ✔ | ✔ | – | – | – |
| Nộp bài / nộp lại phiên bản / khiếu nại bài của mình | – | – | – | ✔ | – | – |
| Xem bài của mình, kết quả, chat giải thích | – | – | – | ✔ | ✔ (bài của mình) | – |
| Xem toàn bộ bài trong workspace, review queue, duyệt/ghi chú, chốt khiếu nại | ✔ | ✔ | ✔ | – | – | – |
| Re-run analysis | ✔ | ✔ | ✔ | – | – | – |
| Tạo share link / export | ✔ | ✔ | ✔ | (bài của mình) | – | – |
| Xem nội dung được chia sẻ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ (read-only) |
Admin truy cập dữ liệu người dùng phải **ghi audit** mọi lần đọc nội dung bài.

## 5. Phạm vi phát hiện (THAY ĐỔI so với v1)
- **Bỏ hoàn toàn** phát hiện chỉnh sửa: không còn `manipulation_probability`, gauge "% chỉnh sửa", tín hiệu `img_copy_move`, `img_double_jpeg`, `img_metadata_edit`, `img_noise_inconsistency`, và phần "tracked changes = dấu hiệu chỉnh sửa". `target_axis` chỉ còn `ai`.
- **Giữ** cho trục AI: `img_ai_metadata_sig`, `img_c2pa`, `img_frequency_spectrum`, **ELA** (chỉ như *bằng chứng mức lỗi nén phục vụ ước lượng AI* + sinh ảnh ELA lưu riêng), cây **EXIF/XMP**; tài liệu: metadata tác giả/phần mềm, cấu trúc văn bản, text signals, DeepSeek-judge, span nghi ngờ.
- **Thêm** `similarity` (đối chiếu đạo văn) là **trục riêng**, không trộn vào `ai_probability`.
- **Thêm** đề xuất chỉnh sửa để tăng tính nguyên bản (mục 7).
- Luôn hiển thị: *"Kết quả là ước lượng, không phải bằng chứng; trùng khớp ≠ đạo văn; cần reviewer đánh giá."*

## 6. Quy tắc nghiệp vụ chốt sẵn
- **Trạng thái bài nộp**: `submitted → scanning → pending_review | flagged → approved | rejected → appealed → (approved | rejected)=final`. Vượt ngưỡng AI (mặc định 70%) hoặc ngưỡng tương đồng → cờ đỏ `flagged` + vào hàng chờ duyệt thủ công. Ngưỡng cấu hình theo campaign.
- **Campaign**: `start_at ≤ deadline ≤ end_at` (UTC trong DB, hiển thị theo múi giờ người dùng, mặc định Asia/Ho_Chi_Minh). Nộp sau `deadline` → đánh dấu `late` cho tới `end_at`; sau `end_at` → từ chối.
- **Dedupe SHA-256**: cùng tác giả + cùng campaign + cùng hash → chặn; khác tác giả cùng hash → chấp nhận nhưng gắn cờ "tệp trùng khớp" cho reviewer (**không** tiết lộ danh tính người kia cho tác giả). Không dùng chung object vật lý giữa người dùng.
- **Thùng rác**: soft delete 30 ngày, khôi phục, xoá vĩnh viễn = xoá DB + object RustFS + derived artifacts + fingerprints; cron dọn.
- **Đối chiếu đạo văn**: mặc định chỉ trong **cùng workspace**; liên workspace chỉ khi workspace bật `allow_cross_workspace_matching`, và kết quả liên workspace **chỉ hiện %/metadata đã che**, không lộ nội dung.
- **Đề xuất chỉnh sửa**: gợi ý *tăng tính nguyên bản & minh bạch* (thêm phân tích cá nhân, ví dụ cụ thể, trích dẫn nguồn, ghi rõ phần dùng công cụ AI, cung cấp bản nháp/file nguồn). **Không** đưa mẹo né phát hiện, không tự viết lại hộ toàn bài.
- **Bí mật/IDOR/CSP/rate limit** giữ nguyên chuẩn v1 (xem `docs/specs/06-security-spec.md`): sai quyền → 404 với tài nguyên không thuộc phạm vi.

## 7. Bảo mật bổ sung cho v2
- OAuth: Authorization Code + **PKCE**, `state` + `nonce`, redirect URI allowlist, xác minh `id_token` (Google), không tự liên kết tài khoản bằng email chưa xác minh (Facebook).
- Reset password: token ngẫu nhiên ≥ 256-bit, lưu băm, một lần dùng, hạn 15 phút, phản hồi không lộ email tồn tại, thu hồi mọi refresh token sau đổi mật khẩu.
- API key: chỉ lưu băm + prefix, scope, hạn dùng, rate limit riêng. Webhook: **chống SSRF** (https, chặn IP nội bộ/loopback/link-local/metadata, resolve-and-pin), ký HMAC-SHA256 + timestamp, retry có backoff.
- Share link: token ≥ 256-bit (lưu băm), mật khẩu Argon2, hết hạn, giới hạn lượt xem (đếm nguyên tử), ẩn người nộp, `noindex`, thu hồi được.
- CSV/XLSX: chống formula injection (`= + - @`). PDF: không nhúng nội dung người dùng chưa làm sạch.
- Audit log: bất biến (chặn UPDATE/DELETE bằng quyền/trigger), lưu `before/after` đã che dữ liệu nhạy cảm.

## 8. Quy ước làm việc
- Một phase mỗi lần; lập kế hoạch trước, chờ duyệt; mọi thay đổi kèm test; `make test` và `make lint` xanh.
- Mỗi phase có phần **Frontend slice**: lấy màn hình Stitch tương ứng trong `frontend/design/stitch/`, chuyển thành React theo `stitch/INTEGRATION.md`, nối API thật.
- Migration Alembic mới cho mọi thay đổi schema; không sửa migration cũ.
- Kết thúc phase: báo cáo file thay đổi, lệnh chạy, kết quả test, rủi ro còn lại; cập nhật `CHANGELOG.md`.
