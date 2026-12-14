# AGENTS.md — Hướng dẫn cố định cho AI Agent (AIDetector v2)

Đọc `Prompts/_context-v2.md`, `Prompts/00-repo-audit.md`, `docs/tech-stack.md` và các tài liệu liên quan trong `docs/specs/` trước khi thực hiện bất kỳ thay đổi nào.

---

## 1. Tổng quan dự án & Kiến trúc (v2)

**AIDetector v2** là **nền tảng thu nộp, phân tích và kiểm duyệt nội dung** (ảnh: JPEG, PNG, WebP; tài liệu: PDF, DOCX) phục vụ giảng viên, người kiểm duyệt, nhóm nghiên cứu và tổ chức. Nền tảng quản lý theo **Workspace** → **Campaign (Đợt nộp)** → **Documents & Versions**, tích hợp **Calendar quản lý hạn nộp**, **phát hiện nội dung do AI tạo sinh (AI-only v2)** kèm **Revision Advisor**, **kiểm tra tương đồng/đạo văn (Similarity)** tách biệt, **quy trình duyệt & kháng cáo (Review/Appeal)**, **chia sẻ báo cáo bảo mật (`/r/{token}`)**, **xuất PDF có QR xác thực (`/verify/{code}`)**, **API Keys & Webhooks**, **realtime SSE (`/api/v1/events/stream`)** và **Admin/Analytics/Audit bất biến**.

> **Quy tắc cốt lõi về phạm vi phát hiện (v2)**:
> - **KHÔNG còn tính năng phát hiện chỉnh sửa ảnh/tài liệu (`manipulation`)**: loại bỏ hoàn toàn `manipulation_probability`, gauge *"% chỉnh sửa"* và các tín hiệu `img_copy_move`, `img_double_jpeg`, `img_metadata_edit`, `img_noise_inconsistency`, `doc_tracked_changes` (vai trò chỉnh sửa).
> - Hệ thống có **2 trục đánh giá tách biệt, KHÔNG trộn điểm**:
>   1. **Trục AI (`ai_probability`)**: ước lượng xác suất nội dung do AI tạo sinh (`target_axis = "ai"`), kèm `confidence`, tín hiệu giải thích (EXIF/XMP có cấu trúc, C2PA, FFT/phổ tần số, ELA phục vụ bằng chứng AI, tín hiệu văn bản + DeepSeek judge + `suspicious_spans`) và **Revision Advisor** (gợi ý minh bạch/nguyên bản, cấm mẹo lách bộ phát hiện).
>   2. **Trục Tương đồng (`similarity_score`)**: phát hiện trùng lặp/đạo văn văn bản (5-word k-shingle + winnowing + exact span alignment) và ảnh (pHash/dHash + SHA-256) trong workspace, thư viện mẫu tham chiếu (Reference Library) và liên workspace có opt-in che danh tính.
> - DeepSeek API chỉ nhận văn bản/JSON (không nhận pixel/tệp trực tiếp); mọi kết quả đều là **ước lượng xác suất, không phải bằng chứng pháp lý**.

```text
Browser ──(HTTPS :443)──► Nginx (edge + internal)
                            ├── /                  ──► frontend (React static, Stitch-aligned)
                            ├── /api/v1/           ──► backend (FastAPI, 4-layer)
                            ├── /api/v1/events/    ──► backend (SSE, proxy_buffering off)
                            ├── /r/ & /verify/     ──► frontend/backend (Secure Public Link & QR)
                            └── /storage/          ──► rustfs (S3 presigned only)

backend ──► { postgres (pg_trgm), redis (rate-limit + pub/sub + arq), rustfs,
              DeepSeek API (HTTPS), OAuth (Google/Facebook HTTPS) }

worker (arq — 2 hàng đợi độc lập)
  ├── queue: analysis ──► forensics (AI-only), similarity, DeepSeek judge/advisor
  └── queue: default  ──► mailpit/SMTP, PDF+QR/CSV/XLSX export, webhooks (SSRF-safe),
                          trash purge, digest notifications
      └──► { postgres, redis (pub/sub → SSE), rustfs, mailpit (dev SMTP), DeepSeek, Webhooks }
```

---

## 2. Cấu trúc thư mục mục tiêu (v2)

