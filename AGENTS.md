# AGENTS.md — Hướng dẫn cố định cho AI Agent (AIDetector)

Đọc `docs/_context.md`, `docs/tech-stack.md` và các tài liệu liên quan trong `docs/specs/` trước khi thực hiện bất kỳ thay đổi nào.

---

## 1. Tổng quan dự án & Kiến trúc

**AIDetector** là hệ thống phát hiện nội dung do AI tạo sinh và nhận định dấu hiệu chỉnh sửa trên **ảnh** (JPEG, PNG, WebP) và **tài liệu** (PDF, DOCX). Hệ thống trả về **% khả năng do AI tạo**, **% nghi chỉnh sửa**, **độ tin cậy**, **giải thích chi tiết**, **hướng khắc phục/kiểm chứng**, và **chatbot SSE** giải thích theo thời gian thực. DeepSeek API chỉ nhận văn bản/JSON (không nhận pixel/tệp trực tiếp); mọi kết quả là **ước lượng xác suất**, không phải bằng chứng pháp lý.

```text
Browser ──(HTTPS :443)──► Nginx (edge + internal)
                            ├── /         ──► frontend (React static)
                            ├── /api/v1/  ──► backend (FastAPI)
                            └── /storage/ ──► rustfs (S3 presigned only)

backend ──► { postgres, redis, rustfs, DeepSeek API (HTTPS) }
worker  ──► { postgres, redis, rustfs, DeepSeek API (HTTPS) }
```

---

## 2. Cấu trúc thư mục mục tiêu

```text
.
├── AGENTS.md
├── Makefile
├── docker-compose.yml
├── .env.example
├── .pre-commit-config.yaml
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   ├── app/
│   │   ├── api/          # Routers & HTTP dependencies (không chứa logic nghiệp vụ)
│   │   ├── core/         # Config (pydantic-settings), security, logging, exceptions
│   │   ├── db/           # Async engine, session, base
│   │   ├── models/       # SQLAlchemy 2.0 ORM models
│   │   ├── schemas/      # Pydantic v2 schemas (request/response/internal DTO)
│   │   ├── services/     # Nghiệp vụ: auth, storage, deepseek, analysis, chat, audit
│   │   ├── workers/      # arq worker tasks, validator, extractors, pipeline
│   │   └── forensics/    # Tín hiệu pháp y ảnh cục bộ (ELA, EXIF, C2PA, copy-move, ...)
│   └── tests/            # unit, integration, security, fixtures
├── frontend/
│   └── src/              # React + TypeScript strict + Tailwind + TanStack Query + Zod
├── nginx/                # nginx.conf, templates, dev TLS scripts
├── scripts/              # Tạo cert dev, init RustFS, seed, kiểm tra bảo mật/bundle
└── docs/
    ├── _context.md
    ├── tech-stack.md
    └── specs/            # 01-product-spec.md .. 09-traceability.md
```

---

## 3. Lệnh chuẩn (Makefile)

| Lệnh | Mục đích |
|---|---|
| `make up` | Khởi chạy toàn bộ stack qua Docker Compose (`docker compose up -d --build`) |
| `make down` | Dừng và dọn container (giữ volume dữ liệu; dùng `down -v` khi reset sạch) |
| `make test` | Chạy toàn bộ test tự động (backend pytest + coverage, frontend vitest) |
| `make lint` | Chạy linter & type-check (backend: `ruff`, `mypy --strict`; frontend: `eslint`, `tsc --noEmit`) |
| `make migrate` | Áp dụng migration Alembic mới nhất lên PostgreSQL (`alembic upgrade head`) |
| `make seed-dev` | Tạo dữ liệu mẫu phát triển cục bộ (chỉ chạy ở môi trường `dev`, tuyệt đối không chạy `prod`) |

---

## 4. Quy tắc viết code

