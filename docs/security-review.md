# Báo cáo Rà soát Bảo mật Hệ thống — AIDetector v2 (`docs/security-review.md`)

Ngày kiểm toán: **2026-12-13** — Phiên bản mục tiêu: **v2.0.0** (Phase 14).  
Đối chiếu từng hạng mục với đặc tả [06-security-spec.md](specs/06-security-spec.md), [10-rbac-policy.md](specs/10-rbac-policy.md), [15-sharing-export-api.md](specs/15-sharing-export-api.md), [16-notifications-admin-audit.md](specs/16-notifications-admin-audit.md) và [threat-model.md](threat-model.md).

> **Kết luận tổng quát**: **ĐẠT (0 mục "Không đạt" mức Cao/Nghiêm trọng)**. Toàn bộ kiểm soát cốt lõi v1 & v2 (kiến trúc 4 tầng, RBAC deny-by-default, Auth v2/OAuth PKCE, IDOR `404` vs `403`, RustFS private/presigned, dual-queue worker sandbox, AI-only Forensics & Revision Advisor an toàn, Cross-workspace Similarity che danh tính, Share Link/PDF+QR/CSV chống formula injection, API Keys & Webhook chống SSRF, Realtime SSE, Immutable Audit Log trigger + hash-chain, và Frontend Stitch không CDN/không `unsafe-inline`) đều vượt qua kiểm thử tự động và công cụ quét.

---

## 1. Bảng Đối chiếu Chi tiết (v2.0.0)

| Miền Kiểm soát | Hạng mục xác minh | Trạng thái | Bằng chứng kiểm chứng | Ghi chú / Ngoại lệ |
|---|---|---|---|---|
| **Kiến trúc 4 tầng & Phạm vi v2** | `routes → controllers → services → repositories`; 0 SQL/AI trong `routes`; `services` không `import fastapi`; gỡ hoàn toàn trục `manipulation` | **ĐẠT** | `lint-imports` (4/4 contracts kept), `tests/architecture/` | Bắt buộc chạy trong `make lint` và `make release-check`. |
| **RBAC Deny-by-Default** | 100% endpoint khai báo `require(Permission.X)` hoặc `@public_endpoint`; ma trận `system_role × workspace_role`; IDOR trả `404`, sai role trả `403`; Admin đọc bài nộp ghi `audit_logs` | **ĐẠT** | `tests/architecture/test_route_permissions.py`, `tests/security/test_phase14_security_v2_matrix.py`, `tests/integration/test_phase13_admin_analytics_audit.py` | Đã kiểm chứng trên PostgreSQL thật. |
| **Nginx Edge & CSP** | Chỉ mở cổng `80`/`443`; đóng `1025/5432/6379/8000/8025/8080/9000/9001`; TLS 1.2/1.3, HSTS, CSP không `'unsafe-inline'`/`'unsafe-eval'` sau tích hợp Stitch; `TRACE→405`, `sqlmap→403`; SSE `proxy_buffering off` | **ĐẠT** | `scripts/check-nginx.ps1`, `scripts/security-audit.ps1`, Playwright E2E (0 lỗi CSP) | Dev dùng self-signed cert; prod thay Let's Encrypt + OCSP stapling theo `docs/runbook.md`. |
| **Auth v2, JWT & Reset Password** | Argon2id (64 MiB), `register`/`forgot-password` trả `202` chống enumeration, JWT `HS256` + xoay vòng `kid`, refresh token SHA-256 + reuse detection thu hồi `family_id`, CSRF double-submit + `Origin`/`Sec-Fetch-Site`, reset token 15m single-use | **ĐẠT** | `tests/integration/test_auth_and_jwt.py`, `tests/security/test_security_pentest_matrix.py` | Coverage `auth` & `security` ≥ 95%. |
| **OAuth 2.0 (Google / Facebook)** | Authorization Code + PKCE (`S256`), `state` + `nonce`, xác minh Google JWKS `RS256`, Facebook `appsecret_proof`, allowlist `redirect_uri`, **không** auto-link email chưa xác minh | **ĐẠT** | `tests/integration/test_phase04_oauth.py`, `tests/security/test_phase14_security_v2_matrix.py`, Playwright E2E `/oauth/callback` | Fail-closed `503` khi chưa cấu hình secret OAuth thật. |
| **RustFS & Dedupe SHA-256** | Bucket `uploads` private, server-generated keys, presigned PUT ≤ 300s / GET ≤ 120s (`attachment`), dedupe khác tác giả tách physical object và không lộ danh tính | **ĐẠT** | `tests/integration/test_rustfs_files.py`, `tests/integration/test_phase07_documents_versions_trash.py` | Không mở RustFS console ra ngoài Nginx. |
| **Worker Sandbox & Upload Validation** | 2 container `worker-analysis` & `worker-default`, non-root `1000:1000`, `read_only`, `tmpfs noexec`, `cap_drop: ALL`, magic bytes, chống polyglot/ZIP bomb/XXE/macro/PDF JS, strip EXIF avatar/cover | **ĐẠT** | `tests/unit/test_file_validator.py`, `tests/integration/test_upload_validation_and_extraction.py`, `docker-compose.yml` | ClamAV tùy chọn (tắt mặc định ở dev). |
| **Prompt Injection & Revision Advisor** | Delimiter nonce ngẫu nhiên mỗi request, Pydantic `extra="forbid"`, output secret redaction, `validate_advisor_safety()` chặn tuyệt đối mẹo lách detector / humanizer / viết lại hộ bài | **ĐẠT** | `tests/unit/test_chat_prompt_and_sse.py`, `tests/security/test_phase14_security_v2_matrix.py` | Không bao giờ gọi DeepSeek thật trong CI. |
| **Cross-Workspace Similarity** | Mặc định chỉ đối chiếu trong workspace; liên workspace yêu cầu opt-in 2 chiều và chỉ trả %/metadata đã che danh tính | **ĐẠT** | `tests/integration/test_phase10_similarity.py`, `scripts/load-smoke.py` (1.000 tài liệu < 3s) | Tách biệt hoàn toàn khỏi `ai_probability`. |
| **Share Links, PDF+QR & CSV/XLSX** | Token ≥ 256-bit băm SHA-256, mật khẩu Argon2id, atomic `max_views`, `noindex`/`no-store`; PDF ReportLab + QR HMAC (`/verify/{code}`); CSV/XLSX vô hiệu hóa `= + - @ \t \r` + UTF-8 BOM | **ĐẠT** | `tests/integration/test_phase12_sharing_export_api.py`, `tests/security/test_phase14_security_v2_matrix.py` | Không render HTML→PDF nên 0 rủi ro SSRF xuất báo cáo. |
| **API Keys & Webhooks (SSRF)** | `ak_...` lưu băm + prefix, quyền = `scopes ∩ user_role`, thu hồi tức thì khi khóa user; Webhook chỉ HTTPS, chặn private/loopback/metadata/IPv6, resolve-and-pin IP, cấm redirect, ký HMAC-SHA256 + timestamp | **ĐẠT** | `tests/unit/test_ssrf.py` (99% cov), `tests/security/test_phase14_security_v2_matrix.py` | Coverage `ssrf.py` ≥ 95%. |
| **Realtime SSE (`/api/v1/events/stream`)** | Từ chối token trên query string (`401`), kiểm tra quyền kênh Redis, giới hạn số stream đồng thời/user | **ĐẠT** | `tests/security/test_phase14_security_v2_matrix.py`, `scripts/load-smoke.py` | Fallback polling khi mạng ngắt. |
| **Immutable Audit Log & Dynamic Settings** | Trigger DB `trg_audit_logs_immutable` chặn `UPDATE`/`DELETE` (`42501`), hash-chain `prev_hash`/`entry_hash`, redact JSONB, trần `nginx_max_body_mb`, bảo vệ admin cuối (`409`) | **ĐẠT** | `tests/integration/test_phase13_admin_analytics_audit.py`, `scripts/backup-restore.ps1` | Khuyến nghị bổ sung DB role chỉ `SELECT, INSERT` ở prod (`docs/runbook.md`). |
| **Frontend XSS, Bundle & WCAG AA** | 0 `dangerouslySetInnerHTML`, `react-markdown` + `rehype-sanitize`, 0 `localStorage`/`sessionStorage` token, 0 secret/CDN trong `dist/`, 0 lỗi Serious/Critical WCAG 2.1 AA | **ĐẠT** | `npm run check:bundle`, `vitest` (`axe-core`), Playwright E2E + `@axe-core/playwright` | Đã xác minh trên Desktop, Tablet, Mobile. |

