# PHASE 3 — Đăng ký, đăng nhập, JWT an toàn

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các file liên quan trong `docs/specs/`. Chỉ làm **đúng phase này**.

## Mục tiêu
Hệ thống xác thực không rò rỉ, theo đúng `06-security-spec.md`.

## Nhiệm vụ
1. `POST /auth/register`: validate email (chuẩn hoá, lowercase), mật khẩu (độ dài ≥ 12, kiểm tra danh sách mật khẩu phổ biến, giới hạn ≤ 128), băm **Argon2id** (tham số cấu hình), chống liệt kê tài khoản (thông điệp/phản hồi thời gian đồng nhất).
2. `POST /auth/login`: so sánh hằng thời gian, dummy hash khi user không tồn tại, rate limit theo IP + theo email (Redis), khoá tạm thời lũy tiến, ghi audit.
3. JWT: ký bằng khoá từ secret, **cố định thuật toán khi verify**, claims `iss, aud, sub, iat, exp, jti, typ`; access 10–15 phút; từ chối `typ` sai, token chưa tới `nbf`, clock-skew nhỏ.
4. Refresh token: chuỗi ngẫu nhiên ≥ 256-bit (`secrets`), **chỉ lưu SHA-256 trong DB**, `family_id`, xoay vòng mỗi lần refresh, **reuse detection** → thu hồi cả family + audit. Đặt trong cookie `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`.
5. CSRF: double-submit token hoặc kiểm tra `Origin/Sec-Fetch-Site` cho `/auth/refresh` và `/auth/logout`.
6. `POST /auth/logout` (thu hồi family), `POST /auth/logout-all`, `GET /auth/me`, `DELETE /account` (xoá user + dữ liệu liên quan, yêu cầu nhập lại mật khẩu).
7. Dependency `get_current_user` dùng chung; không bao giờ đọc `user_id` từ body/query.
8. Không đưa token vào URL, log, hoặc response body của refresh (access trả trong body, refresh chỉ trong cookie).

## Test bắt buộc (tổng quát + edge)
- Đăng ký/đăng nhập thành công; email trùng (khác hoa thường); mật khẩu yếu/rỗng/quá dài/Unicode/null byte.
- Sai mật khẩu và user không tồn tại → cùng phản hồi; đo thời gian xấp xỉ.
- Brute-force → 429 và khoá; reset sau thời gian.
- JWT: hết hạn, chữ ký sai, `alg=none`, đổi `alg` HS↔RS, sai `iss/aud/typ`, thiếu claim, token của user đã xoá, access dùng làm refresh và ngược lại.
- Refresh: xoay vòng hợp lệ; dùng lại token cũ → thu hồi toàn bộ family; refresh đã hết hạn/đã thu hồi; thiếu CSRF → 403; hai request refresh đồng thời (race) → chỉ một thành công.
- Cookie có đủ cờ bảo mật; response/log/DB không chứa mật khẩu hay refresh thô (canary test).
- Xoá tài khoản xoá sạch dữ liệu liên quan.

## Definition of Done
Toàn bộ test auth xanh, `bandit` không có lỗi mức cao, tài liệu luồng auth cập nhật trong specs.
