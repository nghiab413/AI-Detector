# Đặc tả Sản phẩm — AIDetector v2 (`docs/specs/01-product-spec.md`)

## 1. Tầm nhìn & Phạm vi sản phẩm

**AIDetector v2** phát triển từ công cụ kiểm tra đơn lẻ (v1) thành **nền tảng thu nộp, phân tích khả năng tạo sinh bởi AI, kiểm tra tương đồng/đạo văn và kiểm duyệt nội dung** dành cho trường học, giảng viên, nhóm nghiên cứu, tòa soạn và tổ chức quản trị nội dung.

Hệ thống hỗ trợ **ảnh** (`JPEG`, `PNG`, `WebP`) và **tài liệu** (`PDF`, `DOCX`), tổ chức theo cấu trúc **Workspace → Campaign (Đợt nộp) → Documents & Versions**, cung cấp:
1. **Phát hiện nội dung do AI tạo sinh (AI-only v2)**: trả về `% khả năng do AI tạo` (`ai_probability`), `confidence`, bằng chứng tín hiệu giải thích (cây EXIF/XMP có cấu trúc, C2PA, FFT, ELA phục vụ bằng chứng AI, tín hiệu văn bản, DeepSeek judge & `suspicious_spans`), **so sánh các phiên bản**, **chạy lại phân tích**, **Revision Advisor** (gợi ý cải thiện tính nguyên bản/minh bạch) và **Chatbot SSE** giải thích theo ngữ cảnh.
2. **Kiểm tra tương đồng / đạo văn (`similarity_score`)**: trục đánh giá **độc lập hoàn toàn** với trục AI, đối chiếu văn bản (5-word k-shingle + winnowing + trích đoạn trùng khớp chính xác) và ảnh (pHash/dHash + SHA-256) trong workspace, thư viện mẫu tham chiếu (Reference Library) và liên workspace có bật opt-in (che danh tính).
3. **Quản lý thu nộp & kiểm duyệt**: Lịch đợt nộp (Calendar kiểu Google Calendar), thư mục/nhãn/tìm kiếm nâng cao, chống trùng SHA-256, thùng rác 30 ngày, quy trình **Duyệt / Gắn cờ / Ghi chú vị trí / Kháng cáo**, **Link chia sẻ bảo mật (`/r/{token}`)**, **Xuất PDF có QR xác thực (`/verify/{code}`)**, **CSV/XLSX**, **API Keys & Webhooks**, **Thông báo realtime (SSE + Email)** và **Admin Console / Analytics / Audit Log bất biến**.

> **Nguyên tắc trung thực khoa học (bắt buộc trên mọi màn hình & báo cáo)**:
> - Mọi điểm số (`ai_probability`, `similarity_score`) đều là **ước lượng xác suất / bằng chứng đối chiếu kỹ thuật, KHÔNG phải bằng chứng pháp lý**.
> - Luôn hiển thị `confidence`, `limitations` và ngữ cảnh tín hiệu; **không** dùng câu chữ khẳng định tuyệt đối (*"100% do AI"*, *"chắc chắn đạo văn"*).

---

## 2. Phạm vi ĐÃ GỠ BỎ & Ngoài phạm vi (v2)

| Hạng mục | Trạng thái trong v2 | Lý do |
|---|---|---|
| **Phát hiện chỉnh sửa ảnh/tài liệu (`manipulation`)** | **ĐÃ GỠ BỎ HOÀN TOÀN** | v2 tập trung vào phát hiện AI + tương đồng/kiểm duyệt. Gỡ bỏ hoàn toàn `manipulation_probability`, gauge *"% chỉnh sửa"*, `img_copy_move`, `img_double_jpeg`, `img_metadata_edit`, `img_noise_inconsistency` và việc dùng tracked changes DOCX làm điểm chỉnh sửa. |
| Gợi ý lách/vượt bộ phát hiện AI (*"humanizer"*) | **CẤM TUYỆT ĐỐI** | Revision Advisor chỉ đưa gợi ý tăng tính nguyên bản, trích dẫn nguồn, tự phản biện và minh bạch; không viết lại toàn bài hộ người dùng. |
| Phân tích video, âm thanh, mã nguồn | Ngoài phạm vi v2 | Giữ ổn định đường ống ảnh (`JPEG/PNG/WebP`) và tài liệu (`PDF/DOCX`). |
| Huấn luyện mô hình ML/DL nội bộ nặng | Ngoài phạm vi v2 | Giữ triển khai nhẹ bằng Docker Compose (forensics cục bộ + winnowing/imagehash + DeepSeek API). |