```text
.
├── AGENTS.md
├── Makefile
├── docker-compose.yml
├── .env.example
├── .pre-commit-config.yaml
├── Prompts/                      # Bộ prompt & context v2 (00..phase-14, INTEGRATION.md)
├── backend/
│   ├── pyproject.toml            # Gồm cấu hình ruff, mypy --strict, import-linter
│   ├── alembic/
│   ├── app/
│   │   ├── routes/               # Tầng 1: FastAPI routers (chỉ khai báo path/schema/deps/require)
│   │   ├── controllers/          # Tầng 2: Điều phối, authorize(), transaction, DTO mapping, @audited
│   │   ├── services/             # Tầng 3: Logic nghiệp vụ thuần (HTTP-agnostic, cấm import fastapi)
│   │   ├── repositories/         # Tầng 4: Truy vấn SQLAlchemy duy nhất (bắt buộc scope, không commit)
│   │   ├── models/               # SQLAlchemy 2.0 ORM models
│   │   ├── schemas/              # Pydantic v2 schemas (request/response/internal DTO)
│   │   ├── core/                 # config, security, policy.py (RBAC), audit.py, logging, exceptions
│   │   ├── db/                   # Async engine, session, base
│   │   ├── workers/              # arq worker 2 hàng đợi (analysis, default), validator, extractors, pipeline
│   │   ├── forensics/            # Tín hiệu pháp y AI-only (EXIF/XMP, C2PA, FFT, ELA hỗ trợ AI)
│   │   └── similarity/           # Tách biệt trục AI: winnowing text, pHash/dHash image, reference matcher
│   └── tests/                    # unit, integration, security, architecture, rbac, fixtures
├── frontend/
│   ├── design/stitch/            # Thư mục lưu HTML export từ Google Stitch (S00..S14) để chuyển sang React
│   └── src/                      # React + TypeScript strict + Tailwind v4 + TanStack Query + Zod + RHF
├── nginx/                        # nginx.conf, templates, dev TLS scripts
├── scripts/                      # Tạo cert dev, init RustFS, seed, kiểm tra bảo mật/bundle
└── docs/
    ├── tech-stack.md
    ├── threat-model.md
    ├── security-review.md
    ├── runbook.md
    └── specs/                    # 01..17 (v2 đầy đủ)
```

---

## 3. Lệnh chuẩn (Makefile)

| Lệnh | Mục đích |
|---|---|
| `make up` | Khởi chạy toàn bộ stack qua Docker Compose (`docker compose up -d --build`), gồm Mailpit & worker 2 hàng đợi |
| `make down` | Dừng và dọn container (giữ volume dữ liệu; dùng `down -v` khi reset sạch) |
| `make test` | Chạy toàn bộ test tự động (backend pytest + coverage + architecture/RBAC tests, frontend vitest) |
| `make lint` | Chạy linter, type-check & **kiểm tra kiến trúc 4 tầng**: backend (`ruff check`, `ruff format --check`, `mypy --strict`, `lint-imports` / `import-linter`, AST architecture & route-permission check); frontend (`eslint`, `tsc --noEmit`) |
| `make migrate` | Áp dụng migration Alembic mới nhất lên PostgreSQL (`alembic upgrade head`) |
| `make seed-dev` | Tạo dữ liệu mẫu phát triển cục bộ (workspace, campaign, user đa vai trò — chỉ chạy ở `dev`, tuyệt đối không chạy `prod`) |

---

## 4. Quy tắc viết code, Kiến trúc 4 tầng & Giao diện Stitch

### 4.1 Kiến trúc Backend 4 tầng (BẮT BUỘC — cưỡng chế bởi `import-linter` & AST test)

Luồng phụ thuộc duy nhất cho phép: **`routes` → `controllers` → `services` → `repositories` + `models`**.

