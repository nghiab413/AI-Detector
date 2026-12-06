# Đặc tả Giao diện API — AIDetector v2 (`docs/specs/04-api-spec.md`)

## 1. Quy ước chung

- **Base URL**: `/api/v1` (phục vụ qua HTTPS trên Nginx).
- **Xác thực**:
  - Người dùng trình duyệt: `Authorization: Bearer <access_token>` (sống 10–15 phút, chỉ giữ trong bộ nhớ JS); Refresh token qua cookie `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth` kèm header `X-CSRF-Token`.
  - Lập trình viên (API Key): `Authorization: Bearer ak_<prefix>_<secret>` — chỉ gọi được endpoint thuộc `scopes` của key và quyền luôn `⊆` quyền thực tế hiện tại của chủ key.
- **RBAC bắt buộc**: Mọi endpoint đều gắn `require(Permission.X)` hoặc `@public_endpoint`. Không có tài nguyên/ngoài workspace → **`404 Not Found`** (chống IDOR); thuộc workspace nhưng sai vai trò → **`403 Forbidden`**.
- **Format lỗi thống nhất**:
  ```json
  {
    "error": {
      "code": "FORBIDDEN",
      "message": "Bạn không có quyền thực hiện thao tác này.",
      "request_id": "req_...",
      "details": null
    }
  }
  ```
- **Loại bỏ hoàn toàn khỏi mọi schema response v2**: `manipulation_probability`, `manipulation_verdict`, `manipulation_signals`.

---

## 2. Xác thực v2, Hồ sơ & OAuth (`Phase 3`)

| Method | Path | Quyền / Auth | Mô tả |
|---|---|---|---|
| `POST` | `/auth/register` | `@public_endpoint` | Đăng ký email + mật khẩu (Argon2id), gửi email xác minh qua worker `default` |
| `POST` | `/auth/login` | `@public_endpoint` | Đăng nhập, khóa tạm lũy tiến khi sai nhiều lần, ghi `login_events` |
| `POST` | `/auth/refresh` | Cookie + CSRF | Xoay vòng refresh token + reuse detection |
| `POST` | `/auth/logout` | Authenticated + CSRF | Thu hồi refresh family & xóa cookie |
| `POST` | `/auth/verify-email/request` | Authenticated | Gửi lại email xác minh (rate-limited) |
| `POST` | `/auth/verify-email/confirm` | `@public_endpoint` | Xác nhận token xác minh email (single-use) |
| `POST` | `/auth/password-reset/request` | `@public_endpoint` | Luôn trả `202 Accepted` chống liệt kê email; gửi token 15 phút |
| `POST` | `/auth/password-reset/confirm` | `@public_endpoint` | Đổi mật khẩu, thu hồi **toàn bộ** refresh family |
| `GET` | `/auth/oauth/{provider}/start` | `@public_endpoint` | Khởi tạo OAuth (`google` \| `facebook`) với PKCE `S256`, `state`, `nonce` |
| `POST` | `/auth/oauth/{provider}/callback` | `@public_endpoint` | Đổi code, kiểm chứng ID token/Graph, không auto-link email chưa verify |
| `GET` / `PATCH` | `/users/me` | `PROFILE_READ` / `PROFILE_UPDATE` | Xem/cập nhật hồ sơ (`full_name`, `timezone`, `locale`, `notification_prefs`) |
| `POST` / `DELETE` | `/users/me/avatar` | `PROFILE_UPDATE` | Tải ảnh đại diện (resize + **strip toàn bộ EXIF** trước khi lưu RustFS) |
| `POST` | `/users/me/change-password` | `PROFILE_UPDATE` | Đổi mật khẩu (yêu cầu mật khẩu cũ), thu hồi phiên khác |
| `GET` | `/users/me/login-events` | `PROFILE_READ` | Lịch sử đăng nhập & phiên gần đây |
| `DELETE` | `/users/me` | `PROFILE_DELETE` | Xóa tài khoản & toàn bộ dữ liệu cá nhân (kèm xác nhận mật khẩu) |

---

