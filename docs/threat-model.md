# Mô hình Đe dọa — AIDetector v2 (`docs/threat-model.md`)

Tài liệu cập nhật mô hình đe dọa theo phương pháp **STRIDE** cho toàn bộ kiến trúc **AIDetector v2.0.0** (Phase 0 → Phase 14), bao gồm xác thực v2/OAuth, RBAC đa workspace, hàng đợi 2 queue, AI-only Forensics & Revision Advisor, Similarity chéo workspace, Sharing/Export, API Keys, Webhooks (SSRF), Realtime SSE, Immutable Audit Log và Cấu hình Hệ thống động.

---

## 1. Biên giới Tin cậy (Trust Boundaries)

```text
[Internet / Trình duyệt / Webhook Client — Không tin cậy]
        │  HTTPS :443 (TLS 1.2/1.3, HSTS, strict CSP)
════════╪══════════ Trust Boundary 1 (Edge) ══════════
        ▼
[Nginx Reverse Proxy (edge + internal)]
   ├── / , /workspaces , /calendar , /admin/* ... ──► [Frontend React Static (internal, no secrets)]
   ├── /api/v1/* & /api/v1/events/stream (SSE)    ──► [Backend FastAPI 4-layer (internal + egress)]
   ├── /r/{token} & /verify/{code}                ──► [Public Share & QR Verification]
   └── /storage/uploads/*                         ──► [RustFS S3 Private Bucket (internal)]
        │
════════╪══════════ Trust Boundary 2 (Core Data & Dual-Queue Sandboxes) ══════════
        ├──► [PostgreSQL 16 + pg_trgm + trg_audit_logs_immutable (internal)]
        ├──► [Redis 7: rate-limit + pub/sub + arq queues (internal)]
        ├──► [Mailpit dev / SMTP prod (internal/egress)]
        ├──► [worker-analysis: non-root, read_only, tmpfs 0700 noexec, cap_drop ALL]
        └──► [worker-default : non-root, read_only, tmpfs 0700 noexec, cap_drop ALL]
                    │  HTTPS :443 (egress only — text/JSON, OAuth, SSRF-pinned Webhooks)
════════╪══════════ Trust Boundary 3 (Third-Party Services) ══════════
                    ▼
        [DeepSeek API / Google OIDC / Facebook Graph / Customer Webhook Endpoints]
```

---

## 2. Phân tích STRIDE & Trạng thái Giảm thiểu (v2.0.0)