| Tầng | Trách nhiệm duy nhất | Cấm tuyệt đối |
|---|---|---|
| **`app/routes/`** | Khai báo HTTP method, path, `response_model`, dependency (auth, rate-limit, `require(Permission.X)`), parse/validate input và gọi **đúng 1 hàm** ở `controllers/`. | Cấm chứa logic nghiệp vụ/SQL; cấm import `sqlalchemy`, `app.repositories`, `app.forensics`, `app.similarity`, `app.workers`, `boto3`/`aioboto3`, `httpx`. |
| **`app/controllers/`** | Nhận Pydantic DTO đã validate, gọi `policy.authorize(...)`, điều phối 1 hoặc nhiều `services/`, quản lý ranh giới transaction (`commit`/`rollback`), ánh xạ kết quả sang Response DTO, gắn `@audited` cho hành động nhạy cảm. | Cấm viết truy vấn SQL/ORM trực tiếp; cấm gọi trực tiếp DeepSeek/forensics/similarity. |
| **`app/services/`** | Logic nghiệp vụ thuần (auth, workspace, campaign, document, analysis, similarity, review, appeal, share, export, webhook, mailer, job, revision_advisor). Gọi `repositories/`, `storage`, `JobService.enqueue()`, `deepseek`. | **HTTP-agnostic**: cấm `import fastapi` hay phụ thuộc `Request`/`Response`/`HTTPException` trực tiếp (ném domain exception trong `app/core/exceptions.py`). |
| **`app/repositories/`** | **Nơi duy nhất** chứa truy vấn SQLAlchemy (`select`/`insert`/`update`/`delete`). Mọi hàm truy vấn tài nguyên người dùng/workspace **bắt buộc nhận `scope`** (`user_id` và/hoặc `workspace_id`). | Cấm tự `commit()` (transaction thuộc `controllers/` hoặc worker unit-of-work); cấm chứa logic nghiệp vụ/HTTP. |

### 4.2 Giao tiếp AI / Worker bất đồng bộ
- `controllers/` và `services/` **không bao giờ** chạy phân tích ảnh/tài liệu/similarity hay gọi DeepSeek đồng bộ kéo dài trên request HTTP tải lên/quét (ngoại lệ duy nhất: chatbot SSE stream ngắn đã có `AbortController` và rate limit).
- Mọi tác vụ nặng được đẩy qua **`JobService.enqueue(job_type, payload, queue)`** vào 2 hàng đợi `arq`:
  - `analysis`: phân tích AI (`forensics/`, `deepseek` judge/advisor), kiểm tra tương đồng (`similarity/`).
  - `default`: gửi email (Mailpit/SMTP), xuất PDF+QR/CSV/XLSX, gửi webhook, dọn rác Trash, thông báo digest.
- Worker cập nhật DB/RustFS và phát sự kiện qua **Redis Pub/Sub** → Backend đẩy realtime về trình duyệt qua **`GET /api/v1/events/stream` (SSE)** (có `Last-Event-ID` & fallback polling).

### 4.3 Quy tắc code chung (Backend & Frontend)
- **Backend (Python 3.12+)**:
  - Khai báo type hint đầy đủ; vượt qua `ruff check`, `ruff format --check`, `mypy --strict`, `lint-imports`.
  - Dùng **Pydantic v2** (`extra="forbid"` cho input schema). Không trả trực tiếp ORM model ra API.
  - Tránh `Any` trừ khi bất khả kháng (có comment giải thích). Giữ hàm ngắn (**< 50 dòng**).
- **Frontend (React + TypeScript)**:
  - Bật `strict: true`; vượt qua `eslint` và `tsc --noEmit`.
  - Validate mọi response API bằng **Zod**; không dùng `any`; form dùng `react-hook-form` + `@hookform/resolvers/zod`; render Markdown qua `react-markdown` + `rehype-sanitize`.
- **Quy tắc tích hợp Google Stitch → React** (chi tiết tại `Prompts/INTEGRATION.md`):
  - Lưu file xuất từ Stitch tại `frontend/design/stitch/S00..S14` làm nguồn tham chiếu bố cục/token, sau đó chuyển thành React components sạch.
  - **Bắt buộc gỡ bỏ** khỏi mã sản xuất: `<script src="https://cdn.tailwindcss.com">`, `<link href="https://fonts.googleapis.com/...">`, mọi `<script>` nội tuyến, inline event handler (`onclick=`), và SVG icon thô (thay bằng `lucide-react`).
  - Định nghĩa toàn bộ design token qua Tailwind CSS v4 `@theme` trong `src/styles/tokens.css`, tự host font **Inter** (hỗ trợ đầy đủ tiếng Việt) tại `/fonts/` để tuân thủ CSP nghiêm ngặt không `'unsafe-inline'`.
  - Không bao giờ giữ lại số liệu giả (*"Đang quét 4 tệp"*, *"92% chỉnh sửa"*) hoặc nhãn *"Chỉnh sửa ảnh"* từ mockup; nối dữ liệu thật qua TanStack Query + Zod.