## 3. Workspaces, Thành viên, Lời mời & Campaigns (`Phase 4`)

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `GET` / `POST` | `/workspaces` | `WORKSPACE_LIST` / `WORKSPACE_CREATE` | Liệt kê workspace của user / Tạo workspace mới (người tạo là `reviewer` + `is_owner=true`) |
| `GET` / `PATCH` / `DELETE` | `/workspaces/{ws_id}` | `WORKSPACE_READ` / `WORKSPACE_UPDATE` / `WORKSPACE_DELETE` | Xem / Cập nhật cấu hình (ngưỡng AI, Similarity, `allow_cross_workspace_matching`) / Lưu trữ-xóa |
| `GET` / `PATCH` / `DELETE` | `/workspaces/{ws_id}/members/{uid}` | `MEMBER_READ` / `MEMBER_MANAGE` | Danh sách thành viên / Đổi vai trò / Xóa thành viên (chặn hạ cấp hoặc xóa Owner cuối cùng) |
| `POST` | `/workspaces/{ws_id}/transfer-ownership` | `WORKSPACE_OWNER_TRANSFER` | Chuyển `is_owner` sang một `reviewer` khác |
| `POST` / `GET` / `DELETE` | `/workspaces/{ws_id}/invites` | `MEMBER_INVITE` | Tạo lời mời qua email hoặc mã mời (`code`, `max_uses`, `expires_at`), thu hồi lời mời |
| `POST` | `/invites/accept` | Authenticated | Chấp nhận lời mời bằng token email hoặc mã code (atomic `use_count`) |
| `GET` / `POST` | `/workspaces/{ws_id}/campaigns` | `CAMPAIGN_READ` / `CAMPAIGN_MANAGE` | Danh sách / Tạo đợt nộp (`start_at ≤ deadline ≤ end_at`, MIME whitelist, ngưỡng cờ) |
| `GET` / `PATCH` / `DELETE` | `/workspaces/{ws_id}/campaigns/{cid}` | `CAMPAIGN_READ` / `CAMPAIGN_MANAGE` | Xem / Cập nhật / Chuyển trạng thái (`draft/open/closed/archived`) |

---

## 4. Calendar quản lý đợt nộp (`Phase 5`)

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `GET` | `/calendar/events` | `CALENDAR_READ` | Trả sự kiện campaign theo `from`, `to`, `workspace_id?`, `status?`, `tz` (mặc định user timezone) |
| `PATCH` | `/campaigns/{cid}/schedule` | `CAMPAIGN_MANAGE` | Cập nhật `start_at`/`deadline`/`end_at` (kéo thả/resize); **bắt buộc header `If-Match`** (ETag từ `campaigns.version`) → `409 Conflict` nếu trùng sửa đồng thời |
| `GET` | `/calendar/export.ics` | `CALENDAR_READ` | Xuất lịch iCalendar `.ics` đọc-chỉ (tùy chọn theo phạm vi workspace của user) |

---

## 5. Documents, Versions, Folders, Tags, Trash & Clipboard (`Phase 6`)

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `GET` / `POST` / `PATCH` / `DELETE` | `/workspaces/{ws_id}/folders` | `FOLDER_READ` / `FOLDER_MANAGE` | Cây thư mục lồng nhau (tối đa 5 cấp, chặn vòng lặp cha-con) |
| `GET` / `POST` / `DELETE` | `/workspaces/{ws_id}/tags` | `TAG_READ` / `TAG_MANAGE` | Quản lý nhãn trong workspace |
| `POST` | `/workspaces/{ws_id}/documents/upload-init` | `DOCUMENT_CREATE` | Cấp presigned PUT (hỗ trợ multi-file batch, kiểm hạn nộp `late`, chặn sau `end_at`, kiểm MIME/size) |
| `POST` | `/workspaces/{ws_id}/documents/{doc_id}/versions/complete` | `DOCUMENT_CREATE` | Hoàn tất tải lên, kiểm magic bytes + SHA-256 dedupe, tự động enqueue `analysis` + `similarity` |
| `GET` | `/workspaces/{ws_id}/documents` | `DOCUMENT_READ` | Tìm kiếm/lọc đa tiêu chí (`q`, `campaign_id`, `folder_id`, `tag_ids`, `status`, `ai_min/max`, `sim_min/max`, `sort`, `cursor`) |
| `GET` / `PATCH` / `DELETE` | `/workspaces/{ws_id}/documents/{doc_id}` | `DOCUMENT_READ` / `DOCUMENT_UPDATE` / `DOCUMENT_DELETE` | Chi tiết / Đổi tên, gắn tag, di chuyển / Đưa vào Trash (soft delete 30 ngày) |
| `GET` | `/workspaces/{ws_id}/documents/{doc_id}/versions` | `DOCUMENT_READ` | Danh sách lịch sử phiên bản |
| `GET` | `/workspaces/{ws_id}/documents/{doc_id}/versions/{vid}/download` | `DOCUMENT_READ` | Cấp presigned GET ≤ 2 phút (`Content-Disposition: attachment`) |
| `POST` | `/workspaces/{ws_id}/documents/clipboard` | `DOCUMENT_UPDATE` | Thao tác `copy` / `move` (Cut/Paste) nhiều tài liệu sang thư mục đích (copy luôn tạo physical object mới nếu khác owner) |
| `GET` / `POST` / `DELETE` | `/workspaces/{ws_id}/trash` | `DOCUMENT_READ` / `DOCUMENT_DELETE` / `DOCUMENT_PURGE` | Liệt kê thùng rác / Khôi phục (`/restore`) / Xóa vĩnh viễn (`/purge` — xóa sạch DB + RustFS + ELA + fingerprints) |