---

## 2. Kết quả Quét Bảo mật Tự động (Phase 14 — v2.0.0)

| Công cụ | Phạm vi | Kết quả | Ghi chú |
|---|---|---|---|
| **Bandit** (`bandit -r app -ll`) | Toàn bộ mã nguồn Python backend v2 | **0 Medium, 0 High** | Chạy trong `make lint` và `scripts/security-audit.ps1`. |
| **Gitleaks** (`gitleaks detect`) | Working tree + toàn bộ lịch sử Git | **0 leaks found** | Tích hợp `make release-check`. |
| **npm audit** (`--omit=dev --audit-level=high`) | Dependency production Frontend | **0 High/Critical vulnerabilities** | Chạy trong `make release-check`. |
| **Bundle Scanner** (`npm run check:bundle`) | `frontend/dist/**` | **0 secrets / CDN links / inline scripts** | Chặn tự động trong `make test`. |
| **Port & Container Isolation** (`scripts/security-audit.ps1`) | 8 cổng nội bộ + 6 container không liên quan + Docker image history | **Đạt 100%** | Toàn bộ cổng nội bộ + Mailpit đóng trên host; 0 bí mật rò rỉ. |
| **Trivy Config** (`trivy config --severity HIGH,CRITICAL`) | `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile` | **0 HIGH, 0 CRITICAL** | Non-root, `read_only`, `cap_drop: ALL`, `no-new-privileges`. |

---

## 3. Ngoại lệ có Lý do (Documented Exceptions)

1. **Chứng chỉ TLS self-signed ở `dev`**: chỉ dùng cho phát triển cục bộ qua `scripts/gen-dev-certs.*`; môi trường `prod` bắt buộc dùng chứng chỉ CA thật (Let's Encrypt) và bật OCSP stapling theo `docs/runbook.md`.
2. **ClamAV tắt mặc định ở `dev`**: giữ dạng tùy chọn theo `docs/tech-stack.md` để tiết kiệm RAM cục bộ.
3. **Gói hệ thống từ upstream base image**: `setuptools` trong `/usr/local/lib` của base `python:3.12-slim` (app chạy trên `/opt/venv` riêng) và bản vá upstream của `nginxinc/nginx-unprivileged:stable-alpine` (container `frontend` nằm hoàn toàn trong mạng `internal: true`, chỉ phục vụ tệp tĩnh HTTP/1.1 sau Nginx edge). Được theo dõi cập nhật định kỳ theo chính sách vá lỗi ở `docs/tech-stack.md`.
4. **Dữ liệu seed phát triển (`scripts/seed_dev.py`)**: có chốt bảo vệ cứng từ chối thực thi nếu `APP_ENV != "dev"`; tuyệt đối không chạy trên staging/production.
