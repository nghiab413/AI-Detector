# Sổ tay Vận hành Hệ thống — AIDetector (`docs/runbook.md`)

Tài liệu hướng dẫn triển khai, xoay vòng bí mật không gián đoạn, sao lưu/khôi phục, thay chứng chỉ TLS production và xử lý sự cố cho **AIDetector**.

---

## 1. Khởi tạo & Khởi chạy Chuẩn

```bash
# 1. Tạo tệp cấu hình môi trường từ mẫu (KHÔNG commit .env)
cp .env.example .env

# 2. Sinh toàn bộ Docker secrets cục bộ vào ./secrets/ (gitignored)
#    Linux/macOS: bash scripts/init-dev-secrets.sh
#    Windows PS : .\scripts\init-dev-secrets.ps1

# 3. Sinh chứng chỉ TLS dev cho localhost vào ./nginx/certs/ (gitignored)
#    Linux/macOS: bash scripts/gen-dev-certs.sh
#    Windows PS : .\scripts\gen-dev-secrets.ps1 -> .\scripts\gen-dev-certs.ps1

# 4. Nạp khóa DeepSeek thật (tùy chọn cho chạy live LLM)
printf '%s' 'sk-your-deepseek-key' > secrets/deepseek_api_key

# 5. Khởi chạy toàn bộ stack và áp dụng migration DB
make up
make migrate
```

Kiểm tra trạng thái sức khỏe:
```bash
docker compose ps
# Cả 7 service phải đạt (healthy):
# nginx, frontend, backend, worker, postgres, redis, rustfs
```

---

## 2. Xoay vòng Bí mật Không Gián đoạn (Zero-Downtime Secret Rotation)

### 2.1 Xoay vòng khóa ký JWT với `kid` (`jwt_secret` + `jwt_secret_prev`)

Access token sống tối đa **15 phút** (`JWT_ACCESS_TTL_MINUTES=15`) và mang header `kid` (`JWT_KEY_ID`). Quy trình xoay vòng không làm đăng xuất người dùng đang hoạt động:

1. **Bước 1 — Sao lưu khóa cũ sang `jwt_secret_prev`**:
   ```bash
   cp secrets/jwt_secret secrets/jwt_secret_prev
   openssl rand -hex 32 > secrets/jwt_secret
   ```
2. **Bước 2 — Cập nhật biến môi trường `.env` và gắn secret `jwt_secret_prev` cho `backend`**:
   - Đặt `JWT_KEY_ID=k2` (mã mới) và `JWT_PREV_KEY_ID=k1` (mã cũ).
   - Khởi động lại `backend`:
     ```bash
     docker compose up -d --force-recreate backend
     ```
   - Lúc này mọi token mới ký bằng `k2`; mọi token cũ mang `kid=k1` vẫn được xác thực hợp lệ bằng `jwt_secret_prev`.
3. **Bước 3 — Gỡ khóa cũ sau tối thiểu 20 phút (> TTL 15 phút + clock skew)**:
   - Xóa `JWT_PREV_KEY_ID` khỏi `.env` và xóa tệp `secrets/jwt_secret_prev`.
   - `docker compose up -d --force-recreate backend`.
   - Từ thời điểm này, toàn bộ token cũ mang `k1` sẽ bị từ chối tuyệt đối.

### 2.2 Đổi `DEEPSEEK_API_KEY` không downtime

1. Tạo API key mới trên DeepSeek Console (gắn giới hạn chi tiêu tháng).
2. Ghi đè key mới vào `secrets/deepseek_api_key` (không kèm dòng thừa).
3. Tái tạo lần lượt `backend` rồi `worker`:
   ```bash
   docker compose up -d --force-recreate backend
   docker compose up -d --force-recreate worker
   ```
4. Xác nhận `GET https://<domain>/api/v1/health` trả `200`, sau đó thu hồi key cũ trên DeepSeek Console.

### 2.3 Xoay vòng Credential RustFS App (`rustfs_app_*`)

1. Tạo cặp access key / secret key mới quyền tối thiểu (`s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`, `s3:HeadObject` trên `arn:aws:s3:::uploads/users/*`).
2. Cập nhật `secrets/rustfs_app_access_key` và `secrets/rustfs_app_secret_key`.
3. `docker compose up -d --force-recreate backend worker`.
4. Chờ quá 5 phút (TTL presigned PUT tối đa) rồi vô hiệu hóa cặp khóa cũ trên RustFS.

---

## 3. Thay Chứng chỉ TLS Thật (Let's Encrypt) & Nginx Production

