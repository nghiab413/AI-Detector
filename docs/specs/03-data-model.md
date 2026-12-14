# Đặc tả Mô hình Dữ liệu — AIDetector v2 (`docs/specs/03-data-model.md`)

Tài liệu mô tả đầy đủ sơ đồ thực thể (ERD), danh sách bảng, ràng buộc toàn vẹn, chỉ mục và quy tắc bảo mật dữ liệu trên **PostgreSQL 16** (kèm extension `pg_trgm`). Mọi khóa chính dùng `UUID` (`uuid4`); mọi thời gian lưu **UTC** (`TIMESTAMPTZ`).

---

## 1. Sơ đồ Thực thể Quan hệ (ERD tổng thể v2)

```mermaid
erDiagram
    users ||--o{ refresh_tokens : "has"
    users ||--o{ oauth_identities : "links"
    users ||--o{ password_reset_tokens : "requests"
    users ||--o{ email_verification_tokens : "verifies"
    users ||--o{ login_events : "records"
    users ||--o{ workspace_members : "joins"
    users ||--o{ notifications : "receives"
    users ||--o{ api_keys : "owns"

    workspaces ||--o{ workspace_members : "has"
    workspaces ||--o{ workspace_invites : "issues"
    workspaces ||--o{ campaigns : "contains"
    workspaces ||--o{ folders : "organizes"
    workspaces ||--o{ tags : "defines"
    workspaces ||--o{ documents : "owns"
    workspaces ||--o{ reference_documents : "stores"
    workspaces ||--o{ webhooks : "configures"

    campaigns ||--o{ documents : "collects"
    folders ||--o{ folders : "parent_of"
    folders ||--o{ documents : "contains"
    documents ||--o{ document_tags : "tagged"
    tags ||--o{ document_tags : "applied"

    documents ||--o{ document_versions : "versions"
    document_versions ||--o{ analyses : "analyzed_by"
    analyses ||--o{ analysis_signals : "emits"
    analyses ||--o{ revision_suggestions : "advises"
    analyses ||--o{ chat_sessions : "discussed_in"
    chat_sessions ||--o{ chat_messages : "contains"

    document_versions ||--o{ document_fingerprints : "indexed_as"
    document_versions ||--o{ similarity_results : "checked_by"
    similarity_results ||--o{ similarity_matches : "matches"

    documents ||--o{ reviews : "reviewed_by"
    documents ||--o{ review_notes : "annotated_with"
    documents ||--o{ appeals : "appealed_by"
    appeals ||--o{ appeal_attachments : "attaches"

    documents ||--o{ share_links : "shared_via"
    share_links ||--o{ share_link_views : "tracks"
    webhooks ||--o{ webhook_deliveries : "delivers"
    users ||--o{ jobs : "triggers"
    users ||--o{ audit_logs : "acts"
```

---

## 2. Nhóm Xác thực, Hồ sơ & Bảo mật phiên

### `users`
| Cột | Kiểu | Ràng buộc / Ghi chú |
|---|---|---|
| `id` | `UUID` | PK |
| `email` | `VARCHAR(320)` | NOT NULL; unique index trên `LOWER(email)` |
| `password_hash` | `TEXT` | Nullable (khi đăng ký thuần OAuth); Argon2id |
| `full_name` | `VARCHAR(120)` | NOT NULL |
| `avatar_key` | `TEXT` | Nullable; object key trên RustFS (ảnh đã strip EXIF) |
| `timezone` | `VARCHAR(64)` | NOT NULL DEFAULT `'Asia/Ho_Chi_Minh'` |
| `locale` | `VARCHAR(16)` | NOT NULL DEFAULT `'vi'` |
| `system_role` | `VARCHAR(16)` | NOT NULL DEFAULT `'user'` (`'admin' \| 'user'`) |
| `is_active` | `BOOLEAN` | NOT NULL DEFAULT `TRUE` |
| `email_verified_at` | `TIMESTAMPTZ` | Nullable |
| `notification_prefs` | `JSONB` | NOT NULL DEFAULT `'{}'` (bật/tắt email, digest, từng loại sự kiện) |
| `created_at`, `updated_at`, `deleted_at` | `TIMESTAMPTZ` | Soft delete tài khoản & dọn dẹp |

