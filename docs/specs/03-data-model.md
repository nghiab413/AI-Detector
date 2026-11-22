# 03 — Đặc tả Mô hình Dữ liệu (`docs/specs/03-data-model.md`)

Tài liệu này định nghĩa lược đồ cơ sở dữ liệu **PostgreSQL 16** (cột, kiểu, ràng buộc, chỉ mục, khóa ngoại, chính sách xóa/TTL) và các **Pydantic v2 schema** tương ứng. Mọi bảng chứa dữ liệu người dùng bắt buộc có cột `owner_id` để đảm bảo cô lập truy vấn (`NFR-SEC-03`).

---

## 1. Quy ước chung
- **Khóa chính**: `UUID` (`UUIDv4` sinh bởi ứng dụng hoặc `gen_random_uuid()`), tránh lộ số thứ tự tuần tự (chống enumeration).
- **Thời gian**: Mọi cột thời gian dùng `TIMESTAMPTZ` lưu theo UTC (`NOW()`).
- **Cô lập sở hữu**: Các bảng `files`, `analyses`, `analysis_signals`, `chat_sessions`, `chat_messages` đều có `owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` và chỉ mục bắt đầu bằng `owner_id` (hoặc `(owner_id, id)`).
- **Không lưu bí mật dạng thô**: Mật khẩu chỉ lưu Argon2id hash (`password_hash`); refresh token chỉ lưu SHA-256 hex (`token_hash`).

---

## 2. Sơ đồ quan hệ thực thể (ER Diagram)

```mermaid
erDiagram
    users ||--o{ refresh_tokens : "owns"
    users ||--o{ files : "owns"
    users ||--o{ analyses : "owns"
    users ||--o{ chat_sessions : "owns"
    users ||--o{ audit_logs : "actor (nullable)"
    files ||--o{ analyses : "analyzed_by"
    analyses ||--o{ analysis_signals : "has_signals"
    analyses ||--o{ chat_sessions : "discussed_in"
    chat_sessions ||--o{ chat_messages : "contains"
```

---

## 3. Chi tiết các bảng PostgreSQL

### 3.1 `users`
| Cột | Kiểu dữ liệu | Ràng buộc | Ghi chú |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` | Định danh người dùng |
| `email` | `VARCHAR(320)` | `NOT NULL` | Lưu dạng đã chuẩn hóa lowercase + trim |
| `password_hash` | `TEXT` | `NOT NULL` | Chuỗi băm Argon2id đầy đủ tham số |
| `role` | `VARCHAR(16)` | `NOT NULL DEFAULT 'user'`, `CHECK (role IN ('user', 'admin'))` | Mặc định `user` |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | Cho phép vô hiệu hóa tài khoản |
| `daily_token_used` | `INTEGER` | `NOT NULL DEFAULT 0`, `CHECK (daily_token_used >= 0)` | Bộ đếm dự phòng ngân sách token DeepSeek |
| `daily_token_reset_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | Mốc reset hạn mức ngày |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |

- **Indexes**: `UNIQUE INDEX uq_users_email_lower ON users (LOWER(email))`.
- **Chính sách xóa**: Xóa user (`DELETE /account`) sẽ `ON DELETE CASCADE` toàn bộ bảng liên quan; service trước khi commit hoặc qua outbox/job bắt buộc xóa toàn bộ object dưới prefix `users/{user_id}/` trên RustFS.

---

