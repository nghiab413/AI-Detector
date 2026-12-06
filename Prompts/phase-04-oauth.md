# PHASE 4 — Đăng nhập Google & Facebook (có xác thực, mã hoá)

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/06-security-spec.md`. Lập kế hoạch và chờ duyệt.

## Việc phải làm
1. **Luồng Authorization Code + PKCE** server-side: `GET /auth/oauth/{provider}/start` (tạo `state`, `nonce`, `code_verifier` lưu trong cookie ký/mã hoá `HttpOnly; Secure; SameSite=Lax; Path=/api/v1/auth/oauth`, TTL 10 phút) → redirect; `GET /auth/oauth/{provider}/callback`.
2. **Google (OIDC)**: đổi code → xác minh `id_token` (chữ ký JWKS có cache, `iss`, `aud`, `exp`, `nonce`, `email_verified`).
3. **Facebook**: đổi code, gọi Graph `/me` với `appsecret_proof`; email có thể thiếu/không đảm bảo xác minh.
4. **Liên kết tài khoản** (`oauth_identities`: provider, subject, email lúc liên kết; unique `(provider, subject)`): email trùng & **provider xác nhận email đã xác minh (Google)** → liên kết; Facebook hoặc email chưa xác minh → **không tự liên kết**, yêu cầu đăng nhập bằng mật khẩu rồi liên kết trong Hồ sơ. Tạo user mới từ OAuth: `email_verified_at` theo provider, mật khẩu null (cho phép đặt sau).
5. **Hủy liên kết** trong Hồ sơ (chặn nếu là phương thức đăng nhập duy nhất); đăng nhập OAuth cũng sinh `login_events`, refresh cookie như luồng thường; **không lưu** access/refresh token của provider (nếu cần phải mã hoá bằng khoá riêng).
6. Redirect URI allowlist từ cấu hình; `client_id/secret` qua Docker secrets; thêm domain Google/Facebook vào allow-list egress của backend (không mở rộng cho worker).
7. **Frontend slice (Stitch S01, S02)**: nút "Tiếp tục với Google/Facebook", xử lý lỗi callback thân thiện, mục "Tài khoản liên kết" trong Hồ sơ.

## Test bắt buộc (dùng provider giả — không gọi mạng thật)
- State sai/thiếu/tái sử dụng/hết hạn → từ chối; nonce sai; PKCE verifier sai; callback không có cookie.
- id_token: chữ ký sai, `aud`/`iss` sai, hết hạn, `alg=none`, `email_verified=false`.
- **Account takeover**: attacker tạo tài khoản Facebook với email nạn nhân → không được liên kết/đăng nhập vào tài khoản nạn nhân.
- Open redirect: `redirect_uri`/`next` ngoài allowlist → bị chặn. CSRF trên callback.
- Hủy liên kết phương thức cuối cùng bị chặn; secrets không xuất hiện trong log/response.
- FE: xử lý `error=access_denied`, trạng thái đang xử lý, không lưu token ở storage.

## DoD
Test xanh; hướng dẫn tạo OAuth app Google/Facebook trong `docs/runbook.md`.