### `refresh_tokens`
Giữ thiết kế v1: `id`, `user_id` (FK), `family_id` (`UUID`), `token_hash` (`CHAR(64)` SHA-256 unique), `replaced_by_id`, `expires_at`, `revoked_at`, `created_at`, `ip_hash`, `user_agent`.

### `oauth_identities` *(v2)*
| Cột | Kiểu | Ghi chú |
|---|---|---|
| `id` | `UUID` | PK |
| `user_id` | `UUID` | FK → `users.id` ON DELETE CASCADE |
| `provider` | `VARCHAR(32)` | `'google' \| 'facebook'` |
| `provider_user_id` | `VARCHAR(255)` | NOT NULL; `UNIQUE (provider, provider_user_id)` |
| `provider_email` | `VARCHAR(320)` | Nullable |
| `email_verified` | `BOOLEAN` | NOT NULL DEFAULT `FALSE` |
| `created_at`, `last_login_at` | `TIMESTAMPTZ` | |

### `password_reset_tokens` & `email_verification_tokens` *(v2)*
Cả hai bảng dùng chung mẫu bảo mật: `id (UUID PK)`, `user_id (FK)`, `token_hash (CHAR(64) UNIQUE — SHA-256 của token ≥ 256-bit)`, `expires_at` (reset: 15 phút; verify: 24 giờ), `used_at (TIMESTAMPTZ NULL)`, `created_at`.

### `login_events` *(v2)*
`id`, `user_id (FK NULL)`, `email_masked`, `event_type` (`password_success`, `password_failed`, `oauth_google`, `oauth_facebook`, `refresh_reuse_detected`, `logout`), `ip_address` (INET hoặc hash/masked), `user_agent`, `created_at`. Index `(user_id, created_at DESC)`.

---

## 3. Nhóm Workspace, Thành viên, Lời mời & Campaign

### `workspaces` *(v2)*
| Cột | Kiểu | Ghi chú |
|---|---|---|
| `id` | `UUID` | PK |
| `name` | `VARCHAR(120)` | NOT NULL |
| `slug` | `VARCHAR(80)` | NOT NULL UNIQUE |
| `description` | `TEXT` | Nullable |
| `allow_cross_workspace_matching` | `BOOLEAN` | NOT NULL DEFAULT `FALSE` (opt-in similarity liên workspace) |
| `default_ai_flag_threshold` | `SMALLINT` | NOT NULL DEFAULT `70` (CHECK `0..100`) |
| `default_similarity_flag_threshold` | `SMALLINT` | NOT NULL DEFAULT `40` (CHECK `0..100`) |
| `retention_days` | `SMALLINT` | NOT NULL DEFAULT `30` |
| `created_by` | `UUID` | FK → `users.id` |
| `created_at`, `updated_at`, `archived_at` | `TIMESTAMPTZ` | |

### `workspace_members` *(v2)*
`id`, `workspace_id (FK)`, `user_id (FK)`, `role` (`'reviewer' | 'author' | 'member' | 'guest'`), `is_owner (BOOLEAN DEFAULT FALSE)` — ràng buộc: `UNIQUE (workspace_id, user_id)` và `CHECK (NOT is_owner OR role = 'reviewer')`.

### `workspace_invites` *(v2)*
`id`, `workspace_id (FK)`, `invite_type` (`'email' | 'code'`), `target_email (NULL)`, `token_or_code_hash (CHAR(64) UNIQUE)`, `role`, `max_uses (INT DEFAULT 1)`, `use_count (INT DEFAULT 0)`, `expires_at`, `revoked_at`, `created_by (FK)`, `created_at`. Ràng buộc `CHECK (use_count <= max_uses)` để đảm bảo atomic increment không vượt giới hạn.

