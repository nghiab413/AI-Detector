# Design Gaps — Google Stitch vs Backend API (AIDetector v2)

Tài liệu này ghi nhận các điểm mà thiết kế Google Stitch (`AI DETECTOR`) yêu cầu UI/luồng dữ liệu nhưng backend ở thời điểm hiện tại (**Phase 2**) chưa cung cấp endpoint tương ứng (theo đúng lộ trình Phase 3–13 trong `AGENTS.md`). Không tự bịa API; giao diện hiển thị trạng thái sẵn sàng và thông báo rõ phase phụ trách.

## 1. Nhóm S01 — Authentication

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend (Phase 2) | Đề xuất / Phase xử lý |
|---|---|---|---|
| `S01 - Đăng ký` (`RegisterPage`) | Có trường `Tên hiển thị` (`display_name`) và checkbox Điều khoản | `POST /api/v1/auth/register` (`RegisterRequest`) chỉ nhận `email`, `password` (`extra="forbid"`) | **Phase 3**: mở rộng `RegisterRequest` cho phép `display_name` tùy chọn và lưu vào `users.display_name`. |
| `S01 - Đăng nhập` (`LoginPage`) | Checkbox `Ghi nhớ thiết bị` + nút `Tiếp tục với Google` / `Facebook` | `POST /api/v1/auth/login` chưa nhận cờ `remember_device`; OAuth PKCE chưa có | **Phase 3–4**: thêm cấu hình TTL phiên theo `remember_device`; bổ sung `/auth/oauth/{provider}/start` & `/callback` ở Phase 4. |
| `S01 - Quên mật khẩu` (`ForgotPasswordPage`) | Gửi email yêu cầu liên kết đặt lại (trả thông báo trung lập chống liệt kê) | Chưa có `/auth/forgot-password` (hoặc `/auth/password-reset/request`) | **Phase 3**: triển khai endpoint trả `202 Accepted` + gửi mail qua worker `default`. |
| `S01 - Đặt lại mật khẩu` (`ResetPasswordPage`) | Nhập mật khẩu mới theo token + trạng thái hết hạn | Chưa có `/auth/reset-password` (hoặc `/auth/password-reset/confirm`) | **Phase 3**: xác nhận token băm SHA-256 (15 phút, single-use) và thu hồi mọi refresh family. |
| `S01 - Xác minh email` (`VerifyEmailPage`) | Đếm ngược 45s gửi lại email + xác nhận token | Chưa có `/auth/verify-email/*` | **Phase 3**: thêm resend rate-limited và confirm single-use token. |
| `S01 - OAuth Callback` (`OAuthCallbackPage`) | Hoàn tất callback Google / Facebook PKCE | Chưa có `/auth/oauth/{provider}/callback` | **Phase 4**: triển khai PKCE `S256`, `state`, `nonce`, `appsecret_proof`. |

## 2. Nhóm S02 — Hồ sơ, Bảo mật & Ngôn ngữ

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend (Phase 2) | Đề xuất / Phase xử lý |
|---|---|---|---|
| `S02 - Hồ sơ cá nhân` (`ProfileTab`) | Chỉnh sửa `display_name`, `timezone`, `locale`, `bio` | Chỉ có `GET /api/v1/auth/me` (chưa có `PATCH /me/profile`) | **Phase 3**: bổ sung `GET/PATCH /me/profile` đồng bộ `display_name`, `timezone`, `locale`, `week_start`, `bio`. |
| `S02 - Đổi ảnh đại diện` (`AvatarCropModal`) | Upload/crop JPG/PNG/WebP ≤ 2MB | Chưa có `POST/DELETE /me/avatar` và worker strip EXIF | **Phase 3**: presigned upload + Pillow re-encode strip EXIF trong worker. |
| `S02 - Đổi mật khẩu` (`SecurityTab`) | Form đổi mật khẩu hiện tại → mới | Chưa có `POST /me/password` | **Phase 3**: xác minh mật khẩu cũ và thu hồi phiên khác. |
| `S02 - Thống kê đăng nhập & Phiên` (`SecurityTab`) | KPI 30 ngày, biểu đồ cột 30 ngày, bảng lịch sử đăng nhập có lọc, danh sách phiên thu hồi lẻ | Chưa có `/me/security/stats`, `/me/security/login-activity`, `/me/sessions`; chỉ có `POST /auth/logout-all` | **Phase 3**: nối bảng `login_events` và danh sách refresh token family. Trong khi chờ Phase 3, KPI/biểu đồ hiển thị trạng thái rỗng (`—`), không giữ số liệu giả từ mockup. |
| `S02 - Tài khoản liên kết` (`LinkedAccountsTab`) | Liên kết / hủy liên kết Google & Facebook (chặn hủy phương thức cuối) | Chưa có endpoint OAuth link/unlink; `DELETE /api/v1/account` đã hoạt động | **Phase 4**: bổ sung OAuth account linking. |
| `S02 - Thông báo` (`NotificationsTab`) | Bật/tắt tùy chọn thông báo email & in-app | Chưa có API `notification_prefs` | **Phase 7**: lưu và áp dụng tùy chọn thông báo khi worker gửi email/SSE. |
| `Language Switcher` (`LanguageSwitcher`) | Đồng bộ lựa chọn `vi` ↔ `en` lên server khi đã đăng nhập | Chưa có `PATCH /me/profile`; đang lưu cục bộ tại `localStorage` (`"vi" \| "en"`) và gửi header `Accept-Language` | **Phase 3**: gọi `PATCH /me/profile { locale }` khi người dùng đã đăng nhập. |
