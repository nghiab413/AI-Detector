# Kế hoạch Kiểm thử — AIDetector v2 (`docs/specs/07-test-plan.md`)

## 1. Chiến lược & Nguyên tắc kiểm thử v2

- **Lệnh chạy duy nhất**: `make test` chạy toàn bộ kiểm thử Backend (`pytest --cov=app`) và Frontend (`vitest run`); `make lint` chạy kiểm tra tĩnh, kiểu, **kiến trúc 4 tầng (`import-linter` + AST)** và **route-permission scanner**.
- **4 nhóm test bắt buộc cho mọi endpoint**: (1) Happy path, (2) Lỗi nghiệp vụ/validation, (3) Phân quyền RBAC & IDOR (ngoài workspace → `404`; sai vai trò → `403`), (4) Đầu vào độc hại/biên.
- **PostgreSQL thật & Fake External Clients**: Không mock DB cho phân quyền, migration, race condition hay immutability của `audit_logs`. Không gọi DeepSeek/Google/Facebook/SMTP ngoài thật trong CI — dùng `FakeDeepSeekClient`, `FakeOAuthProvider`, `FakeWebhookTransport` và Mailpit.
- **Ngưỡng Coverage**: Backend **≥ 85%** toàn cục; các module `auth`, `policy` (RBAC), `storage`, `webhook` (SSRF) **≥ 95%**.

---

## 2. Danh mục Bộ kiểm thử bắt buộc theo Phase v2

