# Sổ tay Vận hành Hệ thống — AIDetector v2 (`docs/runbook.md`)

Tài liệu hướng dẫn triển khai, cấu hình OAuth & SMTP production, xoay vòng bí mật không gián đoạn, sao lưu/khôi phục PostgreSQL + RustFS, thay chứng chỉ TLS Let's Encrypt, vận hành cron dọn rác và xử lý sự cố cho **AIDetector v2.0.0**.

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
#    Windows PS : .\scripts\gen-dev-certs.ps1

# 4. (Tùy chọn) Nạp khóa DeepSeek thật
printf '%s' 'sk-your-deepseek-key' > secrets/deepseek_api_key

# 5. Khởi chạy toàn bộ stack, áp dụng migration và tạo dữ liệu mẫu dev
make up
make migrate
make seed-dev   # CHỈ chạy ở APP_ENV=dev; tự từ chối nếu APP_ENV!=dev
```

Kiểm tra trạng thái sức khỏe (cả **9 service** phải đạt `healthy`):
```bash
docker compose ps
# nginx, frontend, backend, worker-analysis, worker-default, mailpit, postgres, redis, rustfs
```

---

## 2. Xoay vòng Bí mật Không Gián đoạn (Zero-Downtime Secret Rotation)

### 2.1 Xoay vòng khóa ký JWT với `kid` (`jwt_secret` + `jwt_secret_prev`)
1. Sao lưu khóa cũ sang `secrets/jwt_secret_prev` và sinh khóa mới ≥ 256-bit vào `secrets/jwt_secret`:
   ```bash
   cp secrets/jwt_secret secrets/jwt_secret_prev
   openssl rand -hex 32 > secrets/jwt_secret
   ```
2. Cập nhật `.env`: `JWT_KEY_ID=k2`, `JWT_PREV_KEY_ID=k1`, rồi chạy `docker compose up -d --force-recreate backend`.
3. Sau tối thiểu 20 phút (> TTL 15 phút + clock skew), xóa `JWT_PREV_KEY_ID` và `secrets/jwt_secret_prev`, sau đó recreate `backend`.

### 2.2 Xoay vòng `DEEPSEEK_API_KEY`
1. Tạo khóa mới trên DeepSeek Console (gắn hạn mức chi tiêu tháng).
2. Ghi đè `secrets/deepseek_api_key` (không có newline thừa).
3. Recreate lần lượt:
   ```bash
   docker compose up -d --force-recreate backend worker-analysis worker-default
   ```
4. Xác nhận `GET https://<domain>/api/v1/health` trả `200`, sau đó thu hồi khóa cũ.

### 2.3 Xoay vòng Credential RustFS App (`rustfs_app_*`)
1. Tạo cặp access/secret key mới quyền tối thiểu trên `arn:aws:s3:::uploads/*`.
2. Cập nhật `secrets/rustfs_app_access_key` & `secrets/rustfs_app_secret_key`.
3. `docker compose up -d --force-recreate backend worker-analysis worker-default`.
4. Chờ > 5 phút (TTL presigned PUT tối đa) rồi vô hiệu hóa cặp khóa cũ.

### 2.4 Xoay vòng OAuth Secret, Webhook Signing Secret & API Keys
- **OAuth (`oauth_google_client_secret`, `oauth_facebook_app_secret`)**: cập nhật tệp secret trong `./secrets/`, recreate `backend` (`docker compose up -d --force-recreate backend`).
- **Webhook Signing Secret**: mỗi webhook có bí mật ký HMAC riêng lưu mã hóa/băm trong DB; quản trị viên workspace xoay vòng trực tiếp bằng cách tạo webhook mới hoặc cập nhật cấu hình webhook trong UI.
- **Personal API Keys (`ak_...`)**: người dùng tạo key mới với scope tối thiểu, chuyển ứng dụng tích hợp sang key mới rồi thu hồi key cũ tại **Cài đặt → API Keys** (`DELETE /api/v1/api-keys/{id}`).

---

## 3. Cấu hình SMTP Production & Mailpit (Dev)