- **Quy tắc Đa ngôn ngữ (i18n — bắt buộc từ Phase 2.1+, xem `docs/i18n.md`)**:
  - Mọi chuỗi hiển thị cho người dùng (UI label, tiêu đề, placeholder, toast, lỗi, trang 403/404/500, email hệ thống, prompt giải thích/advisor AI) **BẮT BUỘC** hỗ trợ song ngữ `vi` (mặc định) và `en` thông qua `i18next` namespaces (frontend) hoặc `app/core/i18n.py` + `app/templates/emails/{vi,en}/` (backend). Tuyệt đối không hardcode chuỗi hiển thị đơn ngữ mới trong React component hay exception message không ánh xạ qua `error.code`.
  - Không bao giờ dịch `error.code`, tên trường validation, audit action, webhook event hay structured log keys. Chỉ sử dụng `normalize_locale()` / whitelist `"vi" | "en"`; luôn chạy `npm run i18n:check` trong `make lint`.

---

## 5. Quy tắc bảo mật BẤT KHẢ XÂM PHẠM

- [ ] **RBAC tập trung & Deny-by-Default (`app/core/policy.py`)**:
  - Phân tách rõ **vai trò toàn hệ thống** (`users.system_role`: `admin` | `user`) và **vai trò theo workspace** (`workspace_members.role`: `reviewer` [có cờ `is_owner` cho chủ workspace] | `author` | `member` | `guest`).
  - **Mọi endpoint API** phải khai báo tường minh `require(Permission.X)` hoặc đánh dấu `@public_endpoint` (kiểm tra tự động bằng route-permission scanner trong `make lint` / test). Mặc định **từ chối tất cả** nếu thiếu quyền.
  - Hành vi `admin` đọc nội dung bài nộp của người dùng bắt buộc ghi **audit log** tường minh.
- [ ] **Phân quyền theo chủ sở hữu & Scope**: Mọi truy vấn trong `repositories/` phải lọc theo `scope` (`owner_id` / `workspace_id` lấy từ JWT & membership đã xác thực, không lấy từ body/query). Truy cập tài nguyên ngoài phạm vi trả **404 Not Found** để chống IDOR; thiếu vai trò trên tài nguyên đã thuộc workspace trả **403 Forbidden** theo ma trận ở `docs/specs/10-rbac-policy.md`.
- [ ] **Bí mật**: `DEEPSEEK_API_KEY`, khóa JWT, OAuth secrets, SMTP password, khóa ký QR/webhook, mật khẩu DB/RustFS chỉ nằm ở backend/worker qua Docker secret hoặc `.env` (gitignored); dùng `pydantic.SecretStr`; có bộ lọc log che bí mật. Tuyệt đối không xuất hiện trong frontend bundle, log, response lỗi, Docker image hay lịch sử Git.
- [ ] **JWT, Session, OAuth & Password Reset**:
  - Khóa ký ≥ 256-bit; đủ claim `iss`, `aud`, `exp`, `iat`, `jti`, `sub`, `typ`; cố định thuật toán khi verify. Access token sống 10–15 phút (chỉ giữ trong bộ nhớ JS). Refresh token ≥ 256-bit sống 7–30 ngày, chỉ lưu **băm SHA-256**, xoay vòng + **reuse detection** (thu hồi cả `family_id`), cookie `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth` + bảo vệ **CSRF**.
  - **OAuth (Google OIDC & Facebook Graph)**: bắt buộc Authorization Code + **PKCE (S256)**, `state` chống CSRF (lưu cookie/Redis ngắn hạn), `nonce` cho Google OIDC, `appsecret_proof` cho Facebook, whitelist `redirect_uri` tuyệt đối. **Không tự động gộp tài khoản** khi email từ provider chưa xác minh (đặc biệt Facebook).
  - **Quên mật khẩu**: token ≥ 256-bit lưu băm SHA-256, TTL 15 phút, single-use, trả `202` chống liệt kê email, thu hồi toàn bộ refresh token family sau khi đổi mật khẩu.