---

## 6. Jobs, Realtime SSE & Notifications (`Phase 7`)

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `GET` | `/events/stream` | Authenticated (Header `Bearer`) | Luồng SSE realtime (`job.updated`, `job.completed`, `job.failed`, `notification.created`, `review.updated`), hỗ trợ `Last-Event-ID` |
| `GET` / `POST` | `/jobs` & `/jobs/{job_id}/cancel` | `JOB_READ` / `JOB_CANCEL` | Theo dõi tiến trình tác vụ hàng đợi & hủy job còn `queued` |
| `GET` / `PATCH` | `/notifications` & `/notifications/{id}/read` & `/notifications/read-all` | `NOTIFICATION_READ` | Danh sách thông báo, số chưa đọc, đánh dấu đã đọc |

---

## 7. Phân tích AI-only v2, Revision Advisor & Chatbot (`Phase 8`)

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `GET` | `/documents/{doc_id}/versions/{vid}/analyses` | `ANALYSIS_READ` | Lịch sử các lần chạy phân tích AI (chỉ `ai_probability`, `confidence`, `signals` với `target_axis='ai'`, `exif_tree` đã lọc GPS theo role, `ela_url` presigned ngắn hạn, `suspicious_spans`) |
| `POST` | `/documents/{doc_id}/versions/{vid}/analyses/rerun` | `ANALYSIS_RERUN` | Tạo lần chạy `run_no + 1` mới qua hàng đợi `analysis` (rate-limited) |
| `GET` | `/documents/{doc_id}/compare?v1={vid1}&v2={vid2}` | `ANALYSIS_READ` | So sánh diff văn bản, biến động `ai_probability`, `similarity_score` và tín hiệu giữa 2 phiên bản |
| `GET` | `/analyses/{analysis_id}/revision-suggestions` | `ANALYSIS_READ` | Gợi ý cải thiện tính nguyên bản/minh bạch + câu hỏi tự phản biện (không chứa mẹo né AI detector) |
| `POST` / `GET` | `/chat/sessions` & `/chat/sessions/{sid}/messages` | `CHAT_USE` | Tạo phiên & gửi câu hỏi Chatbot SSE giải thích báo cáo AI/Similarity |

---

## 8. Kiểm tra Tương đồng & Thư viện tham chiếu (`Phase 9`)

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `GET` | `/documents/{doc_id}/versions/{vid}/similarity` | `SIMILARITY_READ` | Xem `similarity_score`, danh sách `matches`, `matched_spans` (nguồn liên workspace bị che danh tính/trích đoạn gốc) |
| `POST` | `/documents/{doc_id}/versions/{vid}/similarity/rerun` | `SIMILARITY_RERUN` | Chạy lại kiểm tra tương đồng qua hàng đợi `analysis` |
| `GET` / `POST` / `DELETE` | `/workspaces/{ws_id}/references` | `REFERENCE_READ` / `REFERENCE_MANAGE` | Quản lý thư viện mẫu tham chiếu (Reference Library) của workspace |

---

