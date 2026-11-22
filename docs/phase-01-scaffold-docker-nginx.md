# PHASE 1 — Khung dự án, Docker Compose, Nginx

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các file liên quan trong `docs/specs/`. Chỉ làm **đúng phase này**.

## Mục tiêu
Có một hệ thống rỗng nhưng chạy được bằng `docker compose up`, đi qua Nginx, với cấu hình bảo mật nền tảng.

## Nhiệm vụ
1. Tạo cấu trúc thư mục theo `AGENTS.md`, `Makefile`, `.gitignore`, `.dockerignore`, `.env.example` (chỉ giá trị giả), `pre-commit` (ruff, gitleaks).
2. `docker-compose.yml` với service: `nginx`, `frontend`, `backend`, `worker`, `postgres`, `redis`, `rustfs`. Yêu cầu:
   - Hai mạng: `edge` (nginx) và `internal` (`internal: true`) cho các service còn lại; **chỉ nginx publish port** (80/443).
   - Healthcheck + `depends_on: condition: service_healthy`, `restart`, giới hạn tài nguyên, `read_only`/`no-new-privileges`/`cap_drop: [ALL]` nơi có thể, user non-root.
   - Bí mật qua Docker secrets / file `secrets/` (gitignore), **không** hard-code trong compose.
3. Dockerfile đa tầng cho backend (python slim, non-root) và frontend (build Vite → phục vụ file tĩnh).
4. Backend tối thiểu: `GET /api/v1/health`. Frontend tối thiểu: trang "Hello".
5. Nginx: TLS self-signed cho dev (script sinh chứng chỉ), redirect 80→443, `server_tokens off`, các header bảo mật (HSTS, CSP chặt, X-Content-Type-Options, Referrer-Policy, frame-ancestors), `limit_req`/`limit_conn`, `client_max_body_size` hợp lý, route: `/` → frontend, `/api/` → backend, `/storage/` → rustfs (để dành cho phase 4), chặn mọi path khác. Chuẩn bị location SSE: `proxy_buffering off`, `proxy_read_timeout` dài, `X-Accel-Buffering: no`.
6. Script kiểm tra cấu hình: `nginx -t`, kiểm tra header bằng `curl -I`.

## Test / kiểm chứng bắt buộc
- `docker compose config` hợp lệ; `docker compose up -d` → tất cả healthy.
- Từ host chỉ truy cập được 80/443; `postgres`, `redis`, `rustfs`, `backend` **không** truy cập trực tiếp được.
- Test (script hoặc pytest) kiểm tra header bảo mật và redirect HTTPS.
- `gitleaks` không báo lỗi.

## Definition of Done
`make up` chạy được, `https://localhost/api/v1/health` trả 200, báo cáo phase theo `AGENTS.md`.