- [ ] **RustFS & Presigned URL**: Bucket `uploads` là `private`, cấm `public-read` và liệt kê ẩn danh. Server tự sinh object key `users/{user_id}/{uuid4}` hoặc `workspaces/{ws_id}/...` (không dùng tên file client). Presigned PUT ≤ 5 phút, presigned GET ≤ 2 phút (`Content-Disposition: attachment`). Dedupe cùng SHA-256 khác tác giả **không bao giờ dùng chung physical object** và không lộ danh tính tác giả khác.
- [ ] **Nginx**: Chỉ Nginx publish port `80`/`443` (HTTP→HTTPS). HSTS, CSP chặt (không `'unsafe-inline'`, không CDN bên ngoài), `X-Content-Type-Options: nosniff`, `frame-ancestors 'none'`, `Referrer-Policy`, `server_tokens off`, `limit_req`/`limit_conn`, giới hạn `client_max_body_size`. Tắt buffering (`proxy_buffering off`, `X-Accel-Buffering: no`) cho cả chatbot SSE và `/api/v1/events/stream`.
- [ ] **Chống Prompt Injection & Revision Advisor an toàn**: Nội dung tệp/người dùng bọc trong khối phân tách nhãn ngẫu nhiên mỗi request kèm chỉ dẫn bỏ qua lệnh bên trong; validate đầu ra LLM bằng Pydantic; không bao giờ thực thi đầu ra LLM. Revision Advisor **cấm tuyệt đối** đưa mẹo vượt/lách bộ phát hiện AI hay viết lại toàn bài hộ người dùng.
- [ ] **Share Links, Export, API Keys & Webhooks**:
  - Share link `/r/{token}`: token ≥ 256-bit chỉ lưu băm, mật khẩu tùy chọn băm Argon2id, TTL, đếm lượt xem nguyên tử, `X-Robots-Tag: noindex`, `Cache-Control: no-store`, chế độ ẩn danh tác giả.
  - Export CSV/XLSX: bắt buộc vô hiệu hóa công thức (formula injection: tiền tố `'` cho ô bắt đầu `=`, `+`, `-`, `@`, `\t`, `\r`) + UTF-8 BOM. PDF có mã QR ký HMAC (`/verify/{code}`) + SHA-256 kiểm toàn vẹn.
  - API Keys (`Bearer ak_...`): chỉ hiển thị 1 lần lúc tạo, lưu băm + prefix, giới hạn scope & TTL, quyền thực thi luôn là tập con (`⊆`) quyền hiện tại của chủ key.
  - Webhooks: **chống SSRF nghiêm ngặt** (chỉ HTTPS, chặn private/loopback/link-local/metadata/IPv6 nội bộ, resolve-and-pin IP trước khi kết nối, cấm redirect), ký `HMAC-SHA256` kèm timestamp chống replay.
- [ ] **Audit Log bất biến & Quyền riêng tư**: Bảng `audit_logs` chỉ cho phép `INSERT` (chặn `UPDATE`/`DELETE` ở tầng DB + optional `prev_hash` hash-chain), tự động redact trường nhạy cảm trong `before`/`after` JSONB. Không log nội dung tệp, mật khẩu, token, PII hay header `Authorization`/`Cookie`. Cross-workspace similarity chỉ kích hoạt khi **cả 2 workspace bật opt-in** và chỉ trả %/metadata đã che danh tính.

---

## 6. Quy tắc kiểm thử (Testing)

- Mỗi endpoint bắt buộc có đủ 4 nhóm test: **(1) thành công (happy path)**, **(2) lỗi nghiệp vụ/validation**, **(3) phân quyền/RBAC & IDOR (user A vs user B → 404; sai role trong workspace → 403)**, **(4) đầu vào độc hại/biên**.
- Bắt buộc có **Architecture Contract Tests** (`import-linter` + AST check 4 tầng) và **RBAC Security Tests** (parametrized matrix mọi `role × permission` + scanner xác nhận 100% endpoint khai báo permission hoặc `@public_endpoint`).
- **Không mock DB** cho test phân quyền, ràng buộc dữ liệu, migration, race condition (invite/share view limit/calendar optimistic lock), hay immutability của `audit_logs` (dùng PostgreSQL thật).
- **Không gọi DeepSeek API, Google/Facebook OAuth hay SMTP ngoài thật** trong test tự động/CI; luôn dùng `FakeDeepSeekClient`, `FakeOAuthProvider` và Mailpit/fake mailer triển khai cùng interface.
- Mục tiêu coverage: backend **≥ 85%** toàn cục; các module `auth`, `policy` (RBAC), `storage`, `webhook` (SSRF) **≥ 95%**.
- Toàn bộ test phải chạy được bằng một lệnh duy nhất: `make test`.