### `campaigns` *(v2)*
| Cột | Kiểu | Ghi chú |
|---|---|---|
| `id` | `UUID` | PK |
| `workspace_id` | `UUID` | FK → `workspaces.id` ON DELETE CASCADE |
| `title` | `VARCHAR(160)` | NOT NULL |
| `description` | `TEXT` | Nullable |
| `status` | `VARCHAR(16)` | `'draft' \| 'open' \| 'closed' \| 'archived'` |
| `start_at` | `TIMESTAMPTZ` | NOT NULL |
| `deadline` | `TIMESTAMPTZ` | NOT NULL |
| `end_at` | `TIMESTAMPTZ` | NOT NULL; `CHECK (start_at <= deadline AND deadline <= end_at)` |
| `allow_late_submission` | `BOOLEAN` | NOT NULL DEFAULT `TRUE` |
| `allowed_mime_types` | `TEXT[]` | NOT NULL (subset của whitelist toàn hệ thống) |
| `max_file_size_mb` | `SMALLINT` | NOT NULL DEFAULT `20` |
| `ai_flag_threshold` | `SMALLINT` | NOT NULL DEFAULT `70` (CHECK `0..100`) |
| `similarity_flag_threshold` | `SMALLINT` | NOT NULL DEFAULT `40` (CHECK `0..100`) |
| `color` | `VARCHAR(16)` | Màu hiển thị Calendar (token tên màu, không CSS tự do) |
| `version` | `INTEGER` | NOT NULL DEFAULT `1` (dùng cho ETag / `If-Match` optimistic concurrency) |
| `created_by`, `created_at`, `updated_at` | | |

---

## 4. Nhóm Documents, Versions, Folders, Tags & Trash

### `folders` *(v2)*
`id`, `workspace_id (FK)`, `parent_id (FK -> folders.id NULL)`, `name (VARCHAR(120))`, `depth (SMALLINT CHECK depth <= 5)`, `created_by`, `created_at`, `updated_at`, `deleted_at`. Partial unique `(workspace_id, COALESCE(parent_id, '0000...'), LOWER(name)) WHERE deleted_at IS NULL`.

### `tags` & `document_tags` *(v2)*
- `tags`: `id`, `workspace_id (FK)`, `name (VARCHAR(48))`, `color (VARCHAR(16))`, `UNIQUE (workspace_id, LOWER(name))`.
- `document_tags`: `document_id (FK)`, `tag_id (FK)`, PK `(document_id, tag_id)`.

### `documents` *(v2 — thay thế/mở rộng `files` v1)*
| Cột | Kiểu | Ghi chú |
|---|---|---|
| `id` | `UUID` | PK |
| `workspace_id` | `UUID` | FK → `workspaces.id` |
| `campaign_id` | `UUID` | FK → `campaigns.id` NULL (cho phép nộp ngoài campaign trong workspace nếu bật) |
| `folder_id` | `UUID` | FK → `folders.id` NULL |
| `owner_id` | `UUID` | FK → `users.id` (Author nộp bài) |
| `title` | `VARCHAR(255)` | Tên hiển thị đã sanitize |
| `current_version_id` | `UUID` | FK → `document_versions.id` NULL |
| `submission_status` | `VARCHAR(24)` | `'submitted' \| 'scanning' \| 'pending_review' \| 'flagged' \| 'approved' \| 'rejected' \| 'appealed'` |
| `is_final` | `BOOLEAN` | NOT NULL DEFAULT `FALSE` (khóa sau kết quả kháng cáo) |
| `is_late` | `BOOLEAN` | NOT NULL DEFAULT `FALSE` |
| `has_cross_author_duplicate` | `BOOLEAN` | NOT NULL DEFAULT `FALSE` (chỉ hiển thị cho Reviewer) |
| `deleted_at` | `TIMESTAMPTZ` | Nullable (Trash mềm 30 ngày) |
| `purge_after` | `TIMESTAMPTZ` | Nullable (`deleted_at + INTERVAL '30 days'`) |
| `created_at`, `updated_at` | `TIMESTAMPTZ` | |

Chỉ mục: GIN `gin_trgm_ops` trên `title`; B-tree trên `(workspace_id, campaign_id, submission_status)`, `(workspace_id, owner_id)`, `(deleted_at, purge_after)`.