- **Môi trường `dev`**: mặc định dùng container `mailpit` (`SMTP_HOST=mailpit`, `SMTP_PORT=1025`, không gửi email thật ra internet). Cổng Mailpit (`1025`, `8025`) không publish ra host.
- **Môi trường `prod`**:
  1. Đặt `SMTP_HOST`, `SMTP_PORT=587` (STARTTLS) hoặc `465` (SSL), `SMTP_USE_TLS=true`, `SMTP_FROM_EMAIL=no-reply@<domain>`, `SMTP_USERNAME` trong `.env`.
  2. Nạp mật khẩu SMTP vào Docker secret (`secrets/smtp_password`, chmod `600`, không commit).
  3. Cấu hình bản ghi DNS **SPF**, **DKIM**, **DMARC** cho tên miền gửi thư và kiểm tra nhận thư xác minh/quên mật khẩu.
  4. Tắt/gỡ service `mailpit` bằng compose override production.

---

## 4. Thay Chứng chỉ TLS Thật (Let's Encrypt) & Nginx Production

1. Cấp chứng chỉ bằng Certbot (`certonly --webroot` hoặc DNS-01) và đặt `fullchain.pem`, `privkey.pem` (`chmod 600`), `chain.pem` vào `nginx/certs/`.
2. Trong `nginx/nginx.conf`:
   - Trỏ `ssl_certificate /etc/nginx/certs/fullchain.pem;` và `ssl_certificate_key /etc/nginx/certs/privkey.pem;`.
   - Bỏ comment OCSP stapling (`ssl_stapling on;`, `ssl_stapling_verify on;`, `ssl_trusted_certificate /etc/nginx/certs/chain.pem;`).
3. Cập nhật `.env`: `APP_ENV=prod`, `PUBLIC_HOST=<domain>`, `PUBLIC_ORIGIN=https://<domain>`, `RUSTFS_PUBLIC_ENDPOINT=https://<domain>/storage`.
4. Kiểm tra và reload không gián đoạn:
   ```bash
   docker compose exec -T nginx nginx -t
   docker compose exec -T nginx nginx -s reload
   ```
5. Thiết lập cron/systemd timer tự động gia hạn Certbot (`certbot renew --deploy-hook "docker compose exec -T nginx nginx -s reload"`).

---

## 5. Sao lưu, Khôi phục & Bảo vệ `audit_logs` ở Production

### 5.1 Kiểm thử Sao lưu & Khôi phục Tự động (PostgreSQL + RustFS)
```bash
# Linux/macOS
bash scripts/backup-restore.sh

# Windows PowerShell
.\scripts\backup-restore.ps1
```
Script tự động tạo dump `pg_dump -Fc`, khôi phục vào DB cô lập `aidetector_restore_verify`, xác minh ≥ 20 bảng + sự tồn tại của trigger bất biến `trg_audit_logs_immutable`, và kiểm tra tính toàn vẹn snapshot volume `rustfs_data`.

### 5.2 Phòng thủ nhiều lớp cho `audit_logs` ở Production
Ngoài trigger PostgreSQL `trg_audit_logs_immutable` (chặn `UPDATE`/`DELETE` ở tầng DB) và hash-chain `prev_hash`/`entry_hash`, khuyến nghị tạo tài khoản DB riêng cho ứng dụng ở `prod` chỉ có quyền `SELECT, INSERT` trên `audit_logs`:
```sql
REVOKE UPDATE, DELETE, TRUNCATE ON TABLE audit_logs FROM aidetector_app;
GRANT SELECT, INSERT ON TABLE audit_logs TO aidetector_app;
```

---

## 6. Lịch Cron Dọn rác & Giám sát Worker 2 Hàng đợi

| Cron Job (`worker-default`) | Lịch chạy | Nhiệm vụ |
|---|---|---|
| `run_storage_cleanup` | Phút `:15` hàng giờ | Xóa file `pending` quá hạn (`FILE_PENDING_TTL_MINUTES`), file quá `FILE_TTL_DAYS` và object mồ côi trên RustFS. |
| `run_trash_purge_job` | `02:30` UTC hàng ngày | Xóa vĩnh viễn tài liệu trong Thùng rác quá `retention_days` (mặc định 30 ngày) kèm object S3 + derived artifacts + fingerprints. |
| `run_auth_webhook_cleanup_job` | `03:15` UTC hàng ngày | Xóa `email_verification_tokens`, `password_reset_tokens`, `refresh_tokens` hết hạn/thu hồi (> 7 ngày) và `webhook_deliveries` cũ (> 30 ngày). |
| `recover_stale_jobs_job` | Mỗi 5 phút | Đánh dấu thất bại có kiểm soát các job bị kẹt trạng thái `running` khi worker bị khởi động lại đột ngột. |
| `run_notification_digest_job` | `07:00` UTC hàng ngày | Tổng hợp và gửi email digest cho người dùng bật tùy chọn tóm tắt ngày. |

