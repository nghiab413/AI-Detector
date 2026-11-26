# Mô hình Đe dọa — AIDetector (`docs/threat-model.md`)

Tài liệu cập nhật mô hình đe dọa theo phương pháp **STRIDE** dựa trên kiến trúc thực tế và các kiểm soát đã triển khai, kiểm chứng từ Phase 1 đến Phase 11.

---

## 1. Biên giới Tin cậy (Trust Boundaries)

```text
[Internet / Trình duyệt — Không tin cậy]
        │  HTTPS :443 (TLS 1.2/1.3)
════════╪══════════ Trust Boundary 1 (Edge) ══════════
        ▼
[Nginx Reverse Proxy (mạng edge + internal)]
   ├── / , /login , /dashboard ... ──► [Frontend Static Nginx (internal only, no secrets)]
   ├── /api/v1/* (SSE no-buffer)   ──► [Backend FastAPI (internal + egress)]
   └── /storage/uploads/*          ──► [RustFS S3 Private Bucket (internal only)]
        │
════════╪══════════ Trust Boundary 2 (Core Data & Sandbox) ══════════
        ├──► [PostgreSQL 16 (internal only)]
        ├──► [Redis 7 + arq queue (internal only)]
        └──► [Worker Sandbox: non-root, read_only, tmpfs 0700 noexec, cap_drop ALL]
                    │  HTTPS :443 (egress only — text/JSON only, NEVER raw files/pixels)
════════╪══════════ Trust Boundary 3 (Third-Party LLM) ══════════
                    ▼
             [DeepSeek API]
```

---

## 2. Phân tích STRIDE & Trạng thái Giảm thiểu