### `document_versions` *(v2)*
| Cột | Kiểu | Ghi chú |
|---|---|---|
| `id` | `UUID` | PK |
| `document_id` | `UUID` | FK → `documents.id` ON DELETE CASCADE |
| `version_no` | `INTEGER` | NOT NULL (`1, 2, ...`), `UNIQUE (document_id, version_no)` |
| `object_key` | `TEXT` | NOT NULL UNIQUE (key sinh bởi server trên RustFS, **không bao giờ dùng chung giữa 2 tác giả**) |
| `original_filename` | `VARCHAR(255)` | Tên gốc đã sanitize |
| `mime_type` | `VARCHAR(128)` | MIME thực kiểm chứng từ magic bytes |
| `media_kind` | `VARCHAR(16)` | `'image' \| 'document'` |
| `size_bytes` | `BIGINT` | NOT NULL |
| `sha256` | `CHAR(64)` | NOT NULL; index `(sha256)` phục vụ dedupe |
| `extracted_text_key` | `TEXT` | Object key lưu văn bản trích xuất (trên RustFS hoặc nén) |
| `word_count` | `INTEGER` | Nullable |
| `image_phash` | `CHAR(16)` | Nullable (hex 64-bit pHash cho ảnh) |
| `image_dhash` | `CHAR(16)` | Nullable (hex 64-bit dHash cho ảnh) |
| `upload_status` | `VARCHAR(16)` | `'pending' \| 'uploaded' \| 'validated' \| 'failed'` |
| `created_by` | `UUID` | FK → `users.id` |
| `created_at` | `TIMESTAMPTZ` | |

---

## 5. Nhóm Phân tích AI-only v2 & Chatbot

### `analyses` *(v2 — ĐÃ GỠ `manipulation_probability`)*
| Cột | Kiểu | Ghi chú |
|---|---|---|
| `id` | `UUID` | PK |
| `document_version_id` | `UUID` | FK → `document_versions.id` ON DELETE CASCADE |
| `run_no` | `INTEGER` | NOT NULL DEFAULT `1` (tăng khi Re-run), `UNIQUE (document_version_id, run_no)` |
| `algorithm_version` | `VARCHAR(32)` | NOT NULL DEFAULT `'2.0'` |
| `status` | `VARCHAR(16)` | `'queued' \| 'running' \| 'completed' \| 'failed'` |
| `ai_probability` | `NUMERIC(5,2)` | `0.00..100.00` (Nullable khi chưa xong) |
| `confidence` | `VARCHAR(16)` | `'low' \| 'medium' \| 'high'` |
| `verdict` | `VARCHAR(32)` | `'low_ai_likelihood' \| 'uncertain' \| 'high_ai_likelihood'` |
| `summary` | `TEXT` | Tóm tắt tiếng Việt (không kết luận tuyệt đối) |
| `limitations` | `JSONB` | Danh sách giới hạn đo đạc |
| `exif_tree_json` | `JSONB` | Cây EXIF/XMP có cấu trúc đầy đủ (GPS/serial được lọc theo role ở tầng DTO/service) |
| `ela_artifact_key` | `TEXT` | Object key ảnh ELA trên RustFS (chỉ dùng hỗ trợ bằng chứng AI ảnh) |
| `suspicious_spans_json` | `JSONB` | Danh sách `{start, end, quote, score, reason}` cho văn bản |
| `model_used` | `VARCHAR(64)` | Ví dụ `deepseek-chat` hoặc `fallback-template` |
| `error_code` | `VARCHAR(64)` | Nullable |
| `started_at`, `completed_at`, `created_at` | `TIMESTAMPTZ` | |

> **Cột đã bị loại bỏ trong v2**: `manipulation_probability`, `manipulation_verdict`, `heatmap_key` (kiểu copy-move).

### `analysis_signals`
`id`, `analysis_id (FK)`, `signal_name` (`img_ai_metadata_sig`, `img_c2pa`, `img_frequency_spectrum`, `img_ela`, `doc_metadata_ai`, `doc_structure_ai`, `txt_burstiness`, `txt_lexical_diversity`, `txt_structural_repetition`, `txt_template_markers`, `txt_deepseek_judge`), `target_axis` (**`CHECK (target_axis = 'ai')`**), `status` (`ok | n/a | error`), `score (0..1)`, `weight`, `evidence_json (JSONB)`.

### `revision_suggestions` *(v2)*
`id`, `analysis_id (FK)`, `span_index (INT NULL)`, `span_quote (TEXT NULL)`, `explanation (TEXT)`, `suggestions_json (JSONB — 3..5 gợi ý minh bạch/nguyên bản)`, `self_check_questions_json (JSONB)`, `is_fallback (BOOLEAN)`, `created_at`.

