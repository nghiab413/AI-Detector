# 02 — Đặc tả Kiến trúc Hệ thống (`docs/specs/02-architecture.md`)

Tài liệu này mô tả kiến trúc thành phần, luồng dữ liệu đầu-cuối, các sơ đồ tuần tự cho những luồng trọng yếu và ranh giới tin cậy (Trust Boundaries) của **AIDetector**.

---

## 1. Sơ đồ Thành phần Tổng thể

```mermaid
flowchart LR
    subgraph EXT["Vùng không tin cậy (Internet / Host)"]
        Browser["Trình duyệt (React SPA)"]
    end

    subgraph EDGE["Mạng edge (chỉ Nginx publish 80/443)"]
        Nginx["Nginx Reverse Proxy\nTLS + Headers + Rate Limit + SSE"]
    end

    subgraph INT["Mạng internal (internal: true — cô lập)"]
        FE["Frontend Static\n(Nginx unprivileged)"]
        BE["Backend API\n(FastAPI + Pydantic v2)"]
        Worker["Worker (arq)\nValidator + Extractor + Forensics + Aggregator"]
        PG[("PostgreSQL 16\nMetadata + Auth + Results")]
        Redis[("Redis 7\nQueue + Rate Limit + Cache")]
        RustFS[("RustFS (S3)\nBucket private: uploads")]
    end

    subgraph EGRESS["Mạng egress (không publish port)"]
        DeepSeek["DeepSeek API\nhttps://api.deepseek.com\n(Chỉ nhận văn bản/JSON)"]
    end

    Browser -- "HTTPS :443" --> Nginx
    Nginx -- "/" --> FE
    Nginx -- "/api/v1/*" --> BE
    Nginx -- "/storage/* (Presigned only)" --> RustFS

    BE --> PG
    BE --> Redis
    BE --> RustFS
    BE -. "HTTPS (SSE Chat)" .-> DeepSeek

    Worker --> PG
    Worker --> Redis
    Worker --> RustFS
    Worker -. "HTTPS (Text Judge + Report)" .-> DeepSeek
```

### Trách nhiệm từng thành phần
- **Nginx**: Điểm vào duy nhất của toàn hệ thống. Xử lý TLS termination, ép HTTPS, gắn header bảo mật, giới hạn kích thước request và tần suất cơ bản, định tuyến `/` → `frontend`, `/api/v1/` → `backend`, `/storage/` → `rustfs` (giữ nguyên `Host` để hợp lệ chữ ký AWS SigV4), tắt buffering riêng cho đường SSE.
- **Frontend**: Phục vụ bundle tĩnh React. Không chứa bí mật; giữ access token trong bộ nhớ JS; tải tệp trực tiếp lên `/storage/` qua presigned URL; đọc SSE qua `fetch` streaming.
- **Backend API**: Xác thực & phân quyền, sinh presigned URL, quản lý tài nguyên người dùng, đẩy job vào Redis (`arq`), phục vụ báo cáo phân tích và làm proxy streaming SSE tới DeepSeek cho chatbot. **Không bao giờ** parse tệp nhị phân người dùng trong tiến trình API.
- **Worker (`arq`)**: Chạy trong container cô lập tài nguyên. Tải stream tệp từ RustFS vào `tmpfs` tạm, kiểm tra an toàn (magic bytes, zip/pixel bomb, XXE, macro/JS), trích xuất nội dung, chạy pipeline pháp y ảnh/văn bản, gọi DeepSeek khi cần văn bản/giải thích, tổng hợp điểm và lưu kết quả + derived heatmap.
- **PostgreSQL 16**: Lưu thông tin người dùng, refresh token băm, metadata tệp, phiên phân tích, tín hiệu, phiên chat, audit logs.
- **Redis 7**: Hàng đợi job cho `arq` (DB 0), bộ đếm rate-limit & khóa tạm thời đăng nhập (DB 1), cache kết quả DeepSeek ngắn hạn nếu cần (DB 2).
- **RustFS**: Lưu trữ object nhị phân trong bucket `uploads` chế độ `private` theo prefix `users/{user_id}/{uuid4}` và ảnh dẫn xuất `users/{user_id}/derived/{analysis_id}/...`.
  - **Cơ chế ký Presigned URL qua Nginx `/storage/` (không lộ `rustfs:9000`)**: `StorageService` dùng endpoint nội bộ `http://rustfs:9000` cho `HEAD`/`DELETE`/`LIST`/`GET` từ backend/worker; khi ký presigned URL cho trình duyệt, `botocore` ký theo origin công khai (`https://<public_host>`) với path-style `/uploads/users/...` (khớp `Host: $http_host` mà Nginx giữ nguyên và khớp Canonical URI sau khi Nginx áp dụng `rewrite ^/storage/(.*)$ /$1 break;`), sau đó chèn tiền tố `/storage` vào đường dẫn URL trả cho client (`https://<public_host>/storage/uploads/users/...`).