---

## 7. Quy tắc làm việc theo Phase (v2 — 14 Phases)

1. Đọc `Prompts/_context-v2.md`, `Prompts/00-repo-audit.md`, `AGENTS.md`, `docs/tech-stack.md` và các spec liên quan trong `docs/specs/01..17.md` cùng prompt phase tương ứng (`Prompts/phase-01..14.md`).
2. Làm **đúng một phase mỗi lần**; **cấm** triển khai trước tính năng của phase sau.
3. **Danh sách 14 Phase v2**:
   - **Phase 0**: Cập nhật `AGENTS.md`, `docs/tech-stack.md`, `docs/specs/01..17.md` (chỉ tài liệu, không sửa code).
   - **Phase 1**: Baseline & tái cấu trúc 4 tầng (`routes/controllers/services/repositories`) + `import-linter` + Mailpit + worker 2 hàng đợi (`analysis`, `default`).
   - **Phase 2**: RBAC Policy Engine (`app/core/policy.py`, `require()`, route scanner, admin audit).
   - **Phase 2.1**: Đa ngôn ngữ `vi` ↔ `en` đầu-cuối (FE `i18next` + Stitch design tokens, BE `app/core/i18n.py`, email `{vi,en}`, `output_language` AI, `docs/i18n.md`).
   - **Phase 3**: Auth v2 (Quên mật khẩu, xác minh email, hồ sơ & avatar strip EXIF, OAuth Google/Facebook PKCE, lịch sử đăng nhập).
   - **Phase 4**: Workspace & Campaign (đợt nộp, thành viên, lời mời email/code, chính sách loại tệp & ngưỡng gắn cờ).
   - **Phase 5**: Calendar quản lý đợt nộp (lịch kiểu Google Calendar, `If-Match`/ETag optimistic concurrency, kéo thả/thay đổi hạn, múi giờ `Asia/Ho_Chi_Minh`).
   - **Phase 6**: Documents, Versions, Folders, Tags, Dedupe SHA-256, 30-day Trash, Copy/Cut/Paste & `HotkeyManager`.
   - **Phase 7**: Hàng đợi tác vụ (`jobs`), Realtime SSE (`/api/v1/events/stream`) & Thông báo (in-app + email).
   - **Phase 8**: Forensics AI-only v2 (gỡ hoàn toàn `manipulation`, EXIF/XMP có cấu trúc, ELA hỗ trợ AI, Re-run, Compare versions & **Revision Advisor**).
   - **Phase 9**: Hệ thống kiểm tra tương đồng / đạo văn (`backend/app/similarity/`, winnowing, pHash/dHash, Reference Library, cross-workspace opt-in).
   - **Phase 10**: Kiểm duyệt, Gắn cờ, Ghi chú vị trí & Kháng cáo (Review Queue, state machine, Appeal & final lock).
   - **Phase 11**: Chia sẻ báo cáo bảo mật (`/r/{token}`), Xuất PDF+QR (`/verify/{code}`), CSV/XLSX an toàn, API Keys & Webhooks (chống SSRF + HMAC).
   - **Phase 12**: Admin Console, Analytics Dashboard, Audit Log bất biến & Cấu hình động (`system_settings`).
   - **Phase 13**: Frontend Stitch Integration (S00..S14 → React sạch, không CDN/inline, dark/light, WCAG AA).
   - **Phase 14**: Hardening, Performance, Security Audit, E2E 7 hành trình v2 & Release Checklist.