1. Cấp chứng chỉ thật cho tên miền bằng Certbot (`certonly --webroot` hoặc DNS-01 challenge) và đặt `fullchain.pem`, `privkey.pem`, `chain.pem` vào `nginx/certs/` (quyền `0600` cho private key).
2. Cập nhật trong `nginx/nginx.conf`:
   - Trỏ `ssl_certificate` → `/etc/nginx/certs/fullchain.pem` và `ssl_certificate_key` → `/etc/nginx/certs/privkey.pem`.
   - Bỏ comment 3 dòng OCSP stapling (`ssl_stapling on;`, `ssl_stapling_verify on;`, `ssl_trusted_certificate /etc/nginx/certs/chain.pem;`).
   - *(Tùy chọn)* Khi đã chắc chắn toàn bộ subdomain chạy HTTPS lâu dài, cập nhật `Strict-Transport-Security` trong `nginx/security-headers.conf` thêm `; preload`.
3. Cập nhật `.env`: `PUBLIC_HOST=<domain>`, `PUBLIC_ORIGIN=https://<domain>`, `RUSTFS_PUBLIC_ENDPOINT=https://<domain>/storage`, `APP_ENV=prod`.
4. Kiểm tra cú pháp và reload không gián đoạn:
   ```bash
   docker compose exec -T nginx nginx -t
   docker compose exec -T nginx nginx -s reload
   ```

---

## 4. Sao lưu & Khôi phục (Backup & Restore)

### 4.1 PostgreSQL (có kiểm thử khôi phục tự động)

Chạy kiểm thử sao lưu + khôi phục sang DB cô lập bằng script chuẩn:
```bash
# Linux/macOS
bash scripts/backup-restore.sh

# Windows PowerShell
.\scripts\backup-restore.ps1
```

Sao lưu định kỳ hàng ngày (production):
```bash
docker compose exec -T postgres sh -c \
  'PGPASSWORD="$(cat /run/secrets/db_password)" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  > "backup-aidetector-$(date -u +%Y%m%dT%H%M%SZ).dump"
```

Khôi phục khi gặp sự cố:
```bash
# 1. Dừng backend & worker để tránh ghi đồng thời
docker compose stop backend worker
# 2. Khôi phục vào DB đích
docker compose exec -T postgres sh -c \
  'PGPASSWORD="$(cat /run/secrets/db_password)" pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --no-privileges' \
  < backup-aidetector.dump
# 3. Chạy migration & khởi động lại
docker compose start backend worker
make migrate
```

### 4.2 RustFS (Object Storage)

- Dữ liệu RustFS nằm trong Docker volume `rustfs_data`.
- Sao lưu snapshot volume định kỳ (khuyến nghị dừng nhẹ `worker` hoặc đồng bộ S3-to-S3 sang bucket dự phòng mã hóa phía server bằng `rclone`/`aws s3 sync` dùng credential read-only riêng):
  ```bash
  docker run --rm -v aidetector_rustfs_data:/data:ro -v "$(pwd)/backups:/backup" alpine \
    tar czf "/backup/rustfs-$(date -u +%Y%m%d).tar.gz" -C /data .
  ```
- Khôi phục: giải nén vào volume `rustfs_data` khi `rustfs` đang dừng rồi khởi chạy lại `docker compose up -d rustfs`.

---

## 5. Migration An toàn & Chính sách Dữ liệu / Quyền riêng tư

- **Migration Alembic**:
  - Luôn sao lưu PostgreSQL trước khi chạy `make migrate` trên production.
  - Kiểm tra `alembic current` và chạy `alembic upgrade head` trong cửa sổ bảo trì hoặc dùng chiến lược expand-and-contract (thêm cột nullable trước, xóa cột sau).
- **TTL & Dọn rác tự động**:
  - Worker `arq` chạy cron `run_storage_cleanup` định kỳ mỗi 15 phút:
    - Xóa bản ghi `files` trạng thái `pending` quá `FILE_PENDING_TTL_MINUTES` (mặc định 60 phút).
    - Xóa bản ghi `files` và object RustFS (cả gốc lẫn `derived/`) quá hạn `FILE_TTL_DAYS` (mặc định 30 ngày).
    - Dọn các object mồ côi trên RustFS không còn trong DB.
- **Quyền xóa dữ liệu của người dùng**:
  - `DELETE /api/v1/files/{id}`: xóa object gốc + toàn bộ derived overlay trên RustFS và cascade xóa `analyses`/`chat_sessions`.
  - `DELETE /api/v1/account` (yêu cầu nhập lại mật khẩu): thu hồi mọi refresh token, xóa toàn bộ prefix `users/{user_id}/` trên RustFS và xóa vĩnh viễn tài khoản khỏi PostgreSQL.

---

## 6. Xử lý Sự cố Thường gặp (Incident Response)

