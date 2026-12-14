# Đặc tả Kiến trúc Hệ thống — AIDetector v2 (`docs/specs/02-architecture.md`)

## 1. Tổng quan kiến trúc triển khai

Hệ thống vận hành qua Docker Compose với **3 vùng mạng cô lập**:
- `edge`: chỉ `nginx` mở cổng `80`/`443` ra host.
- `internal` (`internal: true`): `nginx`, `frontend`, `backend`, `worker-analysis`, `worker-default`, `postgres`, `redis`, `rustfs`, `mailpit` (dev). Các kho dữ liệu (`postgres`, `redis`, `rustfs`) không có lối ra internet.
- `egress` (không publish port): chỉ gắn cho `backend` (DeepSeek API, Google/Facebook OAuth) và 2 dịch vụ worker (`worker-analysis` gọi DeepSeek API; `worker-default` gửi Webhooks HTTPS đã qua bộ lọc SSRF và SMTP prod).

```mermaid
flowchart LR
    User["Browser / API Client"] -->|HTTPS 443| Nginx["Nginx Reverse Proxy"]

    subgraph InternalNet["Docker internal: true"]
        Nginx -->|"/, /r/, /verify/"| FE["Frontend SPA (React + Stitch Tokens)"]
        Nginx -->|"/api/v1/ & SSE /events/stream"| BE["Backend API (FastAPI 4-Layer)"]
        Nginx -->|"/storage/ (Presigned Only)"| RustFS["RustFS S3 (Private Bucket)"]

        BE --> PG[("PostgreSQL 16 + pg_trgm")]
        BE --> Redis[("Redis 7: RateLimit + arq + PubSub")]
        BE --> RustFS

        Redis -->|"queue: analysis"| WA["worker-analysis (arq)"]
        Redis -->|"queue: default"| WD["worker-default (arq)"]

        WA --> PG
        WA --> Redis
        WA --> RustFS

        WD --> PG
        WD --> Redis
        WD --> RustFS
        WD --> Mailpit["Mailpit SMTP (Dev Only)"]
    end

    subgraph EgressNet["Docker egress (HTTPS 443 only)"]
        BE --> DeepSeek["DeepSeek API"]
        BE --> OAuth["Google OIDC / Facebook Graph"]
        WA --> DeepSeek
        WD --> Webhooks["External Webhooks (SSRF-Filtered)"]
    end
```

---

## 2. Kiến trúc Backend 4 tầng (Bắt buộc & Tự động kiểm tra)

Backend tuân thủ chặt chẽ kiến trúc phân tầng một chiều:

```mermaid
flowchart TD
    R["Tầng 1: app/routes/ (HTTP, Schema, Deps, require(Permission))"] --> C["Tầng 2: app/controllers/ (authorize(), Transaction, DTO Map, @audited)"]
    C --> S["Tầng 3: app/services/ (Domain Logic thuần, HTTP-agnostic)"]
    S --> Repo["Tầng 4: app/repositories/ (SQLAlchemy duy nhất, Scope bắt buộc)"]
    Repo --> M["app/models/ (SQLAlchemy 2.0 ORM)"]

    C -.-> Policy["app/core/policy.py (RBAC Deny-by-Default)"]
    C -.-> Audit["app/core/audit.py (@audited)"]
    S -.-> JobQ["JobService.enqueue() → Redis arq"]
    JobQ -.-> Workers["app/workers/ (analysis & default)"]
    Workers --> Forensics["app/forensics/ (AI-only)"]
    Workers --> Sim["app/similarity/ (Winnowing + pHash)"]
```

### Quy tắc kiểm soát hợp đồng (`import-linter` + AST tests trong `make lint`)
1. **`app/routes/`**:
   - Chỉ khai báo đường dẫn, HTTP status, `response_model`, dependency (`get_current_user`, `require(Permission.X)`, rate limit) và gọi **đúng 1 hàm** trong `app/controllers/`.
   - **Cấm import**: `sqlalchemy`, `app.repositories`, `app.forensics`, `app.similarity`, `app.workers`, `aioboto3`, `boto3`, `httpx`.