| ID | Thành phần | Loại STRIDE | Kịch bản tấn công | Kiểm soát đã triển khai & Kiểm chứng | Rủi ro tồn dư |
|---|---|---|---|---|---|
| `TM-01` | Nginx Edge | Spoofing / Tampering / DoS | Nghe lén HTTP; giả mạo `X-Forwarded-For` vượt rate limit; gửi `TRACE`/scanner tự động; upload payload khổng lồ | Redirect 80→443 (301); TLS 1.2/1.3 modern ciphers; `limit_req` theo `$binary_remote_addr` + ghi đè `X-Real-IP`; chặn method ngoài allowlist (`405`) & scanner UA (`403`); giới hạn `client_max_body_size`; chỉ mở cổng 80/443. | Tự phòng vệ DDoS tầng L3/L4 cần CDN/WAF phía trước khi triển khai public lớn. |
| `TM-02` | Auth & JWT | Spoofing / Elevation | Brute-force mật khẩu; liệt kê email tồn tại; `alg=none` hoặc giả `kid`; trộm refresh token dùng lại; CSRF lên `/auth/refresh` | Argon2id (64 MiB) + dummy hash; `register` trả `202` đồng nhất; progressive lockout IP+email; `algorithms=["HS256"]` cố định + xoay vòng `kid`; refresh băm SHA-256 + `FOR UPDATE` + reuse detection thu hồi cả `family_id`; cookie `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth` + CSRF double-submit & `Origin`/`Sec-Fetch-Site`. | Nếu máy khách bị nhiễm malware cục bộ có quyền đọc RAM trình duyệt, access token 15 phút có thể bị lấy trong ngắn hạn (giảm thiểu bằng TTL ngắn + `logout-all`). |
| `TM-03` | Backend API | Info Disclosure / Elevation (IDOR) | User B đoán UUID đọc/xóa tệp, phân tích, phiên chat của User A; SQL injection qua `sort_by`; lộ stacktrace/secret qua lỗi 500 | Mọi truy vấn ép `owner_id = current_user.id` từ JWT; trả `404 RESOURCE_NOT_FOUND` đồng nhất (đã test ma trận 11 endpoint); whitelist `sort_by`; ORM parameterized queries; unified `ErrorResponse` + `SecretStr` + log redactor. | Thấp — đã kiểm thử tự động trên PostgreSQL thật. |
| `TM-04` | RustFS Storage | Info Disclosure / Tampering | Liệt kê/đọc bucket ẩn danh; path traversal qua tên tệp; upload tệp quá dung lượng hoặc sai MIME; lộ `rustfs:9000` | Bucket `uploads` private; IAM app tối thiểu; server tự sinh key `users/{uid}/{uuid4}`; presigned PUT ≤ 300s + hậu kiểm `HEAD` ở `/complete`; presigned GET ≤ 120s ép `Content-Disposition: attachment`; proxy qua Nginx `/storage/uploads/`. | Presigned URL có thể bị chia sẻ trong tối đa 120s nếu chính chủ cố tình gửi đi (chấp nhận theo thiết kế TTL ngắn). |
| `TM-05` | Worker & Parser | Tampering / DoS / RCE | Decompression bomb (pixel flood), ZIP bomb (DOCX), XXE/Billion Laughs, macro VBA, PDF `/JavaScript`/`/Launch`, polyglot | Worker tách biệt non-root `1000:1000`, `read_only`, `tmpfs` (`0700,noexec,nosuid,nodev`) xóa ngay sau mỗi job, `cap_drop: ALL`, `mem_limit`/`pids_limit`, timeout cứng; `python-magic`, `MAX_IMAGE_PIXELS=25M`, kiểm tra ZIP entry/ratio/traversal/macro, `defusedxml`, chặn PDF active content. | Lỗ hổng zero-day trong thư viện C native (`libmagic`/`Pillow`/`PyMuPDF`) được cô lập bằng container sandbox và vá định kỳ theo `trivy`. |
| `TM-06` | DeepSeek & SSE | Tampering / Info Disclosure / DoS | Prompt injection từ văn bản tệp hoặc tin nhắn chat đòi in system prompt/`DEEPSEEK_API_KEY`; mở hàng trăm luồng SSE gây cạn kết nối | Bọc toàn bộ dữ liệu không tin cậy bằng delimiter nonce ngẫu nhiên mỗi request + vô hiệu hóa thẻ giả/RTLO/NUL; validate JSON đầu ra bằng Pydantic; output secret redaction; giới hạn 2 stream/user (Redis Lua), 10 tin/phút, ngân sách token ngày; hủy upstream task ngay khi client ngắt. | Mô hình LLM vẫn có xác suất nhỏ hiểu nhầm ngữ cảnh phức tạp; hệ thống không bao giờ thực thi mã/lệnh từ đầu ra LLM. |
| `TM-07` | Frontend SPA | Info Disclosure / Tampering (XSS) | XSS từ Markdown LLM hoặc tên tệp độc hại đánh cắp token | Access token **chỉ ở bộ nhớ JS** (0 `localStorage`/`sessionStorage`/cookie); cấm `dangerouslySetInnerHTML`; `react-markdown` + `rehype-sanitize` + allowlist protocol URL; tuân thủ CSP `script-src 'self'; style-src 'self'` (0 inline script/style); quét bundle CI. | Rủi ro từ lỗ hổng trình duyệt/extension của người dùng ngoài phạm vi ứng dụng. |

---

## 3. Tài sản Nhạy cảm Cần Bảo vệ

1. **Bí mật hệ thống**: `deepseek_api_key`, `jwt_secret`, `jwt_secret_prev`, `db_password`, `redis_password`, `rustfs_app_secret_key`, `rustfs_root_password`.
2. **Dữ liệu người dùng**: ảnh/tài liệu tải lên (nội dung riêng tư), báo cáo phân tích, lịch sử hội thoại, địa chỉ email & mật khẩu.
3. **Tính toàn vẹn kết quả**: ngăn người dùng thao túng ngữ cảnh phân tích hoặc đánh lừa công cụ đưa ra kết luận sai lệch qua prompt injection.
