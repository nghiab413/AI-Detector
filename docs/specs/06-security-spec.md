# Đặc tả Bảo mật — AIDetector v2 (`docs/specs/06-security-spec.md`)

Tài liệu này mở rộng mô hình đe dọa STRIDE của v1 với đầy đủ bề mặt tấn công mới của v2: RBAC đa workspace, OAuth (Google/Facebook), Quên mật khẩu, Chia sẻ công khai (`/r/{token}`), Xuất PDF+QR/CSV/XLSX, API Keys, Webhooks (SSRF), Audit Log bất biến, Cross-workspace Similarity và giao diện Stitch.

---

## 1. Ma trận STRIDE mở rộng cho v2

| Mối đe dọa | Bề mặt v2 liên quan | Biện pháp phòng thủ bắt buộc |
|---|---|---|
| **Spoofing (Giả mạo danh tính)** | Đăng nhập, OAuth Google/Facebook, Quên mật khẩu, API Keys | Argon2id + khóa lũy tiến; JWT cố định thuật toán + đủ 7 claim; Refresh rotation + reuse detection; OAuth bắt buộc **PKCE (S256) + `state` + `nonce` + JWKS RS256 + Facebook `appsecret_proof`**; **CẤM tự động gộp tài khoản** khi email từ OAuth chưa xác minh; Quên mật khẩu trả `202` chống liệt kê, token ≥ 256-bit hash SHA-256, TTL 15 phút, single-use, thu hồi mọi refresh family; API Key (`ak_...`) chỉ lưu SHA-256 hash. |
| **Tampering (Sửa đổi trái phép)** | Audit Logs, PDF đã xuất, Lịch Campaign đồng thời, File upload | `audit_logs` bất biến (trigger DB chặn `UPDATE`/`DELETE` + thu hồi quyền sửa/xóa của DB role + `prev_hash`/`entry_hash`); PDF nhúng **QR ký HMAC-SHA256** + hash SHA-256 kiểm tra qua `/verify/{code}`; Calendar dùng **ETag / `If-Match`** chống ghi đè đồng thời (`409 Conflict`); Upload xác thực magic bytes + kiểm cấu trúc ZIP/PDF trong worker. |
| **Repudiation (Chối bỏ hành vi)** | Admin đọc bài nộp, Quyết định duyệt/kháng cáo, Đổi cấu hình động | Mọi thao tác nhạy cảm (RBAC change, Admin đọc bài nộp, Review/Appeal decision, Share create/revoke, Export, API key/Webhook CRUD, `system_settings` update) bắt buộc ghi **`audit_logs`** qua `@audited` với `actor_id`, `request_id`, `before_json`/`after_json` đã redact. |
| **Information Disclosure (Rò rỉ dữ liệu)** | IDOR liên workspace, EXIF GPS, Dedupe khác tác giả, Cross-workspace Similarity, Share Link `/r/{token}` | Mọi query ở `repositories/` bắt buộc lọc `scope` → ngoài phạm vi trả **`404 Not Found`**; EXIF GPS/serial bị che với `author`/`member`/`guest`/Share Link; Dedupe khác tác giả **không dùng chung physical object S3** và cờ trùng chỉ hiện cho `reviewer`; Cross-workspace Similarity yêu cầu **cả 2 workspace opt-in** và chỉ trả %/metadata ẩn danh (không trả văn bản gốc/tên tác giả); Share Link gắn `X-Robots-Tag: noindex`, `Cache-Control: no-store`, tùy chọn ẩn danh tác giả. |
| **Denial of Service (Từ chối dịch vụ)** | 200 job nộp đồng thời, Zip/PDF/Decompression bomb, Brute-force Share Link/Invite, CSV/PDF khổng lồ | Tách 2 hàng đợi arq (`analysis` & `default`) để phân tích nặng không chặn email/PDF/webhook; Giới hạn `MAX_IMAGE_PIXELS=25M`, PDF ≤ 100 trang, ZIP ≤ 50 MB / tỉ lệ ≤ 100:1, `job_timeout`, `mem_limit`, `pids_limit`; Rate limit Redis Lua theo IP + user + API key + Share token + Invite code; Giới hạn xuất tối đa 10.000 dòng XLSX/CSV và 50 trang PDF. |
| **Elevation of Privilege (Leo thang đặc quyền)** | Thiếu khai báo permission, API Key lạm quyền, SSRF Webhook, CSV Formula Injection, Prompt Injection, Stitch XSS/CSP | **RBAC Deny-by-Default** trong `app/core/policy.py` + route-permission scanner trong `make lint`; API Key bị chặn giao với quyền thực tế của chủ key (`effective = key.scopes ∩ owner.permissions`); **SSRF guard** cho Webhooks; **Formula neutralization** cho CSV/XLSX; Nonce delimiter + Pydantic output guard cho DeepSeek & Revision Advisor; Gỡ toàn bộ CDN/inline script từ Stitch, áp dụng CSP không `'unsafe-inline'`. |

---

## 2. Chi tiết các cơ chế bảo mật trọng yếu v2