2. **`app/controllers/`**:
   - Nhận DTO đã validate, gọi `policy.authorize(...)`, điều phối 1 hoặc nhiều `services/`, quản lý ranh giới `commit()`/`rollback()`, ánh xạ kết quả sang Response Schema, ghi audit qua `@audited` / `AuditService`.
   - **Cấm**: viết câu truy vấn SQLAlchemy trực tiếp; gọi trực tiếp `forensics`, `similarity` hay `DeepSeekClient`.
3. **`app/services/`**:
   - Chứa toàn bộ logic nghiệp vụ thuần túy, **HTTP-agnostic** (**cấm `import fastapi`**).
   - Ném domain exception chuẩn hóa (`NotFoundError`, `ForbiddenError`, `ConflictError`, `ValidationDomainError`, `RateLimitExceededError`) để exception handler trung tâm ánh xạ sang HTTP status.
   - Đẩy tác vụ nặng qua `JobService.enqueue(job_type, payload, queue=...)`.
4. **`app/repositories/`**:
   - **Nơi duy nhất** thực hiện truy vấn SQLAlchemy (`select`/`insert`/`update`/`delete`).
   - Mọi hàm truy vấn tài nguyên người dùng/workspace bắt buộc nhận tham số `scope: AccessScope` (`user_id`, `workspace_id`, `system_role`) và áp dụng điều kiện lọc ở cấp SQL.
   - **Cấm** tự gọi `session.commit()` (dùng `flush()` khi cần lấy ID).

---

## 3. Tách hai hàng đợi Worker (`analysis` & `default`) & Luồng Realtime SSE

Để tránh việc các đợt nộp 200 bài kiểm tra AI/Similarity làm chậm email reset mật khẩu, xuất PDF hay webhook, `arq` được tách làm **2 hàng đợi độc lập**:

| Hàng đợi (`queue_name`) | Dịch vụ chạy | Tác vụ xử lý | Timeout / Concurrency |
|---|---|---|---|
| `analysis` | `worker-analysis` | Xác thực tệp (magic/ZIP/PDF), trích xuất văn bản/EXIF/XMP, tín hiệu AI ảnh & văn bản, DeepSeek judge + Revision Advisor, kiểm tra Similarity (winnowing + pHash/dHash), sinh ảnh ELA | `job_timeout=180s`, `max_jobs=4` |
| `default` | `worker-default` | Gửi email (`aiosmtplib`), xuất PDF+QR / CSV / XLSX, gửi Webhook (kèm backoff retry), tổng hợp thông báo digest, dọn rác Trash quá hạn 30 ngày, dọn file mồ côi | `job_timeout=60s`, `max_jobs=10` |

### Luồng đẩy sự kiện Realtime (Redis Pub/Sub → SSE)
1. Khi `worker-analysis` hoặc `worker-default` cập nhật tiến trình/trạng thái `jobs` hoặc tạo `notifications`, worker ghi DB đồng thời `PUBLISH` sự kiện JSON vào kênh Redis `events:user:{user_id}` (và `events:workspace:{ws_id}` cho sự kiện hàng đợi review).
2. Endpoint `GET /api/v1/events/stream` xác thực JWT qua header `Authorization: Bearer` (client dùng `fetch` + `eventsource-parser`, **không** dùng query token), đăng ký subscribe Redis Pub/Sub tương ứng với quyền người dùng.
3. Mỗi sự kiện gắn `id` tăng dần (lưu buffer ngắn hạn trong Redis Stream/Sorted Set 5 phút) để hỗ trợ header `Last-Event-ID` khi client kết nối lại; kèm heartbeat `: ping` mỗi 15 giây.

---

## 4. Các sơ đồ tuần tự chính