---

## 3. Vai trò người dùng (Personas)

Chi tiết phân quyền nằm ở `docs/specs/10-rbac-policy.md`.

| Vai trò | Phạm vi | Nhu cầu chính |
|---|---|---|
| **Admin** (`system_role=admin`) | Toàn hệ thống | Quản trị tài khoản, theo dõi chỉ số toàn hệ thống, cấu hình ngưỡng/chính sách động (`system_settings`), tra cứu `audit_logs` bất biến; chỉ xem nội dung bài nộp khi cần xử lý sự cố và **bắt buộc ghi audit log**. |
| **Reviewer / Workspace Owner** (`role=reviewer`, owner có `is_owner=true`) | Theo Workspace | Tạo/quản trị Workspace & Campaign, xếp lịch trên Calendar, mời thành viên, quản lý Reference Library, kiểm duyệt bài nộp (Duyệt/Từ chối/Ghi chú/Xử lý kháng cáo), xem cờ trùng lặp giữa các tác giả, xuất báo cáo PDF/CSV/XLSX, tạo Share Link, thiết lập Webhooks. |
| **Author** (`role=author`) | Theo Workspace | Nộp tài liệu/ảnh vào Campaign đang mở, nộp phiên bản mới (Version), xem báo cáo AI/Similarity của bài mình, xem Revision Advisor, chat với trợ lý AI, phản hồi ghi chú công khai, gửi kháng cáo khi bị từ chối, quản lý bài nộp trong thư mục/thùng rác cá nhân. |
| **Member** (`role=member`) | Theo Workspace | Xem danh sách đợt nộp, tài liệu và báo cáo được chia sẻ trong phạm vi workspace (không có quyền duyệt hoặc chỉnh sửa cấu hình). |
| **Guest** (`role=guest`) | Theo Workspace (hạn chế) | Chỉ đọc các tài liệu/báo cáo được cấp quyền tối thiểu trong workspace. |
| **Anonymous Viewer** | Công khai có kiểm soát | Không có tài khoản; chỉ xem báo cáo qua **Secure Public Link** (`/r/{token}`) hoặc xác thực tính toàn vẹn báo cáo PDF qua `/verify/{code}`. |

---

## 4. Nhóm yêu cầu chức năng (FR) v2