Healthcheck / Readiness của 2 hàng đợi worker:
- `worker-analysis`: `arq --check app.workers.main.AnalysisWorkerSettings` (giới hạn `cpus: 2.0`, `mem_limit: 1536m`, `pids_limit: 128`).
- `worker-default`: `arq --check app.workers.main.DefaultWorkerSettings` (giới hạn `cpus: 1.0`, `mem_limit: 512m`, `pids_limit: 64`).

---

## 7. Cấu hình OAuth 2.0 (Google OIDC & Facebook Graph) — Production & Staging

> Khi chưa có credential thật ở `dev`, backend chủ động fail-closed trả `503 OAUTH_PROVIDER_DISABLED`.

### 7.1 Google Cloud Console (OIDC + PKCE `S256` + JWKS `RS256`)
1. **Google Cloud Console → APIs & Services → Credentials → Create OAuth client ID (Web application)**.
2. **Authorized JavaScript origins**: `{PUBLIC_ORIGIN}`.
3. **Authorized redirect URIs**: `{PUBLIC_ORIGIN}/api/v1/auth/oauth/google/callback`.
4. Lưu Client ID vào `.env` (`OAUTH_GOOGLE_CLIENT_ID`) và Client Secret vào `./secrets/oauth_google_client_secret` (`chmod 600`).

### 7.2 Meta for Developers (Facebook Login + `appsecret_proof`)
1. Tạo ứng dụng tại **developers.facebook.com**, bật **Facebook Login for Business** (Enforce HTTPS + Strict Mode for Redirect URIs).
2. **Valid OAuth Redirect URIs**: `{PUBLIC_ORIGIN}/api/v1/auth/oauth/facebook/callback`.
3. Lưu App ID vào `.env` (`OAUTH_FACEBOOK_APP_ID`) và App Secret vào `./secrets/oauth_facebook_app_secret`.

---

## 8. Xử lý Sự cố Thường gặp (Incident Response)

| Triệu chứng | Nguyên nhân phổ biến | Cách xử lý |
|---|---|---|
| `audit_logs` xuất hiện `auth.token.reuse` | Refresh token đã xoay vòng bị gửi lại | Hệ thống đã tự thu hồi toàn bộ `family_id`. Thông báo người dùng đổi mật khẩu nếu lặp lại. |
| Kết quả phân tích ghi `used_fallback=true` | DeepSeek API lỗi 429/5xx hoặc circuit breaker mở | Kiểm tra hạn mức trên DeepSeek Console; hệ thống tự hồi phục sau `DEEPSEEK_CIRCUIT_RECOVERY_SECONDS` (60s). |
| `worker-analysis` báo `unhealthy` | Tải CPU/RAM cao khi nhiều ảnh/PDF lớn chạy đồng thời | Kiểm tra `docker compose logs worker-analysis`, `docker stats`; tăng `cpus`/`mem_limit` hoặc scale thêm replica `worker-analysis` (không ảnh hưởng `worker-default`). |
| Admin báo lỗi `422 SETTING_EXCEEDS_INFRA_LIMIT` | Cấu hình `max_upload_size_mb` vượt `NGINX_MAX_BODY_MB` | Tăng `client_max_body_size` trong `nginx/nginx.conf` và `NGINX_MAX_BODY_MB` đồng bộ trước khi nâng giới hạn trong Admin Settings. |
| Cảnh báo `verify_hash_chain` không hợp lệ | Dấu hiệu can thiệp bất thường trực tiếp vào DB | Cô lập DB, kiểm tra log truy cập PostgreSQL và đối chiếu bản sao lưu gần nhất. |