## 9. Kiểm duyệt, Ghi chú & Kháng cáo (`Phase 10`)

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `GET` | `/workspaces/{ws_id}/review-queue` | `REVIEW_READ` | Hàng đợi kiểm duyệt lọc theo `flagged`, `pending_review`, `appealed`, `campaign_id`, `ai_min`, `sim_min`, `duplicate` |
| `POST` | `/documents/{doc_id}/reviews` | `REVIEW_DECIDE` | Ra quyết định `approved` / `rejected` (bắt buộc `reason`) / `changes_requested` |
| `GET` / `POST` / `PATCH` / `DELETE` | `/documents/{doc_id}/notes` | `NOTE_READ` / `NOTE_CREATE` | Ghi chú gắn vị trí (`text_offset` / `image_bbox`); Author chỉ thấy `visibility='author_visible'` |
| `POST` | `/documents/{doc_id}/appeals` | `APPEAL_CREATE` | Author gửi kháng cáo kèm tệp minh chứng gốc (khi trạng thái là `rejected`) |
| `POST` | `/appeals/{appeal_id}/resolve` | `APPEAL_RESOLVE` | Reviewer kết luận kháng cáo → đặt `is_final=true` (khóa trạng thái) |

---

## 10. Chia sẻ bảo mật, Xuất báo cáo, API Keys & Webhooks (`Phase 11`)

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `POST` / `GET` / `DELETE` | `/documents/{doc_id}/share-links` | `SHARE_MANAGE` | Tạo link chia sẻ (mật khẩu tùy chọn, TTL, `max_views`, `anonymize_author`), xem thống kê & thu hồi |
| `POST` / `GET` | `/public/reports/{token}` | `@public_endpoint` | Mở báo cáo công khai (`/r/{token}`); xác thực mật khẩu nếu có, tăng `view_count` nguyên tử, `noindex`/`no-store` |
| `POST` | `/documents/{doc_id}/exports/pdf` | `EXPORT_CREATE` | Enqueue xuất PDF+QR (`/verify/{code}`) + SHA-256 trên worker `default` |
| `POST` | `/workspaces/{ws_id}/exports/tabular` | `EXPORT_CREATE` | Enqueue xuất CSV/XLSX tổng hợp campaign/workspace (đã vô hiệu hóa formula injection) |
| `GET` | `/public/verify/{code}` | `@public_endpoint` | Xác thực chữ ký HMAC & SHA-256 của báo cáo PDF đã xuất (chỉ trả metadata xác thực, không lộ nội dung nhạy cảm) |
| `GET` / `POST` / `DELETE` | `/developer/api-keys` | `API_KEY_MANAGE` | Quản lý Personal API Keys (`ak_...`, scopes, TTL); secret chỉ hiển thị đúng 1 lần khi tạo |
| `GET` / `POST` / `PATCH` / `DELETE` | `/workspaces/{ws_id}/webhooks` | `WEBHOOK_MANAGE` | Quản lý Webhook HTTPS (kiểm tra chống SSRF ngay khi đăng ký & khi gửi), xem `deliveries`, thử gửi lại |

---

## 11. Admin Console, Analytics, Audit & Cấu hình động (`Phase 12`)

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `GET` | `/analytics/workspace/{ws_id}` | `ANALYTICS_WORKSPACE_READ` | Thống kê tỷ lệ gắn cờ AI/Similarity, tiến độ nộp, SLA duyệt trong workspace |
| `GET` | `/admin/analytics/overview` | `ADMIN_ANALYTICS_READ` | Chỉ số tổng hợp toàn hệ thống (users, workspaces, jobs, lưu lượng DeepSeek, tỷ lệ lỗi) |
| `GET` / `PATCH` | `/admin/users` & `/admin/users/{uid}` | `ADMIN_USER_MANAGE` | Tra cứu, khóa/mở khóa, đổi `system_role` (ghi `audit_logs`) |
| `GET` | `/admin/audit-logs` | `ADMIN_AUDIT_READ` | Tra cứu/lọc nhật ký kiểm toán bất biến (`actor`, `action`, `workspace_id`, khoảng thời gian) |
| `GET` / `PATCH` | `/admin/settings` | `ADMIN_SETTINGS_MANAGE` | Đọc/cập nhật cấu hình động (`system_settings` validate từng khóa bằng Pydantic; phát Redis Pub/Sub reload; không vượt trần Nginx) |