| Triệu chứng | Nguyên nhân phổ biến | Cách xử lý |
|---|---|---|
| Log `audit_logs` xuất hiện `auth.token.reuse` | Refresh token đã xoay vòng bị gửi lại (nghi lộ token) | Hệ thống đã **tự động thu hồi toàn bộ `family_id`** và buộc đăng nhập lại. Thông báo người dùng đổi mật khẩu nếu lặp lại bất thường. |
| Báo cáo phân tích ghi nhận `used_fallback=true` hoặc chatbot trả `UPSTREAM_UNAVAILABLE` | DeepSeek API lỗi 429/5xx, timeout hoặc circuit breaker đang mở | Kiểm tra hạn mức trên DeepSeek Console và log `backend`/`worker` (không có API key trong log). Hệ thống tự hồi phục sau `DEEPSEEK_CIRCUIT_RECOVERY_SECONDS` (60s). |
| `worker` báo `unhealthy` | Tải CPU cao khi chạy nhiều ảnh lớn đồng thời | Kiểm tra `docker compose logs worker`, `docker stats`; điều chỉnh `cpus`/`mem_limit` hoặc nhân bản container `worker`. |
| Người dùng gặp `429 RATE_LIMITED` | Vượt ngưỡng đăng nhập/upload/chat theo cửa sổ trượt | Xem header `Retry-After`; không tắt rate limit mà chỉ điều chỉnh biến cấu hình hợp lý trong `Settings`. |

---

## 7. Cấu hình OAuth 2.0 (Google OIDC & Facebook Graph) — Production & Staging

> Trạng thái chưa cấu hình: trong môi trường `dev`, `scripts/init-dev-secrets.{ps1,sh}` tạo sẵn placeholder `dev-oauth-*-unconfigured`. Khi chưa có credential thật, backend chủ động fail-closed trả `503 OAUTH_PROVIDER_DISABLED` thay vì mở bypass.

### 7.1 Google Cloud Console (OIDC + PKCE `S256` + JWKS `RS256`)

1. Truy cập **Google Cloud Console → APIs & Services → Credentials → Create OAuth client ID** (Application type: **Web application**).
2. Cấu hình **Authorized JavaScript origins**: `{PUBLIC_ORIGIN}` (ví dụ `https://aidetector.example.edu.vn`).
3. Cấu hình **Authorized redirect URIs**: `{PUBLIC_ORIGIN}/api/v1/auth/oauth/google/callback` (chính xác từng ký tự, bắt buộc HTTPS ở production).
4. Sao chép **Client ID** vào `.env` (`OAUTH_GOOGLE_CLIENT_ID=...`) và **Client Secret** vào `./secrets/oauth_google_client_secret` (chmod `600`, không kết thúc bằng newline thừa, không commit vào Git).

### 7.2 Meta for Developers (Facebook Login + `appsecret_proof`)

1. Tạo ứng dụng tại **developers.facebook.com → My Apps → Create App**, bật sản phẩm **Facebook Login for Business**.
2. Trong **Facebook Login → Settings**, bật **Client OAuth Login**, **Web OAuth Login**, **Enforce HTTPS**, **Strict Mode for Redirect URIs**.
3. Khai báo **Valid OAuth Redirect URIs**: `{PUBLIC_ORIGIN}/api/v1/auth/oauth/facebook/callback`.
4. Yêu cầu quyền `email` và `public_profile` (App Review nếu ở Live mode).
5. Sao chép **App ID** vào `.env` (`OAUTH_FACEBOOK_APP_ID=...`) và **App Secret** vào `./secrets/oauth_facebook_app_secret` (backend tự tính HMAC-SHA256 `appsecret_proof` khi gọi Graph API).

### 7.3 Kiểm tra bảo mật & Xử lý sự cố OAuth

- **Redirect URI allowlist**: nếu dùng đa tên miền (staging/custom domain), liệt kê tường minh trong `OAUTH_REDIRECT_URI_ALLOWLIST` (JSON array/danh sách phân tách dấu phẩy); mặc định chỉ chấp nhận `${PUBLIC_ORIGIN}/api/v1/auth/oauth/{google,facebook}/callback`.
- **Chống chiếm tài khoản**: Google chỉ auto-link với email đã có khi `email_verified=true` trong ID token đã ký `RS256`; Facebook **không bao giờ** auto-link vào tài khoản sẵn có — người dùng sẽ được chuyển về `/oauth/callback?error=link_required` để đăng nhập cách cũ rồi liên kết chủ động tại **Cài đặt → Tài khoản liên kết**.
- **Không lưu provider token**: DB (`oauth_identities`) chỉ lưu `(provider, provider_user_id, email_at_link)` — không lưu OAuth access/refresh token của Google hay Facebook.
- **Sự cố `invalid_state`**: kiểm tra đồng bộ đồng hồ NTP, header `Host`/`X-Forwarded-Proto` qua Nginx, và cookie `oauth_tx` (`SameSite=Lax; Secure; HttpOnly; Path=/api/v1/auth/oauth`, TTL 10 phút).