---

## 2. Luồng Dữ liệu Đầu-Cuối (Upload → Xác thực → Phân tích → Kết quả)

```text
1. Client ──POST /api/v1/files/presign-upload──► Backend
   Backend kiểm tra quota, whitelist MIME/size → sinh key users/{uid}/{uuid4}
   → tạo record files(status='pending') → ký presigned PUT/POST (TTL ≤ 300s) → trả Client.

2. Client ──PUT/POST https://<host>/storage/uploads/users/{uid}/{uuid4}?...──► Nginx ──► RustFS
   RustFS xác thực chữ ký SigV4, Content-Type, Content-Length → lưu object.

3. Client ──POST /api/v1/files/{id}/complete──► Backend
   Backend kiểm tra owner_id → HEAD object trên RustFS (khớp size/etag)
   → cập nhật files(status='uploaded') → đẩy job validate_and_extract vào Redis.

4. Worker lấy job validate_and_extract:
   Tải object vào tmpfs tạm → kiểm tra magic bytes, kích thước, zip/pixel/XML/PDF safety
   → nếu độc hại/lỗi: files(status='rejected', reject_reason=...) + xóa tmpfs
   → nếu hợp lệ: trích metadata/text/ảnh chuẩn hóa → files(status='ready', sha256=...) + xóa tmpfs.

5. Client ──POST /api/v1/analyses {file_id}──► Backend
   Backend kiểm tra owner_id & file.status=='ready' → kiểm tra idempotency / cache
   → tạo analyses(status='queued') → đẩy job run_analysis vào Redis.

6. Worker lấy job run_analysis:
   analyses(status='running')
   ├─ Nếu Ảnh: chạy forensics/* cục bộ (EXIF, C2PA, ELA, Noise, Copy-Move, FFT, Double-JPEG)
   │           → lưu heatmap vào RustFS (users/{uid}/derived/{aid}/ela_heatmap.png)
   │           → Aggregator tính điểm
   │           → gửi CHỈ JSON tín hiệu tới DeepSeek để viết giải thích + hướng khắc phục.
   └─ Nếu PDF/DOCX: chạy tín hiệu văn bản cục bộ + metadata tài liệu + (ảnh nhúng → forensics)
                    → bọc văn bản chống prompt injection gửi DeepSeek-judge (tín hiệu phụ)
                    → Aggregator tính điểm
                    → DeepSeek sinh báo cáo giải thích + hướng khắc phục (fallback mẫu nếu lỗi).
   Lưu analysis_signals + cập nhật analyses(status='done', progress=100).

7. Client ──GET /api/v1/analyses/{id}──► Backend
   Backend lọc owner_id → sinh presigned GET ngắn hạn (≤ 120s) cho heatmap (nếu có) → trả AnalysisResult.
```

---

## 3. Sơ đồ Tuần tự (Sequence Diagrams)

### 3.1 Xác thực & Xoay vòng Refresh Token (Auth / Refresh)
```mermaid
sequenceDiagram
    autonumber
    actor U as Trình duyệt
    participant N as Nginx
    participant B as Backend API
    participant R as Redis
    participant DB as PostgreSQL

    U->>N: POST /api/v1/auth/login {email, password}
    N->>B: Proxy + X-Real-IP
    B->>R: Kiểm tra rate-limit (IP + email) & lockout
    B->>DB: Tìm user theo LOWER(email)
    B->>B: Verify Argon2id (hoặc dummy hash nếu không tồn tại)
    alt Thành công
        B->>DB: Lưu refresh_tokens(token_hash=SHA256, family_id, expires_at)
        B->>DB: Ghi audit_logs(login_success)
        B-->>U: 200 {access_token, expires_in, user} + Set-Cookie(refresh_token; HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth) + csrf_token
    else Thất bại
        B->>R: Tăng bộ đếm thất bại / kích hoạt khóa tạm lũy tiến
        B->>DB: Ghi audit_logs(login_failed)
        B-->>U: 401 Thông báo chung ("Email hoặc mật khẩu không đúng")
    end

    Note over U,B: Khi access_token hết hạn (sau 10–15 phút)
    U->>N: POST /api/v1/auth/refresh (Cookie: refresh_token + Header: X-CSRF-Token & Origin)
    N->>B: Proxy
    B->>B: Kiểm tra CSRF (Origin/Sec-Fetch-Site + double-submit)
    B->>DB: Tìm bản ghi theo SHA256(refresh_token) với khóa FOR UPDATE
    alt Token hợp lệ & chưa từng dùng
        B->>DB: Tạo token mới cùng family_id; đánh dấu token cũ replaced_by=new_id, revoked_at=NOW()
        B-->>U: 200 {access_token mới} + Set-Cookie(refresh_token mới)
    else Token đã bị dùng trước đó (Reuse Detection!)
        B->>DB: Thu hồi TOÀN BỘ family_id (revoked_at=NOW()) + audit_logs(token_reuse_detected)
        B-->>U: 401 Xóa cookie, buộc đăng nhập lại
    end
```