### 3.2 `refresh_tokens`
| Cột | Kiểu dữ liệu | Ràng buộc | Ghi chú |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` | Định danh bản ghi token |
| `user_id` | `UUID` | `NOT NULL REFERENCES users(id) ON DELETE CASCADE` | Chủ sở hữu phiên |
| `token_hash` | `CHAR(64)` | `NOT NULL UNIQUE` | SHA-256 hex của refresh token gốc |
| `family_id` | `UUID` | `NOT NULL` | Gom nhóm chuỗi xoay vòng để thu hồi khi phát hiện reuse |
| `replaced_by` | `UUID` | `NULL REFERENCES refresh_tokens(id) ON DELETE SET NULL` | Trỏ tới token kế nhiệm sau khi xoay vòng |
| `revoked_at` | `TIMESTAMPTZ` | `NULL` | Khác NULL khi đã bị thu hồi / đã xoay vòng |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Mặc định 14 ngày (cấu hình 7–30 ngày) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |
| `ip_hash` | `CHAR(64)` | `NULL` | Băm IP (kèm salt ứng dụng) phục vụ audit mà giảm lưu PII trực tiếp |
| `user_agent_short` | `VARCHAR(160)` | `NULL` | Rút gọn an toàn, làm sạch ký tự điều khiển |

- **Indexes**: `idx_refresh_tokens_user_id (user_id)`, `idx_refresh_tokens_family_id (family_id)`, `idx_refresh_tokens_expires_at (expires_at)`.
- **TTL dọn rác**: Job định kỳ xóa bản ghi có `expires_at < NOW() - INTERVAL '7 days'` hoặc `revoked_at < NOW() - INTERVAL '7 days'`.

---

### 3.3 `files`
| Cột | Kiểu dữ liệu | Ràng buộc | Ghi chú |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` | |
| `owner_id` | `UUID` | `NOT NULL REFERENCES users(id) ON DELETE CASCADE` | Bắt buộc lọc theo chủ sở hữu |
| `object_key` | `VARCHAR(255)` | `NOT NULL UNIQUE` | Server sinh: `users/{owner_id}/{uuid4}` |
| `original_filename` | `VARCHAR(255)` | `NOT NULL` | Đã sanitize (bỏ path, null byte, RTLO, ký tự điều khiển) |
| `declared_mime` | `VARCHAR(128)` | `NOT NULL` | MIME client khai báo lúc presign |
| `detected_mime` | `VARCHAR(128)` | `NULL` | MIME thực tế từ magic bytes do worker xác nhận |
| `file_category` | `VARCHAR(16)` | `NOT NULL`, `CHECK (file_category IN ('image', 'pdf', 'docx'))` | Nhóm tệp |
| `declared_size` | `BIGINT` | `NOT NULL`, `CHECK (declared_size > 0)` | Kích thước khai báo (byte) |
| `actual_size` | `BIGINT` | `NULL`, `CHECK (actual_size IS NULL OR actual_size > 0)` | Kích thước xác thực qua HEAD RustFS |
| `etag` | `VARCHAR(128)` | `NULL` | ETag từ RustFS |
| `sha256` | `CHAR(64)` | `NULL` | Băm nội dung do worker tính khi trích xuất |
| `status` | `VARCHAR(16)` | `NOT NULL DEFAULT 'pending'`, `CHECK (status IN ('pending', 'uploaded', 'validating', 'ready', 'rejected'))` | Vòng đời tệp |
| `reject_reason` | `VARCHAR(255)` | `NULL` | Thông điệp an toàn cho người dùng khi bị từ chối |
| `extracted_meta` | `JSONB` | `NULL` | Metadata đã lọc sạch (kích thước ảnh, số trang, ngôn ngữ, cảnh báo sơ bộ — không lưu nội dung thô lớn nếu không cần) |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Mặc định `created_at + 30 days` (TTL tự xóa) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |

- **Indexes**: `idx_files_owner_created (owner_id, created_at DESC)`, `idx_files_owner_status (owner_id, status)`, `idx_files_owner_sha256 (owner_id, sha256)`, `idx_files_expires_at (expires_at)`.
- **Chính sách xóa & TTL**:
  - Xóa `files` → `ON DELETE CASCADE` sang `analyses`, `analysis_signals`, `chat_sessions`, `chat_messages`; service đồng thời xóa `object_key` và toàn bộ `users/{owner_id}/derived/...` liên quan trên RustFS.
  - Job dọn rác định kỳ: xóa bản ghi `pending` quá 1 giờ chưa `complete`; xóa tệp quá `expires_at` (cả DB và RustFS).