4. **Cấm** tự thêm dependency mới khi chưa cập nhật và ghi rõ rủi ro bảo mật vào `docs/tech-stack.md`.
5. Nếu yêu cầu thiếu hoặc mâu thuẫn, **dừng và hỏi lại người dùng** thay vì tự đoán.
6. Khi kết thúc phase, luôn báo cáo đủ 4 mục: (a) danh sách file tạo/sửa, (b) lệnh chạy, (c) kết quả test/lint, (d) các rủi ro hoặc việc còn tồn.
7. **Atomic Commits**: Sau khi hoàn thành và kiểm thử xanh mỗi đơn vị công việc/phase, thực hiện **atomic commit** (Conventional Commits: `feat(...)`, `fix(...)`, `chore(...)`, `docs(...)`, `test(...)`, `refactor(...)`). Tuyệt đối không stage `.env`, `secrets/`, `nginx/certs/` hay artifact rác; kiểm tra `git status` và `gitleaks` sạch trước/sau commit.

---

## 8. Điều TUYỆT ĐỐI CẤM

- Cấm giữ lại, tính toán hoặc hiển thị `manipulation_probability`, *"% chỉnh sửa"* hay bất kỳ tín hiệu phát hiện chỉnh sửa ảnh/tài liệu nào trong v2.
- Cấm vi phạm kiến trúc 4 tầng (ví dụ: viết SQL trong `routes/` hoặc `controllers/`, `import fastapi` trong `services/`, gọi DeepSeek/forensics trực tiếp trong request upload).
- Cấm tạo endpoint không khai báo permission (`require(...)`) hoặc không đánh dấu `@public_endpoint`.
- Cấm đưa CDN Tailwind, Google Fonts link ngoài, `<script>` inline hay `onclick=` từ Stitch HTML vào mã nguồn React production.
- Cấm cho phép Revision Advisor gợi ý cách né/lách bộ phát hiện AI (*"humanizer"*, *"bypass AI detector"*) hoặc viết lại nguyên bài thay người dùng.
- Cấm gửi webhook tới IP nội bộ/loopback/link-local/metadata hoặc theo dõi HTTP redirect (SSRF).
- Cấm `UPDATE` hoặc `DELETE` bản ghi `audit_logs`.
- Cấm commit `.env`, `secrets/`, API key, private key hoặc credential thật vào Git.
- Cấm đưa `DEEPSEEK_API_KEY` hoặc gọi trực tiếp DeepSeek từ frontend.
- Cấm mở public-read trên bucket RustFS hoặc publish port DB/Redis/RustFS/Backend ra host.
- Cấm lưu access/refresh token trong `localStorage`, `sessionStorage` hoặc URL query string.
- Cấm tắt kiểm tra chứng chỉ TLS (trừ cờ dev có tài liệu rõ cho test cục bộ) hoặc tắt kiểm tra chữ ký JWT.
- Cấm dùng `eval`, `exec`, `pickle`, `yaml.load` không an toàn hoặc `dangerouslySetInnerHTML` trên dữ liệu người dùng/LLM.
- Cấm trả stacktrace, truy vấn SQL hay đường dẫn hệ thống nội bộ cho client.
- Cấm hiển thị kết luận tuyệt đối kiểu *"chắc chắn là AI"* hoặc *"100% đạo văn"*; luôn kèm `confidence`, `limitations` và nhãn *"ước lượng, không phải bằng chứng pháp lý"*.

---

## 9. Định nghĩa Done (chung cho mọi Phase)

Một phase chỉ được coi là hoàn thành khi đạt đủ tất cả tiêu chí sau:
1. Toàn bộ deliverable và yêu cầu trong prompt phase (`Prompts/phase-*.md`) và spec tương ứng (`docs/specs/01..17.md`) đã hoàn thiện.
2. `make lint` không có lỗi (gồm `ruff`, `mypy --strict`, `import-linter`, AST 4-layer check, `eslint`, `tsc --noEmit`); `make test` xanh 100% (không skip/xfail gian lận) và đạt ngưỡng coverage yêu cầu.
3. Không vi phạm bất kỳ mục nào trong **Mục 4 (4-layer & Stitch)**, **Mục 5 (Bảo mật & RBAC)** và **Mục 8 (Điều cấm)**; `gitleaks` / công cụ quét bảo mật không có cảnh báo mức cao.
4. `docker compose config` hợp lệ và hệ thống chạy được bằng `make up` (từ Phase 1 trở đi).
5. Cập nhật tài liệu liên quan (nếu thay đổi spec/tech-stack) và trình bày báo cáo kết thúc phase đầy đủ.
