# PHASE 3 — Auth v2: xác minh email, quên/đổi mật khẩu, hồ sơ, avatar, thống kê đăng nhập

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/06-security-spec.md`. Lập kế hoạch và chờ duyệt. Tái sử dụng auth hiện có (Argon2id, JWT xoay vòng, CSRF).

## Việc phải làm (4 tầng, mỗi chức năng đủ route→controller→service→repository)
1. **Đăng ký / đăng nhập / đăng xuất** giữ nguyên; thêm cờ `registration_enabled` đọc từ `system_settings` (mặc định bật). Đăng ký gửi **email xác minh** (token ≥ 256-bit, lưu băm, hạn 24h, một lần); chưa xác minh → hạn chế (không tạo workspace/nộp bài) nhưng vẫn đăng nhập được.
2. **Quên mật khẩu**: `POST /auth/forgot-password` (luôn 202, cùng thời gian phản hồi), `POST /auth/reset-password` (token băm, 15 phút, một lần, kiểm tra độ mạnh); sau reset **thu hồi mọi refresh family**, gửi email thông báo đổi mật khẩu; rate limit theo IP+email.
3. **Hồ sơ**: `GET/PATCH /me/profile` (display_name, timezone, locale, bio), **đổi mật khẩu** (`POST /me/password`, yêu cầu mật khẩu hiện tại, thu hồi phiên khác), **avatar**: presigned upload vào `users/{id}/avatar/{uuid}`, validate magic bytes + giới hạn 2 MB + re-encode (strip EXIF) bằng Pillow trong worker, trả URL presigned GET ngắn hạn.
4. **Thống kê hoạt động đăng nhập**: ghi `login_events` (thành công/thất bại, IP băm + vùng thô, user-agent rút gọn, thiết bị, thời điểm, phương thức password/google/facebook); `GET /me/security/login-activity` (phân trang, lọc), `GET /me/security/stats` (số lần/ngày 30 ngày, thiết bị phổ biến, lần đăng nhập lạ); danh sách **phiên đang hoạt động** + thu hồi từng phiên; email cảnh báo đăng nhập từ thiết bị mới.
5. **Frontend slice (Stitch S01, S02)**: Login/Register/Forgot/Reset/Verify email; trang Hồ sơ (thông tin, avatar đổi + crop, đổi mật khẩu, thống kê đăng nhập dạng biểu đồ + bảng, phiên đang hoạt động).

## Test bắt buộc
- Verify/reset token: hết hạn, dùng lại, sai, token của user khác, race hai request cùng lúc, token không nằm trong log/DB thô.
- Forgot password: email có/không tồn tại → phản hồi và thời gian tương đương; flood → 429.
- Đổi mật khẩu: sai mật khẩu cũ, mật khẩu yếu, thu hồi phiên khác đúng; reset thu hồi toàn bộ.
- Avatar: file giả đuôi, SVG/HTML, polyglot, ảnh khổng lồ (pixel flood), EXIF/GPS bị strip, user B không đọc/ghi avatar của A.
- Login events: ghi đúng với thất bại/thành công; user chỉ xem sự kiện của chính mình (IDOR); không lưu IP thô.
- FE: form validation, luồng reset qua link, không lộ tài khoản tồn tại.

## DoD
Test xanh; demo E2E: đăng ký → mở Mailpit → xác minh → quên mật khẩu → đổi avatar.