| Mã nhóm | Phạm vi | Loại test | Ca kiểm thử trọng điểm |
|---|---|---|---|
| **TC-ARCH** | Kiến trúc 4 tầng (Phase 1+) | Static / AST (`make lint` & `pytest`) | `lint-imports` xác nhận `routes → controllers → services → repositories`; AST check cấm `routes` import `sqlalchemy`/`forensics`/`similarity`/`workers`/`httpx`; cấm `services` import `fastapi`; cấm `repositories` gọi `.commit()`. |
| **TC-RBAC** | Policy Engine (Phase 2+) | Unit + Integration (PG thật) | Bảng parametrized toàn bộ ma trận `system_role × workspace_role × Permission`; Route scanner xác nhận 100% endpoint FastAPI có `require(...)` hoặc `@public_endpoint`; IDOR cross-workspace trả `404`; Admin đọc bài nộp tạo bản ghi `audit_logs`. |
| **TC-AUTH2** | Auth v2, OAuth, Profile (Phase 3) | Integration (PG + Redis + Mailpit) | Đăng ký + xác minh email (đọc token qua Mailpit API); Quên mật khẩu (`202` chống liệt kê, single-use, hết hạn 15m, thu hồi mọi refresh family); OAuth Google/Facebook (PKCE mismatch → 400, state replay → 400, Facebook email chưa verify không auto-link); Avatar upload xác nhận EXIF GPS bị strip hoàn toàn. |
| **TC-WSCAMP** | Workspace, Invite, Campaign (Phase 4) | Integration (PG thật) | Chặn xóa/hạ cấp Owner cuối cùng; Transfer ownership; Race test 10 request đồng thời chấp nhận mã mời `max_uses=1` → đúng 1 thành công, 9 thất bại; Campaign `start ≤ deadline ≤ end`; Nộp giữa `deadline..end` gắn `is_late=true`; Nộp sau `end_at` bị từ chối `400`. |
| **TC-CAL** | Calendar (Phase 5) | Integration + FE Vitest | `GET /calendar/events` đúng múi giờ `Asia/Ho_Chi_Minh` qua ranh giới ngày UTC; `PATCH /campaigns/{id}/schedule` với `If-Match` cũ trả `409 Conflict`; Author/Member kéo thả bị chặn `403`. |
| **TC-DOC** | Documents, Versions, Dedupe, Trash, Hotkeys (Phase 6) | Integration + FE Vitest | Upload đa tệp; Dedupe cùng tác giả+campaign bị chặn `409`; Dedupe khác tác giả được chấp nhận, tạo physical object RustFS riêng, cờ trùng chỉ hiện cho Reviewer (ẩn với Author); Folder cycle/depth > 5 bị chặn; Trash soft delete → restore → purge xóa sạch DB + RustFS + fingerprints; Copy/Cut/Paste; `HotkeyManager` không kích hoạt khi focus trong `<input>`. |
| **TC-JOBSSE** | Jobs 2 hàng đợi, SSE & Notifications (Phase 7) | Integration + Load test | Bơm 200 job `analysis` đồng thời và kiểm tra job `default` (mail/export) vẫn hoàn tất nhanh không bị đói tài nguyên; SSE `/events/stream` đẩy `job.completed`, hỗ trợ nối lại `Last-Event-ID`; Từ chối token đặt trên query string. |
| **TC-AI2** | Forensics AI-only v2 & Revision Advisor (Phase 8) | Unit + Integration + Contract | Khẳng định response/DB/UI **KHÔNG** chứa `manipulation_probability` hay bất kỳ tín hiệu `manipulation` nào; Cây EXIF/XMP ẩn GPS/serial với `author` nhưng hiện với `reviewer`; Sinh ảnh ELA thành công; Re-run tăng `run_no`; Compare v1 vs v2; Revision Advisor từ chối sinh mẹo lách/humanizer (kiểm bằng prompt độc hại + fallback template). |
| **TC-SIM** | Similarity / Plagiarism (Phase 9) | Unit + Benchmark + Integration | Chuẩn hóa Unicode NFC tiếng Việt; Precision/Recall trên tập mẫu 1.000 tài liệu giả lập (đạo văn nguyên văn, cắt ghép đoạn, đổi nhẹ từ, tài liệu sạch) chạy < 3s/bài; Loại trừ self-version cùng `document_id`; pHash/dHash phát hiện ảnh resize/nén lại; Cross-workspace chỉ khớp khi cả 2 opt-in và response che hoàn toàn tên tác giả & nội dung nguồn. |
| **TC-REV** | Review, Notes & Appeal (Phase 10) | Integration (PG thật) | State machine đầy đủ (`submitted → scanning → pending_review/flagged → approved/rejected → appealed → final`); Từ chối thiếu lý do → `422`; Ghi chú `internal` tuyệt đối ẩn với `author`; Kháng cáo đính kèm tệp gốc; Sau `is_final=true` chặn sửa trạng thái bình thường (chỉ Admin override có audit log). |
| **TC-SHARE** | Share Links, PDF+QR, CSV/XLSX, API Keys, Webhooks (Phase 11) | Security + Integration | Share link: sai mật khẩu bị rate limit, race test `max_views=1` với 10 luồng song song → đúng 1 lượt thành công, header `X-Robots-Tag: noindex` & `Cache-Control: no-store`, chế độ ẩn danh che tên author; PDF xác thực QR `/verify/{code}` hợp lệ & phát hiện mã giả; CSV/XLSX chứa `=CMD\|...` / `+1+1` / `@SUM` đều có tiền tố `'`; API Key scope & owner permission cap; Webhook **chặn SSRF** (`http://`, `127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `[::1]`, DNS rebinding sang IP nội bộ, HTTP 302 redirect sang localhost) + xác minh chữ ký `HMAC-SHA256`. |
| **TC-ADMIN** | Admin, Analytics, Audit & Settings (Phase 12) | Integration (PG thật) | Câu lệnh `UPDATE`/`DELETE` trực tiếp trên `audit_logs` bị PostgreSQL từ chối; Redact tự động mật khẩu/token trong `before`/`after`; `system_settings` từ chối vượt trần `client_max_body_size` của Nginx; Analytics trả đúng phạm vi quyền (Reviewer chỉ thấy workspace mình, Admin thấy toàn hệ thống). |
| **TC-FE** | Stitch UI & A11y (Phase 13–14) | Vitest + Playwright + Axe | Kiểm bundle sạch (không Tailwind CDN, không Google Fonts, không `manipulation`, không secret); Dark/Light mode; Markdown XSS sanitizer; Axe-core 0 lỗi Critical/Serious WCAG 2.1 AA trên các màn hình chính. |

---

## 3. 7 Hành trình E2E Playwright v2 qua Nginx HTTPS (`Phase 14`)

1. **Hành trình 1 — Auth v2 & Profile**: Đăng ký → xác minh email qua Mailpit → quên mật khẩu & đặt lại → cập nhật hồ sơ + tải avatar (xác nhận strip EXIF) → kiểm tra lịch sử đăng nhập.
2. **Hành trình 2 — Workspace, Invite & Calendar**: Tạo Workspace → mời Author qua mã mời → tạo Campaign → kéo thả đổi hạn nộp trên Calendar (và xác nhận thông báo xung đột khi 2 tab sửa đồng thời).
3. **Hành trình 3 — Nộp bài, Dedupe, Versions & Trash**: Author tải nhiều tệp → nộp phiên bản 2 → thử nộp lại file trùng SHA-256 (bị chặn) → di chuyển vào Folder, gắn Tag, dùng phím tắt → xóa vào Trash và khôi phục.
4. **Hành trình 4 — Realtime SSE, AI v2 & Similarity**: Theo dõi tiến trình quét qua SSE `/events/stream` → mở báo cáo AI (chỉ có AI, EXIF đã che GPS với author, ảnh ELA, Revision Advisor) → kiểm tra tab Tương đồng tách biệt & so sánh v1 vs v2 → chat SSE với trợ lý.
5. **Hành trình 5 — Kiểm duyệt & Kháng cáo**: Reviewer mở hàng đợi `flagged` → thêm ghi chú nội bộ & ghi chú công khai theo đoạn → Từ chối kèm lý do → Author xem ghi chú công khai (không thấy ghi chú nội bộ) và gửi Kháng cáo đính kèm tệp → Reviewer giải quyết kháng cáo → trạng thái khóa `final`.
6. **Hành trình 6 — Chia sẻ, Xuất báo cáo & Developer**: Tạo Share Link có mật khẩu + giới hạn 1 lượt xem + ẩn danh → mở `/r/{token}` ẩn danh thành công lượt 1, lượt 2 báo hết lượt → xuất PDF và kiểm tra `/verify/{code}` → tạo API Key và gọi endpoint trong scope.
7. **Hành trình 7 — Admin Console & Audit**: Admin đăng nhập → xem Analytics tổng quan → đổi một khóa `system_settings` → kiểm tra `audit_logs` ghi nhận chính xác thay đổi & hành vi tra cứu.