| Mã | Nhóm tính năng | Spec chi tiết |
|---|---|---|
| **FR-01** | Xác thực v2 (Đăng ký, đăng nhập Argon2id + JWT/Refresh rotation, xác minh email, quên mật khẩu, OAuth Google/Facebook PKCE, hồ sơ, avatar strip EXIF, lịch sử đăng nhập) | `04-api-spec.md`, `06-security-spec.md` |
| **FR-02** | RBAC Policy Engine tập trung (deny-by-default, `system_role` × `workspace_role`, bảo vệ IDOR, audit admin đọc bài nộp) | `10-rbac-policy.md` |
| **FR-03** | Quản trị Workspace & thành viên (CRUD, chuyển quyền Owner, bảo vệ Owner cuối cùng, mời qua email & mã mời) | `11-workspace-campaign.md` |
| **FR-04** | Quản trị Campaign / Đợt nộp (trạng thái `draft/open/closed/archived`, chính sách MIME/dung lượng, ngưỡng gắn cờ AI & Similarity, nộp muộn `late`) | `11-workspace-campaign.md` |
| **FR-05** | Calendar quản lý đợt nộp (Month/Week/Day/Agenda, kéo thả & thay đổi hạn có `If-Match`/ETag `409`, múi giờ `Asia/Ho_Chi_Minh`, phân quyền sửa/xem) | `17-calendar.md` |
| **FR-06** | Quản lý Documents, Versions, Folders, Tags, Dedupe SHA-256, Thùng rác 30 ngày, Copy/Cut/Paste & Phím tắt (`HotkeyManager`) | `12-documents-versions.md` |
| **FR-07** | Hàng đợi tác vụ (`jobs`), Realtime SSE (`/api/v1/events/stream` có `Last-Event-ID` & fallback polling) & Hệ thống Thông báo (in-app + email) | `16-notifications-admin-audit.md` |
| **FR-08** | Phân tích AI-only v2 (gỡ hoàn toàn `manipulation`, cây EXIF/XMP có cấu trúc ẩn GPS với author, ảnh ELA hỗ trợ AI, Re-run, Compare versions) | `05-detection-spec.md` |
| **FR-09** | Revision Advisor & Chatbot SSE (gợi ý cải thiện tính nguyên bản/minh bạch chống né detector; chatbot SSE theo báo cáo AI & Similarity) | `05-detection-spec.md`, `04-api-spec.md` |
| **FR-10** | Kiểm tra Tương đồng / Đạo văn (5-word k-shingle + winnowing, exact span alignment, pHash/dHash ảnh, Reference Library, cross-workspace opt-in che danh tính) | `13-similarity-spec.md` |
| **FR-11** | Quy trình Kiểm duyệt & Kháng cáo (state machine nộp bài, hàng đợi review, quyết định Duyệt/Từ chối bắt buộc lý do, ghi chú nội bộ vs công khai theo vị trí, kháng cáo có đính kèm & khóa kết quả `final`) | `14-review-appeal.md` |
| **FR-12** | Chia sẻ bảo mật (`/r/{token}` có mật khẩu/TTL/giới hạn lượt xem/ẩn danh), Xuất PDF+QR (`/verify/{code}`), CSV/XLSX chống formula injection | `15-sharing-export-api.md` |
| **FR-13** | Tích hợp lập trình viên: Personal API Keys (`ak_...` có scope/TTL) & Webhooks (chống SSRF, ký HMAC-SHA256, retry & delivery log) | `15-sharing-export-api.md` |
| **FR-14** | Admin Console, Analytics Dashboard (theo phạm vi quyền), Audit Log bất biến (`before/after` redacted) & Cấu hình động (`system_settings`) | `16-notifications-admin-audit.md` |
| **FR-15** | Giao diện Frontend chuẩn Stitch (S00–S14, dark/light mode, tiếng Việt đầy đủ, responsive, WCAG AA, không CDN/inline script) | `Prompts/INTEGRATION.md`, `Prompts/00-design-system.md` |

---

## 5. Yêu cầu phi chức năng (NFR)

| Mã | Hạng mục | Chỉ tiêu mục tiêu |
|---|---|---|
| **NFR-01** | Kiến trúc | Bắt buộc tuân thủ 4 tầng (`routes → controllers → services → repositories`), kiểm tra tự động bằng `import-linter` + AST test trong `make lint`. |
| **NFR-02** | Bảo mật | Đáp ứng toàn bộ mục 5 & 8 trong `AGENTS.md` và `06-security-spec.md`; 0 cảnh báo Critical/High từ `bandit`/`trivy`/`gitleaks`. |
| **NFR-03** | Hiệu năng | API đọc chuẩn P95 < 250 ms; tiếp nhận upload + enqueue < 500 ms; Similarity khớp 1.000 tài liệu < 3 giây/bài; hệ thống chịu 200 job đồng thời không nghẽn mail/export nhờ tách 2 hàng đợi `analysis` và `default`. |
| **NFR-04** | Khả dụng & Khả năng phục hồi | SSE tự nối lại bằng `Last-Event-ID`, fallback polling khi mạng gián đoạn; DeepSeek lỗi có circuit breaker & giải thích dự phòng; mọi thao tác xóa vào Trash 30 ngày trước khi hủy vĩnh viễn. |
| **NFR-05** | Khả năng tiếp cận & Ngôn ngữ | Giao diện tiếng Việt chuẩn (font Inter tự host có đủ dấu), hỗ trợ bàn phím (Calendar, Hotkeys, Modal), đạt **WCAG 2.1 AA** (kiểm chứng Axe Playwright). |
| **NFR-06** | Chất lượng & Kiểm thử | Backend coverage ≥ 85% toàn cục, ≥ 95% cho `auth`, `policy`, `storage`, `webhook`; 7 hành trình E2E Playwright v2 xanh qua Nginx HTTPS. |