### `chat_sessions` & `chat_messages`
Kế thừa v1, mở rộng liên kết `analysis_id` (và tùy chọn `similarity_result_id`) để chatbot trả lời ngữ cảnh cả AI và Similarity mà không trộn điểm.

---

## 6. Nhóm Kiểm tra Tương đồng / Đạo văn (`similarity`) *(v2)*

### `reference_documents`
`id`, `workspace_id (FK)`, `title`, `source_label`, `object_key`, `sha256`, `media_kind`, `image_phash`, `image_dhash`, `uploaded_by`, `created_at`, `deleted_at`.

### `document_fingerprints`
`id (BIGSERIAL PK)`, `workspace_id (UUID NOT NULL)`, `source_type` (`'submission' | 'reference'`), `source_id (UUID — document_version_id hoặc reference_document_id)`, `document_id (UUID NULL — để loại trừ self-version)`, `hash_value (BIGINT NOT NULL)`, `token_offset (INT NOT NULL)`, `char_start (INT NOT NULL)`, `char_end (INT NOT NULL)`.
Chỉ mục: `INDEX idx_fp_workspace_hash ON document_fingerprints (workspace_id, hash_value)` và `INDEX idx_fp_hash ON document_fingerprints (hash_value)` (phục vụ cross-workspace opt-in).

### `similarity_results`
`id`, `document_version_id (FK)`, `status` (`queued | running | completed | failed`), `similarity_score (NUMERIC(5,2) 0..100)`, `matched_word_count`, `total_word_count`, `cross_workspace_included (BOOLEAN)`, `algorithm_version (VARCHAR(16))`, `completed_at`, `created_at`.

### `similarity_matches`
`id`, `similarity_result_id (FK)`, `matched_source_type` (`'submission' | 'reference' | 'cross_workspace'`), `matched_source_id (UUID NULL khi bị ẩn danh)`, `matched_workspace_id (UUID NULL)`, `is_masked (BOOLEAN DEFAULT FALSE)`, `match_type` (`'text_exact' | 'text_winnowing' | 'image_sha256' | 'image_perceptual'`), `similarity_percent (NUMERIC(5,2))`, `hamming_distance (SMALLINT NULL)`, `matched_spans_json (JSONB — [{source_start, source_end, target_start, target_end, snippet}])`, `metadata_summary_json (JSONB — chỉ tiêu đề/người nộp nếu cùng workspace, hoặc nhãn ẩn danh nếu cross-workspace)`.

---

## 7. Nhóm Jobs, Notifications, Review & Appeal *(v2)*

- **`jobs`**: `id (UUID)`, `queue_name ('analysis' | 'default')`, `job_type`, `workspace_id (NULL)`, `created_by (FK)`, `resource_type`, `resource_id`, `status ('queued' | 'running' | 'completed' | 'failed' | 'cancelled')`, `progress (SMALLINT 0..100)`, `attempts (SMALLINT)`, `error_message (TEXT — đã sanitize)`, `payload_json (JSONB — không chứa bí mật)`, `result_json (JSONB)`, `started_at`, `finished_at`, `created_at`.
- **`notifications`**: `id`, `user_id (FK)`, `workspace_id (NULL)`, `event_type`, `title`, `body`, `link_path`, `metadata_json`, `read_at (NULL)`, `created_at`. Index `(user_id, read_at, created_at DESC)`.
- **`reviews`**: `id`, `document_id (FK)`, `document_version_id (FK)`, `reviewer_id (FK)`, `decision ('approved' | 'rejected' | 'changes_requested')`, `reason (TEXT — bắt buộc khi rejected)`, `ai_score_snapshot`, `similarity_score_snapshot`, `created_at`.
- **`review_notes`**: `id`, `document_id (FK)`, `document_version_id (FK)`, `author_id (FK)`, `visibility ('internal' | 'author_visible')`, `anchor_type ('text_offset' | 'image_bbox' | 'general')`, `anchor_json (JSONB — {start, end} hoặc {x, y, w, h} chuẩn hóa 0..1)`, `content (TEXT)`, `resolved_at (NULL)`, `created_at`, `updated_at`.
- **`appeals`**: `id`, `document_id (FK)`, `review_id (FK)`, `submitted_by (FK)`, `reason (TEXT)`, `status ('open' | 'approved' | 'rejected')`, `resolved_by (FK NULL)`, `resolution_note (TEXT NULL)`, `resolved_at (NULL)`, `created_at`. Ràng buộc: tối đa 1 kháng cáo đang mở / cuối cùng cho mỗi chu kỳ từ chối (`UNIQUE (review_id)`).
- **`appeal_attachments`**: `id`, `appeal_id (FK)`, `object_key (UNIQUE)`, `original_filename`, `mime_type`, `size_bytes`, `sha256`, `created_at`.