---

### 3.4 `analyses`
| Cột | Kiểu dữ liệu | Ràng buộc | Ghi chú |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` | |
| `owner_id` | `UUID` | `NOT NULL REFERENCES users(id) ON DELETE CASCADE` | Khớp `files.owner_id` |
| `file_id` | `UUID` | `NOT NULL REFERENCES files(id) ON DELETE CASCADE` | Tệp được phân tích |
| `algorithm_version` | `VARCHAR(32)` | `NOT NULL` | Ví dụ `v1.0.0` — phục vụ idempotency & cache |
| `content_sha256` | `CHAR(64)` | `NULL` | Sao chép từ `files.sha256` để tra cứu cache nhanh |
| `status` | `VARCHAR(16)` | `NOT NULL DEFAULT 'queued'`, `CHECK (status IN ('queued', 'running', 'done', 'failed'))` | Trạng thái xử lý |
| `progress` | `SMALLINT` | `NOT NULL DEFAULT 0`, `CHECK (progress BETWEEN 0 AND 100)` | Tiến trình % |
| `ai_probability` | `NUMERIC(5,2)` | `NULL`, `CHECK (ai_probability IS NULL OR (ai_probability >= 0 AND ai_probability <= 100))` | % khả năng do AI tạo |
| `manipulation_probability` | `NUMERIC(5,2)` | `NULL`, `CHECK (manipulation_probability IS NULL OR (manipulation_probability >= 0 AND manipulation_probability <= 100))` | % khả năng bị chỉnh sửa |
| `confidence` | `NUMERIC(5,2)` | `NULL`, `CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 100))` | Độ tin cậy tổng hợp |
| `verdict_level` | `VARCHAR(16)` | `NULL`, `CHECK (verdict_level IS NULL OR verdict_level IN ('low', 'medium', 'high'))` | Mức rủi ro tổng quát |
| `explanation` | `TEXT` | `NULL` | Giải thích tổng hợp bằng tiếng Việt dễ hiểu |
| `remediation` | `JSONB` | `NOT NULL DEFAULT '[]'::jsonb` | Danh sách bước kiểm chứng/khắc phục có cấu trúc |
| `limitations` | `JSONB` | `NOT NULL DEFAULT '[]'::jsonb` | Danh sách giới hạn cụ thể của phiên phân tích |
| `suspicious_spans` | `JSONB` | `NOT NULL DEFAULT '[]'::jsonb` | Danh sách `{start, end, reason, severity}` cho tài liệu |
| `derived_artifacts` | `JSONB` | `NOT NULL DEFAULT '[]'::jsonb` | Danh sách `{kind, object_key, label}` (chỉ lưu nội bộ, API chuyển thành presigned GET) |
| `error_code` | `VARCHAR(64)` | `NULL` | Mã lỗi an toàn khi `status='failed'` |
| `started_at` | `TIMESTAMPTZ` | `NULL` | |
| `completed_at` | `TIMESTAMPTZ` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |

- **Constraints & Indexes**:
  - `UNIQUE INDEX uq_analyses_file_algo ON analyses (file_id, algorithm_version) WHERE status IN ('queued', 'running', 'done')` (đảm bảo idempotent và chống race tạo trùng).
  - `idx_analyses_owner_created (owner_id, created_at DESC)`, `idx_analyses_owner_status (owner_id, status)`, `idx_analyses_cache_lookup (owner_id, content_sha256, algorithm_version) WHERE status = 'done'`.

---

### 3.5 `analysis_signals`
| Cột | Kiểu dữ liệu | Ràng buộc | Ghi chú |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` | |
| `owner_id` | `UUID` | `NOT NULL REFERENCES users(id) ON DELETE CASCADE` | Cô lập truy vấn |
| `analysis_id` | `UUID` | `NOT NULL REFERENCES analyses(id) ON DELETE CASCADE` | Phiên phân tích cha |
| `signal_name` | `VARCHAR(64)` | `NOT NULL` | Mã tín hiệu chuẩn (vd `img_ela`, `txt_burstiness`, `llm_judge`) |
| `target_axis` | `VARCHAR(16)` | `NOT NULL`, `CHECK (target_axis IN ('ai', 'manipulation', 'both'))` | Tín hiệu đóng góp cho trục điểm nào |
| `value` | `NUMERIC(5,4)` | `NULL`, `CHECK (value IS NULL OR (value >= 0 AND value <= 1))` | Điểm chuẩn hóa `[0, 1]`, NULL khi `n/a` hoặc `error` |
| `weight` | `NUMERIC(5,4)` | `NOT NULL`, `CHECK (weight >= 0 AND weight <= 1)` | Trọng số mặc định |
| `effective_weight` | `NUMERIC(5,4)` | `NOT NULL DEFAULT 0`, `CHECK (effective_weight >= 0 AND effective_weight <= 1)` | Trọng số sau chuẩn hóa lại khi có tín hiệu thiếu |
| `status` | `VARCHAR(16)` | `NOT NULL`, `CHECK (status IN ('ok', 'n/a', 'error'))` | Trạng thái chạy tín hiệu |
| `evidence` | `TEXT` | `NOT NULL` | Giải thích bằng ngôn ngữ dễ hiểu |
| `details` | `JSONB` | `NOT NULL DEFAULT '{}'::jsonb` | Thông số kỹ thuật đã làm sạch (không chứa dữ liệu nhạy cảm/quá dài) |
| `duration_ms` | `INTEGER` | `NULL`, `CHECK (duration_ms IS NULL OR duration_ms >= 0)` | Thời gian thực thi |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |

- **Constraints & Indexes**: `UNIQUE (analysis_id, signal_name)`, `idx_analysis_signals_owner_analysis (owner_id, analysis_id)`.

---

### 3.6 `chat_sessions`
| Cột | Kiểu dữ liệu | Ràng buộc | Ghi chú |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` | |
| `owner_id` | `UUID` | `NOT NULL REFERENCES users(id) ON DELETE CASCADE` | |
| `analysis_id` | `UUID` | `NOT NULL REFERENCES analyses(id) ON DELETE CASCADE` | Chỉ cho phép gắn với analysis thuộc cùng `owner_id` |
| `title` | `VARCHAR(120)` | `NOT NULL DEFAULT 'Hỏi đáp kết quả'` | Tiêu đề ngắn |
| `message_count` | `INTEGER` | `NOT NULL DEFAULT 0`, `CHECK (message_count >= 0)` | Hỗ trợ giới hạn lịch sử |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |

- **Indexes**: `idx_chat_sessions_owner_analysis (owner_id, analysis_id)`, `idx_chat_sessions_owner_updated (owner_id, updated_at DESC)`.

---

### 3.7 `chat_messages`
| Cột | Kiểu dữ liệu | Ràng buộc | Ghi chú |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` | |
| `owner_id` | `UUID` | `NOT NULL REFERENCES users(id) ON DELETE CASCADE` | |
| `session_id` | `UUID` | `NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE` | |
| `role` | `VARCHAR(16)` | `NOT NULL`, `CHECK (role IN ('user', 'assistant'))` | Không lưu `system` vào bảng tin nhắn hiển thị |
| `content` | `TEXT` | `NOT NULL` | Nội dung tin nhắn (giới hạn độ dài ở Pydantic/service) |
| `truncated` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | `TRUE` nếu stream bị ngắt giữa chừng |
| `token_count` | `INTEGER` | `NULL`, `CHECK (token_count IS NULL OR token_count >= 0)` | Ước lượng/thực tế token phục vụ ngân sách |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |

- **Indexes**: `idx_chat_messages_owner_session_created (owner_id, session_id, created_at ASC)`.

---

