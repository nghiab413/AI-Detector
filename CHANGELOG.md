# Changelog — AIDetector

Mọi thay đổi đáng chú ý của dự án được ghi nhận tại tệp này theo chuẩn [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) và Conventional Commits.

## [2.0.0] — 2026-12-13

### Added
- **Kiến trúc Backend 4 tầng & 2 Hàng đợi Worker (Phase 1)**: Chuẩn hóa luồng một chiều `routes/ → controllers/ → services/ → repositories/` cưỡng chế bởi `import-linter` và AST contract tests; tách `worker-analysis` (`arq:analysis`) và `worker-default` (`arq:default`); tích hợp Mailpit (dev SMTP).
- **RBAC Policy Engine Deny-by-Default & Đa ngôn ngữ `vi` ↔ `en` (Phase 2 & 2.1)**: Ma trận quyền tập trung (`app/core/policy.py`), route-permission scanner 100%, `ScopedRepository`, khung giao diện Stitch S00 với Tailwind v4 `@theme`, font Inter tự host và hệ thống i18n song ngữ 15 namespaces (1.692 khóa đồng bộ `vi`/`en`).
- **Auth v2 & OAuth 2.0 PKCE (Phase 3 & 4)**: Xác minh email qua Mailpit/SMTP, quên mật khẩu (token ≥ 256-bit, TTL 15 phút, single-use, `202` chống enumeration), hồ sơ cá nhân + avatar strip EXIF WebP, lịch sử đăng nhập `login_events`, đăng nhập Google OIDC (PKCE `S256` + JWKS `RS256` + `nonce`) và Facebook Graph (`appsecret_proof`, cấm auto-link email chưa xác minh).
- **Workspace, Campaign & Calendar (Phase 5 & 6)**: Quản trị đa Workspace, bảo vệ Owner cuối (`409`), mời qua email & mã mời cập nhật nguyên tử `use_count`, quản lý đợt nộp (`start_at ≤ deadline ≤ end_at`, nộp muộn, ngưỡng AI/Similarity), lịch tương tác (Month/Week/Day/Agenda, `If-Match`/ETag optimistic concurrency, `.ics`, múi giờ `Asia/Ho_Chi_Minh`).
- **Documents, Versions, Folders, Tags & 30-day Trash (Phase 7)**: Upload đa tệp, SHA-256 Dedupe (chặn cùng tác giả `409`; cờ ẩn khác tác giả + tách physical S3 object), cây thư mục ≤ 5 cấp chống cycle, nhãn, Thùng rác 30 ngày + cron purge, Copy/Cut/Paste và `HotkeyManager`.
- **Jobs, Realtime SSE & Notifications (Phase 8)**: Hàng đợi tác vụ `jobs`, luồng SSE `/api/v1/events/stream` (Redis Pub/Sub, `Last-Event-ID`, fallback polling, cấm token trên query string), thông báo in-app & email digest.
- **Forensics AI-only v2 & Revision Advisor (Phase 9)**: Gỡ bỏ hoàn toàn trục `manipulation`; cây EXIF/XMP ẩn GPS với author, ELA hỗ trợ ước lượng AI, Re-run (`run_no+1`), so sánh phiên bản v1 vs v2 và **Revision Advisor** có bộ lọc chống mẹo lách detector / humanizer.
- **Hệ thống Đối chiếu Tương đồng / Đạo văn tách biệt (Phase 10)**: Tokenizer Unicode NFC tiếng Việt, 5-word k-shingle + winnowing + `pg_trgm` + exact span alignment (benchmark 1.000 tài liệu < 3s), pHash/dHash ảnh, Reference Library và cross-workspace opt-in 2 chiều che danh tính.
- **Kiểm duyệt, Gắn cờ, Ghi chú & Kháng cáo (Phase 11)**: State machine nộp bài, hàng đợi Review Queue, duyệt/từ chối bắt buộc lý do, ghi chú `internal` vs `author_visible`, quy trình khiếu nại đính kèm tệp nguồn & khóa chung thẩm `is_final`.
- **Chia sẻ bảo mật, Xuất PDF+QR, CSV/XLSX, API Keys & Webhooks (Phase 12)**: Secure Public Link (`/r/{token}`, Argon2id, TTL, atomic `max_views`, `noindex`/`no-store`), PDF ReportLab có QR ký HMAC (`/verify/{code}`), CSV/XLSX chống formula injection + UTF-8 BOM, Personal API Keys (`ak_...`, `scopes ∩ role`), Webhooks chống SSRF (resolve-and-pin IP, chặn private/loopback/metadata/IPv6/redirect, HMAC-SHA256 + retry).
- **Admin Console, Analytics, Audit Log bất biến & Cấu hình động (Phase 13)**: Bảng thống kê theo phạm vi quyền (cache Redis 60s), quản trị người dùng & bảo vệ admin cuối (`409`), trigger PostgreSQL `trg_audit_logs_immutable` chặn `UPDATE`/`DELETE` + hash-chain `prev_hash`/`entry_hash` + redact JSONB, cấu hình `system_settings` có kiểm trần Nginx và invalidation qua Pub/Sub.
- **Hardening, E2E 7 hành trình, Hiệu năng & Phát hành (Phase 14)**: Ma trận pentest v2 & chaos resilience (`test_phase14_security_v2_matrix.py`), cron dọn token hết hạn & webhook deliveries cũ, `make seed-dev` (chỉ chạy `dev`), benchmark similarity 1.000 tài liệu, Playwright E2E 7 hành trình + WCAG 2.1 AA + responsive, `docs/api/openapi.json` và bộ tài liệu phát hành `v2.0.0`.

### Removed
- Loại bỏ hoàn toàn trục phát hiện chỉnh sửa ảnh/tài liệu (`manipulation_probability`, gauge *"% Chỉnh sửa"*, `copy_move`, `double_jpeg`, `noise`, `MetadataEditSignal`, `doc_tracked_changes` vai trò chỉnh sửa).

---

## [1.0.0] — 2026-11-26

### Added
- Phiên bản nền tảng v1: Hạ tầng Docker Compose đa mạng cô lập, Nginx TLS/CSP, Auth JWT/Argon2id/CSRF, RustFS private presigned storage, Worker sandbox xác thực tệp, Pháp y ảnh cục bộ, DeepSeek-Judge + Chatbot SSE, Frontend React 19 + Playwright E2E và kiểm toán bảo mật Phase 11.
