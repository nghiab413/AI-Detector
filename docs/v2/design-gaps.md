# Design Gaps — Google Stitch vs Backend API (AIDetector v2)

Tài liệu này ghi nhận các điểm mà thiết kế Google Stitch (`AI DETECTOR`) yêu cầu UI/luồng dữ liệu nhưng backend hiện còn chờ theo lộ trình Phase 5+ trong `AGENTS.md` (không tự bịa API; giao diện hiển thị trạng thái minh bạch). Các hạng mục thuộc **Phase 3 & Phase 4** đã được nối API thật đầy đủ.

## 1. Nhóm S01 — Authentication

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend | Ghi chú / Phase xử lý |
|---|---|---|---|
| `S01 - Đăng ký` (`RegisterPage`) | Trường `Tên hiển thị` (`display_name`), `locale`, điều khoản | **Đã nối API (Phase 3)**: `POST /api/v1/auth/register` lưu `display_name`, `locale` và kiểm tra `registration_enabled` | Hoàn thành Phase 3. |
| `S01 - Đăng nhập` (`LoginPage`) | Checkbox `Ghi nhớ thiết bị` + nút `Tiếp tục với Google` / `Facebook` | **Đã nối API (Phase 3 & 4)**: `login_events` + OAuth PKCE `/auth/oauth/{google,facebook}/start` | Hoàn thành Phase 4. |
| `S01 - Quên mật khẩu` (`ForgotPasswordPage`) | Gửi email yêu cầu liên kết đặt lại (trả thông báo trung lập chống liệt kê) | **Đã nối API (Phase 3)**: `POST /api/v1/auth/forgot-password` (`202 Accepted` + Mailpit/SMTP) | Hoàn thành Phase 3. |
| `S01 - Đặt lại mật khẩu` (`ResetPasswordPage`) | Nhập mật khẩu mới theo token + trạng thái hết hạn | **Đã nối API (Phase 3)**: `POST /api/v1/auth/reset-password` (token SHA-256 15 phút, single-use, thu hồi mọi phiên) | Hoàn thành Phase 3. |
| `S01 - Xác minh email` (`VerifyEmailPage`) | Đếm ngược 45s gửi lại email + xác nhận token | **Đã nối API (Phase 3)**: `POST /api/v1/auth/verify-email/{request,confirm}` | Hoàn thành Phase 3. |
| `S01 - OAuth Callback` (`OAuthCallbackPage`) | Hoàn tất callback Google / Facebook PKCE | **Đã nối API (Phase 4)**: `GET /api/v1/auth/oauth/{provider}/callback` (PKCE `S256`, `state`, `nonce`, `appsecret_proof`, đổi refresh cookie sang JWT trong bộ nhớ) | Hoàn thành Phase 4. |

## 2. Nhóm S02 — Hồ sơ, Bảo mật & Ngôn ngữ

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend | Ghi chú / Phase xử lý |
|---|---|---|---|
| `S02 - Hồ sơ cá nhân` (`ProfileTab`) | Chỉnh sửa `display_name`, `timezone`, `locale`, `bio`, `week_start` | **Đã nối API (Phase 3)**: `GET/PATCH /api/v1/me/profile` | Hoàn thành Phase 3. |
| `S02 - Đổi ảnh đại diện` (`AvatarCropModal`) | Upload/crop JPG/PNG/WebP ≤ 2MB & xóa EXIF | **Đã nối API (Phase 3)**: `POST /me/avatar/init`, `POST /me/avatar/complete`, `DELETE /me/avatar` + worker strip EXIF/XMP/GPS & xuất WebP | Hoàn thành Phase 3. |
| `S02 - Đổi mật khẩu` (`SecurityTab`) | Form đổi mật khẩu hiện tại → mới | **Đã nối API (Phase 3)**: `POST /api/v1/me/password` (giữ phiên hiện tại, thu hồi phiên khác + gửi email cảnh báo) | Hoàn thành Phase 3. |
| `S02 - Thống kê đăng nhập & Phiên` (`SecurityTab`) | KPI 30 ngày, biểu đồ SVG 30 ngày, bảng lịch sử đăng nhập có lọc, thu hồi từng phiên | **Đã nối API (Phase 3)**: `/me/security/stats`, `/me/security/login-activity`, `/me/sessions`, `DELETE /me/sessions/{family_id}` | Hoàn thành Phase 3. |
| `S02 - Tài khoản liên kết` (`LinkedAccountsTab`) | Liên kết / hủy liên kết Google & Facebook (chặn hủy phương thức cuối) | **Đã nối API (Phase 4)**: `GET /me/oauth`, `POST /me/oauth/{provider}/link-start`, `DELETE /me/oauth/{provider}` (`409 LAST_AUTH_METHOD`), cùng tạo mật khẩu ban đầu & xóa tài khoản xác nhận email cho user OAuth | Hoàn thành Phase 4. |
| `S02 - Thông báo` (`NotificationsTab`) | Bật/tắt tùy chọn thông báo email & in-app | Chưa có API `notification_prefs` | **Phase 7**: lưu và áp dụng tùy chọn thông báo khi worker gửi email/SSE. |
| `Language Switcher` (`LanguageSwitcher`) | Đồng bộ lựa chọn `vi` ↔ `en` lên server khi đã đăng nhập | **Đã nối API (Phase 3)**: gọi `PATCH /me/profile { locale }` khi người dùng đã đăng nhập | Hoàn thành Phase 3. |