| ID | Thành phần | Loại STRIDE | Kịch bản tấn công | Kiểm soát đã triển khai & Kiểm chứng | Rủi ro tồn dư |
|---|---|---|---|---|---|
| `TM-01` | Nginx Edge | Spoofing / Tampering / DoS | Nghe lén HTTP; giả `X-Forwarded-For` vượt rate limit; gửi `TRACE`/scanner; upload payload quá lớn | Redirect 80→443 (`301`); TLS 1.2/1.3; `limit_req` theo `$binary_remote_addr` + ghi đè `X-Real-IP`; chặn method lạ (`405`) & scanner UA (`403`); giới hạn `client_max_body_size`; chỉ mở cổng `80`/`443`; tắt buffering cho mọi luồng SSE. | DDoS L3/L4 quy mô lớn cần CDN/WAF phía trước khi triển khai public rộng. |
| `TM-02` | Auth v2, JWT & Reset Password | Spoofing / Elevation | Brute-force mật khẩu; liệt kê email; `alg=none`/giả `kid`; dùng lại refresh token; chiếm quyền qua link reset mật khẩu | Argon2id (64 MiB) + dummy hash; `register` & `forgot-password` trả `202` đồng nhất; progressive lockout; JWT `HS256` cố định + xoay vòng `kid`; refresh token SHA-256 + `FOR UPDATE` + reuse detection thu hồi cả `family_id`; reset token ≥ 256-bit băm SHA-256, TTL 15 phút, single-use, thu hồi toàn bộ refresh family sau đổi mật khẩu. | Malware đọc RAM trình duyệt có thể lấy access token trong tối đa 15 phút (giảm thiểu bằng `logout-all` và khóa tài khoản SSE `auth.revoked`). |
| `TM-03` | OAuth 2.0 (Google / Facebook) | Spoofing / Elevation / CSRF | Giả mạo `state` (login CSRF); chặn mã code (PKCE bypass); tự động gộp tài khoản bằng email chưa xác minh (account takeover); open redirect | Bắt buộc Authorization Code + **PKCE `S256`**, `state` + `nonce` lưu cookie `HttpOnly; Secure; SameSite=Lax` (TTL 10 phút), xác minh chữ ký `RS256` JWKS cho Google ID Token, `appsecret_proof` HMAC-SHA256 cho Facebook, allowlist `redirect_uri` tuyệt đối; **không bao giờ** auto-link Facebook hoặc email chưa `email_verified=true`. | Phụ thuộc độ sẵn sàng của Google/Facebook OAuth endpoint; fail-closed `503` nếu chưa cấu hình secret. |
| `TM-04` | RBAC Policy Engine & Multi-Tenant IDOR | Elevation / Info Disclosure | Author leo thang quyền lên Reviewer/Admin; User ngoài workspace đoán UUID đọc tài liệu/chiến dịch/webhook; Admin lén xem bài nộp không dấu vết | `app/core/policy.py` deny-by-default (`system_role` × `workspace_role`); route-permission scanner xác nhận 100% endpoint có `require(Permission.X)` hoặc `@public_endpoint`; `repositories/` bắt buộc nhận `AccessScope`; ngoài phạm vi trả `404`, sai role trong workspace trả `403`; Admin đọc nội dung bài tự động ghi `audit_logs` (`admin.read_submission_content`). | Thấp — đã kiểm chứng bằng ma trận tham số hóa và pentest matrix trên PostgreSQL thật. |
| `TM-05` | Workspace, Invite & Calendar | Tampering / DoS / Race Condition | Brute-force mã mời; đua `max_uses` vượt giới hạn; ghi đè lịch nộp đồng thời (lost update); xóa Owner cuối cùng | Mã mời băm/giới hạn lượt bằng cập nhật nguyên tử (`use_count < max_uses`) + rate limit; Calendar `PATCH /schedule` dùng `If-Match`/ETag optimistic lock (`409`); bảo vệ Owner cuối cùng (`409 LAST_OWNER_PROTECTED`). | Thấp. |
| `TM-06` | RustFS Storage & Dedupe | Info Disclosure / Tampering | Đọc/liệt kê bucket ẩn danh; path traversal; dedupe lộ danh tính tác giả khác | Bucket `uploads` private; server sinh key `workspaces/{ws_id}/...` hoặc `users/{uid}/{uuid4}`; presigned PUT ≤ 300s + hậu kiểm `HEAD`; presigned GET ≤ 120s (`attachment`); dedupe khác tác giả **không dùng chung physical object** và chỉ hiện cờ cho reviewer. | Presigned URL có thể bị chính chủ chia sẻ trong vòng 120s. |
| `TM-07` | Dual-Queue Workers & Parsers | Tampering / DoS / RCE | Decompression/ZIP bomb, XXE/Billion Laughs, macro VBA, PDF `/JavaScript`/`/Launch`, cạn RAM bởi hàng đợi phân tích làm tắc gửi email | Tách 2 container `worker-analysis` và `worker-default` độc lập; non-root `1000:1000`, `read_only`, `tmpfs` (`0700,noexec,nosuid,nodev`), `cap_drop: ALL`, `mem_limit`/`pids_limit`; `python-magic`, `MAX_IMAGE_PIXELS=25M`, `defusedxml`, chặn PDF active content; strip EXIF avatar/cover. | Zero-day thư viện native được cô lập trong sandbox và vá định kỳ qua Trivy. |
| `TM-08` | DeepSeek, Chatbot & Revision Advisor | Tampering / Info Disclosure | Prompt injection trong bài nộp/ghi chú/chat; lợi dụng Revision Advisor lấy mẹo lách bộ phát hiện AI (*humanizer*) hoặc viết lại hộ bài | Bọc nội dung bằng delimiter nonce ngẫu nhiên mỗi request; khử RTLO/NUL/thẻ giả; validate JSON đầu ra bằng Pydantic (`extra="forbid"`); bộ lọc `validate_advisor_safety()` chặn tuyệt đối từ khóa/mẫu lách detector/humanizer và fallback mẫu an toàn; output secret redaction. | Mô hình LLM vẫn có thể diễn đạt chưa hoàn hảo; không bao giờ thực thi lệnh từ đầu ra LLM. |
| `TM-09` | Cross-Workspace Similarity | Info Disclosure / Privacy | Tác giả hoặc workspace B trích xuất nội dung bài nộp bí mật của workspace A thông qua đối chiếu đạo văn | Mặc định chỉ đối chiếu trong cùng workspace; liên workspace chỉ kích hoạt khi **cả 2 workspace bật `allow_cross_workspace_matching=true`**, và kết quả liên workspace chỉ trả % + metadata đã che danh tính, tuyệt đối không trả trích đoạn văn bản hay danh tính tác giả. | Thấp. |
| `TM-10` | Secure Public Share Link (`/r/{token}`) | Info Disclosure / Brute-Force | Đoán token chia sẻ; brute-force mật khẩu; vượt quá `max_views` khi truy cập đồng thời; công cụ tìm kiếm lập chỉ mục | Token ≥ 256-bit chỉ lưu SHA-256; mật khẩu tùy chọn băm Argon2id + rate limit; đếm `view_count` nguyên tử trong DB; header `X-Robots-Tag: noindex`, `Cache-Control: no-store`; chế độ ẩn danh tác giả; thu hồi tức thì. | Người có link + mật khẩu hợp lệ vẫn có thể chụp màn hình nội dung được phép xem. |
| `TM-11` | Export PDF+QR & CSV/XLSX | Tampering / Injection | Formula injection (`=CMD`, `+`, `-`, `@`) khi mở CSV/XLSX bằng Excel; giả mạo chứng nhận PDF | Toàn bộ ô CSV/XLSX bắt đầu bằng `=`, `+`, `-`, `@`, `\t`, `\r` được chèn tiền tố `'` + UTF-8 BOM; PDF sinh bằng ReportLab thuần (không render HTML → 0 rủi ro SSRF); mã QR ký HMAC-SHA256 + kiểm toàn vẹn SHA-256 qua `/verify/{code}`. | Thấp. |
| `TM-12` | Personal API Keys & Webhooks | Elevation / SSRF / Replay | Dùng API key vượt quyền chủ sở hữu; gửi webhook tấn công mạng nội bộ/cloud metadata (`169.254.169.254`, `127.0.0.1`, `[::1]`) hoặc DNS rebinding/redirect; giả mạo payload webhook | API key chỉ hiện 1 lần, lưu SHA-256 + prefix, quyền hiệu lực = `key_scopes ∩ current_user_permissions`, bị thu hồi ngay khi khóa user; Webhook chỉ chấp nhận HTTPS, chặn mọi dải private/loopback/link-local/metadata/IPv6 nội bộ, **resolve-and-pin IP**, cấm redirect, ký `HMAC-SHA256` kèm timestamp chống replay. | Endpoint đích vẫn cần xác minh chữ ký HMAC + cửa sổ timestamp phía khách hàng. |
| `TM-13` | Realtime SSE (`/api/v1/events/stream`) | Info Disclosure / DoS | Truyền JWT qua query string lộ trong log Nginx; mở quá nhiều luồng SSE gây cạn worker | Từ chối tuyệt đối token trên query string (`401`), chỉ chấp nhận `Authorization: Bearer`; chỉ đăng ký kênh Redis thuộc `user_id`/`workspace_id` đã xác thực; giới hạn số luồng đồng thời/user qua Redis Lua; hỗ trợ `Last-Event-ID` & fallback polling. | Thấp. |
| `TM-14` | Immutable Audit Log & Dynamic Settings | Repudiation / Tampering | Kẻ tấn công/admin nội bộ xóa hoặc sửa dấu vết `audit_logs`; cấu hình `max_upload_size_mb` vượt trần Nginx gây DoS | Trigger PostgreSQL `trg_audit_logs_immutable` chặn tuyệt đối `UPDATE`/`DELETE` (`ERRCODE 42501`); hash-chain `prev_hash`/`entry_hash` có advisory lock + endpoint xác minh toàn vẹn; tự động redact bí mật trong `before_json`/`after_json`; `system_settings` validate bằng Pydantic không vượt `nginx_max_body_mb` và bảo vệ admin hoạt động cuối cùng (`409`). | Ở `prod`, bổ sung DB role chỉ có quyền `SELECT, INSERT` trên `audit_logs` theo `docs/runbook.md`. |
| `TM-15` | Frontend SPA (Stitch-integrated) | XSS / CSP Bypass | XSS từ Markdown LLM, ghi chú review hoặc HTML cũ của Stitch (CDN/inline script) | Đã loại bỏ 100% CDN Tailwind, Google Fonts ngoài, `<script>` inline, `onclick=`, `style="..."`; tự host font Inter; `react-markdown` + `rehype-sanitize`; token chỉ ở RAM JS (0 `localStorage`/`sessionStorage`); CSP `script-src 'self'; style-src 'self'` được kiểm chứng bằng `check:bundle` + Playwright E2E. | Extension độc hại cài trên trình duyệt người dùng ngoài phạm vi ứng dụng. |

---

## 3. Tài sản Nhạy cảm Cần Bảo vệ

1. **Bí mật hệ thống (`/run/secrets/*`)**: `deepseek_api_key`, `jwt_secret`, `jwt_secret_prev`, `db_password`, `redis_password`, `rustfs_app_access_key`, `rustfs_app_secret_key`, `rustfs_root_password`, `oauth_google_client_secret`, `oauth_facebook_app_secret`, khóa ký QR/webhook và SMTP credentials (prod).
2. **Dữ liệu học thuật & riêng tư**: tệp bài nộp (ảnh, PDF, DOCX), báo cáo phân tích AI & Similarity, ghi chú kiểm duyệt nội bộ (`internal`), hồ sơ khiếu nại, danh tính tác giả trên liên kết ẩn danh và đối chiếu liên workspace.
3. **Tính toàn vẹn & chống chối bỏ**: chuỗi nhật ký kiểm toán bất biến `audit_logs`, mã xác thực QR báo cáo PDF và quyết định kiểm duyệt đã khóa `is_final`.