- **Backend (Python 3.12+)**:
  - Khai báo type hint đầy đủ cho mọi hàm, biến module và giá trị trả về; vượt qua `ruff check`, `ruff format --check` và `mypy --strict`.
  - Dùng **Pydantic v2** cho mọi request, response, cấu hình và kết quả trung gian (bật `extra="forbid"` cho input schema). Không trả trực tiếp ORM model ra API.
  - Tránh `Any` trừ khi bất khả kháng (và phải có comment giải thích).
  - Giữ hàm ngắn (**< 50 dòng**), tách nhỏ theo trách nhiệm đơn lẻ.
  - **Không đặt logic nghiệp vụ trong router** (`app/api/`); router chỉ parse/validate input, gọi `services/`, ánh xạ response.
- **Frontend (React + TypeScript)**:
  - Bật `strict: true` trong `tsconfig.json`; vượt qua `eslint` và `tsc --noEmit`.
  - Validate response API bằng **Zod**; không dùng `any`; render Markdown qua bộ sanitize an toàn.

---

## 5. Quy tắc bảo mật BẤT KHẢ XÂM PHẠM

- [ ] **Bí mật**: `DEEPSEEK_API_KEY`, khóa JWT, mật khẩu DB/RustFS chỉ nằm ở backend/worker qua Docker secret hoặc `.env` (gitignored); dùng `pydantic.SecretStr`; có bộ lọc log che bí mật. Tuyệt đối không xuất hiện trong frontend bundle, log, response lỗi, Docker image hay lịch sử Git.
- [ ] **JWT & Session**: Khóa ký ≥ 256-bit; bắt buộc đủ claim `iss`, `aud`, `exp`, `iat`, `jti`, `sub`, `typ`; cố định thuật toán khi verify (chặn `alg=none` và algorithm confusion). Access token sống 10–15 phút, chỉ giữ trong **bộ nhớ JS**. Refresh token ≥ 256-bit sống 7–30 ngày, chỉ lưu **băm SHA-256** trong DB, xoay vòng mỗi lần dùng, có **reuse detection** (thu hồi cả `family_id`), đặt trong cookie `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`. Bắt buộc bảo vệ **CSRF** cho mọi endpoint dùng cookie.
- [ ] **Phân quyền theo chủ sở hữu**: Mọi truy vấn dữ liệu người dùng phải lọc theo `owner_id = current_user.id` (lấy từ JWT, không từ body/query). Truy cập tài nguyên của người khác luôn trả **404 Not Found** để tránh lộ sự tồn tại (IDOR).
- [ ] **RustFS & Presigned URL**: Bucket `uploads` là `private`, cấm `public-read` và cấm liệt kê ẩn danh. Server tự sinh object key `users/{user_id}/{uuid4}` (không dùng tên file client). Presigned PUT ≤ 5 phút (ràng buộc `Content-Type`, kích thước), presigned GET ≤ 2 phút (`Content-Disposition: attachment`). Dùng credential riêng quyền tối thiểu; ký theo host công khai qua Nginx `/storage/`, không lộ hostname nội bộ.
- [ ] **Nginx**: Chỉ Nginx publish port `80`/`443` (redirect HTTP→HTTPS, TLS self-signed cho dev). Bật HSTS, CSP chặt, `X-Content-Type-Options: nosniff`, `frame-ancestors 'none'`, `Referrer-Policy`, `server_tokens off`, `limit_req`/`limit_conn`, giới hạn `client_max_body_size`. Chỉ proxy đường dẫn cho phép; tắt buffering (`proxy_buffering off`, `X-Accel-Buffering: no`) cho đường SSE.
- [ ] **Chống Prompt Injection**: Nội dung từ tệp/người dùng là dữ liệu không tin cậy; luôn bọc trong khối phân tách có nhãn ngẫu nhiên mỗi request kèm chỉ dẫn bỏ qua lệnh bên trong; validate đầu ra LLM bằng Pydantic; không bao giờ thực thi đầu ra LLM.
- [ ] **Quyền riêng tư & Log**: Không log nội dung tệp, mật khẩu, token, PII hay header `Authorization`/`Cookie`. Hỗ trợ xóa tài khoản và TTL xóa tệp/derived objects sạch sẽ.

---

## 6. Quy tắc kiểm thử (Testing)