### 3.8 `audit_logs`
| Cột | Kiểu dữ liệu | Ràng buộc | Ghi chú |
|---|---|---|---|
| `id` | `UUID` | `PRIMARY KEY` | |
| `actor_user_id` | `UUID` | `NULL REFERENCES users(id) ON DELETE SET NULL` | Giữ dấu vết ẩn danh khi user xóa tài khoản (không lưu email/PII) |
| `event_type` | `VARCHAR(64)` | `NOT NULL` | Ví dụ: `auth.register`, `auth.login.failed`, `auth.token.reuse`, `account.deleted`, `file.rejected` |
| `resource_type` | `VARCHAR(32)` | `NULL` | `user`, `file`, `analysis`, `chat_session` |
| `resource_id` | `UUID` | `NULL` | ID tài nguyên liên quan |
| `outcome` | `VARCHAR(16)` | `NOT NULL`, `CHECK (outcome IN ('success', 'failure', 'blocked'))` | Kết quả sự kiện |
| `request_id` | `VARCHAR(64)` | `NULL` | Tương quan với log ứng dụng |
| `ip_hash` | `CHAR(64)` | `NULL` | Băm IP, không lưu IP thô |
| `metadata` | `JSONB` | `NOT NULL DEFAULT '{}'::jsonb` | Thông tin bổ sung phi-PII (không mật khẩu, không token, không nội dung tệp) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT NOW()` | |

- **Indexes**: `idx_audit_logs_actor_created (actor_user_id, created_at DESC)`, `idx_audit_logs_event_created (event_type, created_at DESC)`.
- **TTL**: Lưu tối đa 90–180 ngày theo cấu hình để cân bằng điều tra sự cố và giảm thiểu dữ liệu.

---

## 4. Ánh xạ Pydantic v2 Schemas (Tách biệt khỏi ORM)

Mọi input schema cấu hình `extra="forbid"`, `str_strip_whitespace=True` (trừ trường mật khẩu không strip khoảng trắng). Mọi output schema **không bao giờ** chứa `password_hash`, `token_hash`, `object_key` nội bộ đầy đủ của người khác, hay stacktrace.

| Nhóm | Schema Request (Input) | Schema Response (Output) |
|---|---|---|
| **Auth** | `RegisterRequest(email, password)`, `LoginRequest(email, password)`, `DeleteAccountRequest(password)` | `UserPublic(id, email, role, created_at)`, `AuthTokenResponse(access_token, token_type, expires_in, user, csrf_token)` |
| **Files** | `PresignUploadRequest(filename, content_type, size_bytes)` | `PresignUploadResponse(file_id, upload_url, method, headers, fields, expires_at)`, `FileOut(id, original_filename, file_category, detected_mime, actual_size, status, reject_reason, expires_at, created_at)`, `FileDownloadUrlResponse(download_url, expires_at)`, `PaginatedFiles(items, total, limit, offset)` |
| **Analyses** | `CreateAnalysisRequest(file_id)`, `AnalysisListQuery(status, file_category, sort_by, sort_order, limit, offset)` | `SignalOut(signal_name, display_name, target_axis, value, weight, effective_weight, status, evidence, details)`, `RemediationStepOut(title, description, priority)`, `SuspiciousSpanOut(start, end, reason, severity)`, `DerivedArtifactOut(kind, label, url, expires_at)`, `AnalysisResult(id, file_id, status, progress, algorithm_version, ai_probability, manipulation_probability, confidence, verdict_level, disclaimer, signals, explanation, remediation, limitations, suspicious_spans, artifacts, error_code, created_at, completed_at)`, `PaginatedAnalyses(items, total, limit, offset)` |
| **Chat** | `CreateChatSessionRequest(analysis_id, title?)`, `SendChatMessageRequest(content)` | `ChatSessionOut(id, analysis_id, title, message_count, created_at, updated_at)`, `ChatMessageOut(id, role, content, truncated, created_at)`, `ChatSessionDetail(session, messages)` |
| **Common / Error** | — | `HealthResponse(status, version)`, `ErrorDetail(field?, message)`, `ErrorResponse(error: {code, message, request_id, details?})` |