---

## 8. Nhóm Chia sẻ, Xuất báo cáo, API Keys, Webhooks & Quản trị *(v2)*

- **`share_links`**: `id`, `document_id (FK)`, `document_version_id (FK)`, `created_by (FK)`, `token_hash (CHAR(64) UNIQUE)`, `password_hash (TEXT NULL — Argon2id)`, `anonymize_author (BOOLEAN DEFAULT TRUE)`, `include_similarity (BOOLEAN DEFAULT TRUE)`, `max_views (INT NULL)`, `view_count (INT DEFAULT 0 CHECK (max_views IS NULL OR view_count <= max_views))`, `expires_at (TIMESTAMPTZ NOT NULL)`, `revoked_at (NULL)`, `created_at`.
- **`share_link_views`**: `id`, `share_link_id (FK)`, `viewer_ip_hash`, `user_agent`, `viewed_at`.
- **`export_artifacts`**: `id`, `workspace_id (FK)`, `created_by (FK)`, `export_type ('pdf_report' | 'csv_summary' | 'xlsx_summary')`, `resource_id (UUID)`, `object_key`, `sha256 (CHAR(64))`, `verify_code (VARCHAR(64) UNIQUE NULL — dùng cho /verify/{code})`, `hmac_signature (CHAR(64) NULL)`, `expires_at`, `created_at`.
- **`api_keys`**: `id`, `user_id (FK)`, `name`, `key_prefix (VARCHAR(16))`, `key_hash (CHAR(64) UNIQUE)`, `scopes (TEXT[])`, `expires_at (TIMESTAMPTZ NOT NULL)`, `last_used_at (NULL)`, `revoked_at (NULL)`, `created_at`.
- **`webhooks`**: `id`, `workspace_id (FK)`, `created_by (FK)`, `url (TEXT — chỉ HTTPS)`, `events (TEXT[])`, `signing_secret_encrypted (TEXT)`, `is_active (BOOLEAN DEFAULT TRUE)`, `created_at`, `updated_at`.
- **`webhook_deliveries`**: `id`, `webhook_id (FK)`, `event_type`, `event_id (UUID)`, `payload_json (JSONB)`, `attempt_no`, `http_status (INT NULL)`, `response_snippet (VARCHAR(512) NULL)`, `error_reason (VARCHAR(128) NULL)`, `next_retry_at (NULL)`, `delivered_at (NULL)`, `created_at`.
- **`audit_logs` (BẤT BIẾN)**: `id (BIGSERIAL PK)`, `actor_id (UUID NULL)`, `actor_role (VARCHAR(32))`, `workspace_id (UUID NULL)`, `action (VARCHAR(64) NOT NULL)`, `resource_type (VARCHAR(64))`, `resource_id (UUID NULL)`, `before_json (JSONB NULL — đã redact)`, `after_json (JSONB NULL — đã redact)`, `ip_address`, `user_agent`, `request_id`, `prev_hash (CHAR(64) NULL)`, `entry_hash (CHAR(64) NULL)`, `created_at (TIMESTAMPTZ DEFAULT NOW())`. **Ràng buộc bất biến**: DB trigger `BEFORE UPDATE OR DELETE ON audit_logs` ném lỗi `insufficient_privilege` (và thu hồi quyền `UPDATE`/`DELETE` của app DB role trên bảng này).
- **`system_settings`**: `key (VARCHAR(64) PK)`, `value_json (JSONB NOT NULL)`, `description`, `updated_by (FK NULL)`, `updated_at`.