- Mỗi endpoint bắt buộc có đủ 4 nhóm test: **(1) thành công (happy path)**, **(2) lỗi nghiệp vụ/validation**, **(3) phân quyền/IDOR (user A vs user B → 404)**, **(4) đầu vào độc hại/biên**.
- **Không mock DB** cho test phân quyền, ràng buộc dữ liệu, migration hoặc race condition (dùng PostgreSQL thật qua compose test hoặc testcontainers).
- **Không gọi DeepSeek API thật** trong test tự động/CI; luôn dùng `FakeDeepSeekClient` triển khai cùng interface.
- Mục tiêu coverage: backend **≥ 85%** toàn cục; các module `auth`, `storage`, phân quyền **≥ 95%**.
- Toàn bộ test phải chạy được bằng một lệnh duy nhất: `make test`.

---

## 7. Quy tắc làm việc theo Phase

1. Đọc `docs/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các spec liên quan trong `docs/specs/` (chi tiết từng phase nằm ở `docs/phase-*.md`).
2. Làm **đúng một phase mỗi lần**; **cấm** triển khai trước tính năng của phase sau.
3. **Cấm** tự thêm dependency mới (đặc biệt thư viện nặng/ML) khi chưa cập nhật và ghi rõ rủi ro bảo mật vào `docs/tech-stack.md`.
4. Nếu yêu cầu thiếu hoặc mâu thuẫn, **dừng và hỏi lại người dùng** thay vì tự đoán.
5. Khi kết thúc phase, luôn báo cáo đủ 4 mục: (a) danh sách file tạo/sửa, (b) lệnh chạy, (c) kết quả test/lint, (d) các rủi ro hoặc việc còn tồn.
6. **Atomic Commits**: Sau khi hoàn thành và kiểm thử xanh mỗi đơn vị công việc/phase, thực hiện **atomic commit** (mỗi commit chỉ gom một thay đổi logic độc lập, dùng Conventional Commits như `feat(...)`, `fix(...)`, `chore(...)`, `docs(...)`, `test(...)`). Tuyệt đối không stage `.env`, `secrets/`, `nginx/certs/` hay artifact rác; kiểm tra `git status` và `gitleaks` sạch trước/sau commit.

---

## 8. Điều TUYỆT ĐỐI CẤM

- Cấm commit `.env`, `secrets/`, API key, private key hoặc credential thật vào Git.
- Cấm đưa `DEEPSEEK_API_KEY` hoặc gọi trực tiếp DeepSeek từ frontend.
- Cấm mở public-read trên bucket RustFS hoặc publish port DB/Redis/RustFS/Backend ra host.
- Cấm lưu access/refresh token trong `localStorage`, `sessionStorage` hoặc URL query string.
- Cấm tắt kiểm tra chứng chỉ TLS (trừ cờ dev có tài liệu rõ cho test cục bộ) hoặc tắt kiểm tra chữ ký JWT.
- Cấm dùng `eval`, `exec`, `pickle`, `yaml.load` không an toàn hoặc `dangerouslySetInnerHTML` trên dữ liệu người dùng/LLM.
- Cấm trả stacktrace, truy vấn SQL hay đường dẫn hệ thống nội bộ cho client.
- Cấm hiển thị kết luận tuyệt đối kiểu *"chắc chắn là AI"* hoặc *"100% giả mạo"*; luôn kèm `confidence`, `limitations` và nhãn *"ước lượng, không phải bằng chứng pháp lý"*.

---

## 9. Định nghĩa Done (chung cho mọi Phase)

Một phase chỉ được coi là hoàn thành khi đạt đủ tất cả tiêu chí sau:
1. Toàn bộ deliverable và yêu cầu trong prompt phase (`docs/phase-*.md`) và spec tương ứng đã hoàn thiện.
2. `make lint` không có lỗi; `make test` xanh 100% (không skip/xfail gian lận) và đạt ngưỡng coverage yêu cầu.
3. Không vi phạm bất kỳ mục nào trong **Mục 5 (Bảo mật)** và **Mục 8 (Điều cấm)**; `gitleaks` / công cụ quét bảo mật của phase không có cảnh báo mức cao.
4. `docker compose config` hợp lệ và hệ thống chạy được bằng `make up` (từ Phase 1 trở đi).
5. Cập nhật tài liệu liên quan (nếu thay đổi spec/tech-stack) và trình bày báo cáo kết thúc phase đầy đủ.