### 2.1 OAuth (Google OIDC & Facebook Graph)
- **PKCE `S256`**: sinh `code_verifier` (≥ 43 ký tự entropy cao) lưu trong Redis gắn với `state` (TTL 10 phút, xóa ngay khi dùng — single-use).
- **Whitelist `redirect_uri`**: cấu hình tĩnh trên backend, không lấy từ query/header client.
- **Google OIDC**: xác thực chữ ký ID Token bằng JWKS của Google (cache có TTL, cố định `algorithms=["RS256"]`), kiểm tra `iss`, `aud == client_id`, `exp`, `nonce` khớp giá trị lưu Redis, và `email_verified == true`.
- **Facebook Graph**: mọi cuộc gọi lấy hồ sơ dùng `access_token` kèm **`appsecret_proof = HMAC-SHA256(access_token, app_secret)`**. Vì email Facebook không luôn đảm bảo đã xác minh quyền sở hữu mạnh như OIDC, **tuyệt đối không tự động gộp** vào tài khoản mật khẩu trùng email có sẵn; yêu cầu người dùng đăng nhập xác nhận hoặc tạo tài khoản riêng chưa liên kết.

### 2.2 Chống SSRF cho Webhooks (`Phase 11`)
Áp dụng ở **cả 2 thời điểm**: lúc đăng ký/cập nhật URL webhook và ngay trước mỗi lần gửi HTTP trong `worker-default`:
1. Chỉ chấp nhận scheme **`https://`** (cấm `http://`, `file://`, `gopher://`, `ftp://`, URL chứa `user:pass@`).
2. Chỉ cho phép cổng `443` (trừ cấu hình test nội bộ riêng có mock transport).
3. Phân giải DNS (`socket.getaddrinfo`) cho mọi bản ghi A và AAAA; **từ chối ngay** nếu bất kỳ IP nào thuộc dải không công khai (`ip.is_private`, `is_loopback`, `is_link_local`, `is_multicast`, `is_reserved`, `is_unspecified`, `169.254.169.254`, `100.64.0.0/10` CGNAT, `fc00::/7`, `fe80::/10`, `::1`, IPv4-mapped IPv6 `::ffff:127.0.0.1`).
4. **Resolve-and-pin**: kết nối trực tiếp tới IP công khai đã kiểm chứng kèm SNI/header `Host` gốc để triệt tiêu tấn công **DNS Rebinding**.
5. Đặt `follow_redirects=False` (không bao giờ theo HTTP 301/302/307/308), `timeout=(3.0, 10.0)`, giới hạn kích thước phản hồi đọc vào ≤ 4 KB.
6. Ký payload: `X-AIDetector-Timestamp: <unix_ts>` và `X-AIDetector-Signature: t=<ts>,v1=<HMAC-SHA256(secret, f"{ts}.{raw_body}")>`.

### 2.3 Bảo mật Share Link (`/r/{token}`) & Export
- **Share Link**: sinh token ≥ 32 byte ngẫu nhiên (`secrets.token_urlsafe(32)`), chỉ lưu `SHA-256(token)`. Nếu đặt mật khẩu → băm Argon2id, áp dụng rate limit chặt (5 lần sai/15 phút/IP+token). Tăng `view_count` bằng câu lệnh nguyên tử `UPDATE share_links SET view_count = view_count + 1 WHERE id = :id AND (max_views IS NULL OR view_count < max_views) AND revoked_at IS NULL AND expires_at > NOW() RETURNING ...`.
- **CSV / XLSX Formula Injection**: Mọi ô kiểu chuỗi bắt đầu bằng `=`, `+`, `-`, `@`, `\t`, `\r` (kể cả sau khoảng trắng đầu) đều được thêm tiền tố `'` trước khi ghi CSV (UTF-8 BOM) hoặc XLSX (`openpyxl`).
- **PDF & QR Verify**: Escape mọi dữ liệu động qua `xml.sax.saxutils.escape` trước khi truyền vào ReportLab `Paragraph`. Tính `SHA-256` file PDF sau khi sinh, tạo mã xác thực `verify_code` ký bằng `HMAC-SHA256(pdf_qr_hmac_secret, f"{export_id}:{sha256}:{created_at}")`, nhúng URL `https://<host>/verify/{verify_code}` thành mã QR.

### 2.4 Audit Log bất biến & Redaction
- Tầng DB cài đặt trigger `BEFORE UPDATE OR DELETE ON audit_logs` ném ngoại lệ; đồng thời thu hồi quyền `UPDATE`/`DELETE`/`TRUNCATE` của app DB user trên `audit_logs`.
- Chuỗi băm tùy chọn (`prev_hash`, `entry_hash = SHA256(prev_hash || canonical_fields)`) giúp phát hiện nếu có can thiệp trực tiếp ở cấp quản trị DB.
- Bộ redact tự động xóa/thay `[REDACTED]` cho mọi khóa khớp `password`, `secret`, `token`, `api_key`, `signing_secret`, `authorization`, `cookie` trước khi lưu `before_json` / `after_json`.

### 2.5 Bảo mật Frontend Stitch & CSP
- Header CSP trên Nginx:
  ```text
  default-src 'self';
  script-src 'self';
  style-src 'self';
  font-src 'self';
  img-src 'self' blob: data:;
  connect-src 'self';
  frame-ancestors 'none';
  base-uri 'self';
  form-action 'self';
  ```
- Script kiểm tra bundle (`npm run check:bundle` trong `make lint` / Phase 13–14) thất bại ngay nếu phát hiện chuỗi `DEEPSEEK`, `cdn.tailwindcss.com`, `fonts.googleapis.com`, `dangerouslySetInnerHTML`, `manipulation_probability` hay `localStorage.setItem.*token`.