### 4.1 Tải lên phiên bản tài liệu → Dedupe → Phân tích AI & Similarity → SSE
```mermaid
sequenceDiagram
    participant FE as Frontend
    participant API as Backend (4-Layer)
    participant S3 as RustFS (/storage)
    participant DB as PostgreSQL
    participant Q as Redis (arq + PubSub)
    participant WA as worker-analysis

    FE->>API: POST /workspaces/{ws}/campaigns/{c}/documents/init
    API->>DB: Kiểm tra quyền, hạn nộp (late?), chính sách MIME/size
    API-->>FE: presigned PUT URL (<= 5m) + upload_id
    FE->>S3: PUT object trực tiếp qua Nginx /storage/
    FE->>API: POST /documents/{id}/versions/complete
    API->>S3: HEAD object + tính/kiểm SHA-256
    API->>DB: Kiểm tra dedupe (cùng tác giả+campaign => 409; khác tác giả => cờ duplicate nội bộ)
    API->>DB: Tạo document_version + job(status=queued)
    API->>Q: Enqueue run_analysis & run_similarity (queue=analysis)
    API-->>FE: 202 Accepted (version_id, job_id)

    Q->>WA: Nhận job analysis
    WA->>S3: Tải object vào tmpfs cô lập
    WA->>WA: Validate + AI Forensics + DeepSeek Judge + Revision Advisor + Similarity
    WA->>S3: Lưu ảnh ELA (nếu là ảnh)
    WA->>DB: Lưu analyses, analysis_signals, revision_suggestions, similarity_results, cập nhật submission_status (flagged/pending_review)
    WA->>Q: PUBLISH job.completed + notification.created
    Q-->>API: Nhận PubSub
    API-->>FE: SSE event (job.completed) qua /api/v1/events/stream
```

### 4.2 Kiểm duyệt → Từ chối → Kháng cáo → Khóa kết quả
```mermaid
sequenceDiagram
    participant Rev as Reviewer
    participant Auth as Author
    participant API as Backend
    participant WD as worker-default

    Rev->>API: POST /submissions/{id}/reviews (decision=rejected, reason)
    API->>API: policy.authorize(REVIEW_DECIDE) + kiểm tra state machine
    API->>WD: Enqueue email + notification + webhook(review.decided)
    API-->>Rev: 200 OK (status=rejected)

    Auth->>API: POST /submissions/{id}/appeals (reason + attachment_ids)
    API->>API: Kiểm tra owner & trạng thái rejected (chưa appealed)
    API->>WD: Enqueue email + notification tới Reviewer
    API-->>Auth: 201 Created (status=appealed)

    Rev->>API: POST /appeals/{appeal_id}/resolve (decision=approved|rejected)
    API->>API: Chuyển trạng thái cuối (is_final=true), ghi audit_logs
    API->>WD: Enqueue email + webhook(appeal.resolved)
```

### 4.3 Đăng nhập OAuth (Google OIDC / Facebook) với PKCE
```mermaid
sequenceDiagram
    participant FE as Frontend
    participant API as Backend
    participant Redis as Redis
    participant IdP as Google / Facebook

    FE->>API: GET /api/v1/auth/oauth/{provider}/start
    API->>Redis: Lưu state, code_verifier (PKCE), nonce (TTL 10m)
    API-->>FE: 302 / JSON authorize_url (kèm code_challenge S256)
    FE->>IdP: Người dùng xác nhận đăng nhập
    IdP-->>FE: Redirect /auth/oauth/callback?code=...&state=...
    FE->>API: POST /api/v1/auth/oauth/{provider}/callback {code, state}
    API->>Redis: Lấy & xóa ngay state/code_verifier/nonce (single-use)
    API->>IdP: Đổi code lấy token (kèm code_verifier; Facebook kèm appsecret_proof)
    API->>API: Verify ID token JWKS + nonce (Google) / Graph profile (Facebook)
    API->>API: Kiểm tra email_verified (CẤM auto-link nếu chưa verify)
    API-->>FE: Access token (JSON) + Refresh cookie (HttpOnly; Secure; SameSite=Strict)
```

---

## 5. Ranh giới bảo mật Nginx & Frontend

- Nginx phục vụ static bundle của `frontend` với **CSP nghiêm ngặt** (không `'unsafe-inline'`, không CDN bên ngoài; font nạp từ `'self'` tại `/fonts/`).
- Nginx cấu hình `proxy_buffering off; proxy_cache off; proxy_read_timeout 3600s;` riêng cho hai đường dẫn SSE:
  - `/api/v1/chat/sessions/*/messages`
  - `/api/v1/events/stream`
- Nginx áp dụng giới hạn `client_max_body_size` phù hợp với trần dung lượng cấu hình (để cấu hình động `system_settings` không bao giờ vượt quá trần Nginx).
- Mọi link chia sẻ `/r/{token}` gắn header `X-Robots-Tag: noindex, nofollow` và `Cache-Control: no-store`.