### 3.2 Tải tệp lên qua Presigned URL (Upload & Validate)
```mermaid
sequenceDiagram
    autonumber
    actor U as Trình duyệt
    participant N as Nginx
    participant B as Backend API
    participant S as RustFS
    participant Q as Redis (arq)
    participant W as Worker
    participant DB as PostgreSQL

    U->>N: POST /api/v1/files/presign-upload {filename, content_type, size_bytes}
    N->>B: Proxy (Bearer JWT)
    B->>DB: Kiểm tra quota user; tạo files(id, owner_id, object_key="users/{uid}/{uuid4}", status="pending")
    B->>B: Ký Presigned PUT/POST (Host công khai /storage/, TTL ≤ 300s, ràng buộc Content-Type & size)
    B-->>U: 201 {file_id, upload_url, method, headers/fields, expires_at}

    U->>N: PUT/POST /storage/uploads/users/{uid}/{uuid4}?X-Amz-Signature=...
    N->>S: Proxy giữ nguyên Host & Signature
    S-->>U: 200 OK (ETag)

    U->>N: POST /api/v1/files/{id}/complete
    N->>B: Proxy (Bearer JWT)
    B->>DB: Tìm file theo (id, owner_id) (không khớp -> 404)
    B->>S: HEAD object (kiểm tra tồn tại, size thực tế ≤ limit)
    B->>DB: Cập nhật files(status="uploaded", actual_size, etag)
    B->>Q: Enqueue validate_and_extract(file_id)
    B-->>U: 202 {file_id, status: "uploaded"}

    Q->>W: Dispatch validate_and_extract(file_id)
    W->>DB: Cập nhật status="validating"
    W->>S: Stream object vào tmpfs tạm
    W->>W: Kiểm tra magic bytes, pixel/zip/PDF/XML safety, trích xuất metadata/text
    alt Hợp lệ
        W->>DB: Cập nhật status="ready", detected_mime, sha256, extracted_meta
    else Độc hại / Hỏng
        W->>DB: Cập nhật status="rejected", reject_reason (an toàn)
    end
    W->>W: Xóa sạch thư mục tạm
```

### 3.3 Phân tích nội dung (Analysis Pipeline)
```mermaid
sequenceDiagram
    autonumber
    actor U as Trình duyệt
    participant B as Backend API
    participant DB as PostgreSQL
    participant Q as Redis (arq)
    participant W as Worker
    participant S as RustFS
    participant DS as DeepSeek API

    U->>B: POST /api/v1/analyses {file_id}
    B->>DB: Kiểm tra file thuộc owner_id & status=="ready" (sai owner -> 404)
    B->>DB: Kiểm tra cache/idempotency theo (file_id, algorithm_version)
    B->>DB: Tạo analyses(status="queued", progress=0)
    B->>Q: Enqueue run_analysis(analysis_id)
    B-->>U: 202 {analysis_id, status: "queued"}

    Q->>W: Dispatch run_analysis(analysis_id)
    W->>DB: Cập nhật status="running", progress=10
    W->>S: Đọc tệp vào tmpfs tạm
    alt Tệp Ảnh
        W->>W: Chạy song song forensics/* (timeout từng tín hiệu)
        W->>S: Lưu heatmap overlay vào users/{uid}/derived/{aid}/ela.png
    else Tệp PDF / DOCX
        W->>W: Chạy tín hiệu thống kê văn bản + metadata + (ảnh nhúng -> forensics)
        W->>DS: DeepSeek-judge (văn bản bọc delimiter ngẫu nhiên, JSON schema)
        DS-->>W: JSON tín hiệu phụ
    end
    W->>W: Aggregator tính ai_probability, manipulation_probability, confidence, verdict_level
    W->>DS: Sinh giải thích & hướng khắc phục từ JSON tín hiệu (fallback mẫu nếu lỗi)
    DS-->>W: JSON explanation + remediation
    W->>DB: Lưu analysis_signals + cập nhật analyses(status="done", progress=100)
    W->>W: Xóa sạch tmpfs tạm

    U->>B: GET /api/v1/analyses/{id} (polling qua TanStack Query)
    B->>DB: Truy vấn theo (id, owner_id)
    B->>B: Sinh presigned GET (≤ 120s) cho overlay ảnh (nếu có)
    B-->>U: 200 AnalysisResult
```

### 3.4 Chatbot Giải thích theo thời gian thực (SSE Streaming)
```mermaid
sequenceDiagram
    autonumber
    actor U as Trình duyệt (fetch + AbortController)
    participant N as Nginx (proxy_buffering off)
    participant B as Backend API
    participant R as Redis
    participant DB as PostgreSQL
    participant DS as DeepSeek API

    U->>N: POST /api/v1/chat/sessions/{id}/messages (Authorization: Bearer JWT)
    N->>B: Proxy SSE (Connection: keep-alive)
    B->>DB: Kiểm tra session thuộc owner_id (sai -> 404); tải tóm tắt analysis + lịch sử gần đây
    B->>R: Kiểm tra rate limit chat, phiên đồng thời & ngân sách token ngày
    B->>DB: Lưu chat_messages(role="user")
    B->>B: Dựng prompt (system cố định + JSON phân tích + lịch sử + câu hỏi bọc delimiter)
    B->>DS: POST /chat/completions {stream: true}
    loop Stream token từ DeepSeek
        DS-->>B: chunk delta
        B->>B: Kiểm tra bộ lọc an toàn đầu ra (chặn rò bí mật)
        B-->>N: event: token\ndata: {"delta":"..."}
        N-->>U: Chuyển tiếp ngay không đệm
    end
    alt Hoàn tất bình thường
        B->>DB: Lưu chat_messages(role="assistant", truncated=false)
        B-->>U: event: done\ndata: {"message_id":"...","truncated":false}
    else Client ngắt kết nối giữa chừng
        U--xN: Abort / Close socket
        N--xB: Client disconnected
        B--xDS: Hủy request upstream ngay lập tức
        B->>DB: Lưu chat_messages(role="assistant", truncated=true)
    else Upstream lỗi 429/5xx/timeout
        B-->>U: event: error\ndata: {"code":"UPSTREAM_UNAVAILABLE","message":"..."}
    end
```

---

## 4. Ranh giới Tin cậy (Trust Boundaries)

| ID | Ranh giới | Dữ liệu đi qua | Cơ chế kiểm soát bắt buộc |
|---|---|---|---|
| **TB-1** | Trình duyệt ↔ Nginx (`edge`) | HTTP/HTTPS request, cookie, Bearer JWT, dữ liệu tải lên | TLS 1.2/1.3, redirect 80→443, security headers, rate limit, `client_max_body_size`, chỉ cho phép path `/`, `/api/v1/`, `/storage/`. |
| **TB-2** | Nginx ↔ Backend / Frontend / RustFS | Request đã định tuyến | Mạng `internal: true`; không publish port nội bộ ra host; Nginx không giữ bí mật ứng dụng; `/storage/` chỉ hoạt động khi có chữ ký SigV4 hợp lệ từ Backend. |
| **TB-3** | Backend API ↔ PostgreSQL / Redis / RustFS | Truy vấn SQL, lệnh Redis, thao tác S3 | Luôn lọc `owner_id` ở tầng query/service; parameterized query (SQLAlchemy); credential riêng quyền tối thiểu cho RustFS; không lưu plaintext password/refresh token. |
| **TB-4** | Worker ↔ Tệp không tin cậy của người dùng | Ảnh, PDF, DOCX nhị phân từ RustFS | Cô lập hoàn toàn khỏi API; chạy non-root, `read_only` rootfs, `tmpfs` có `noexec,nosuid,nodev` bị xóa sau mỗi job, giới hạn RAM/CPU/PID, timeout cứng, validator magic bytes + zip/pixel/XML/PDF safety. |
| **TB-5** | Backend / Worker ↔ DeepSeek API (`egress`) | Văn bản trích xuất, câu hỏi chat, JSON tín hiệu | `DEEPSEEK_API_KEY` nạp qua `SecretStr`, không log; chống prompt injection (delimiter ngẫu nhiên + chỉ dẫn bỏ qua lệnh); validate JSON đầu ra bằng Pydantic; giới hạn ngân sách token & circuit breaker. |
