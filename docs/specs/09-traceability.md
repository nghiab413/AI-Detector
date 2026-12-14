# Ma trận Truy vết Yêu cầu — AIDetector v2 (`docs/specs/09-traceability.md`)

Tài liệu ánh xạ đầy đủ mọi yêu cầu chức năng (**FR-01..FR-15**) và phi chức năng (**NFR-01..NFR-06**) của **AIDetector v2.0.0** tới đặc tả (`docs/specs/01..17.md`), Phase triển khai (`Phase 0..14`), và bộ kiểm thử tự động đã vượt qua.

---

## 1. Ma trận Truy vết Chức năng (FR → Spec → Phase v2 → Kiểm thử Xanh)

| Mã FR | Tóm tắt yêu cầu | Spec | Phase | Bộ kiểm thử xác minh (Xanh) |
|---|---|---|---|---|
| **FR-01** | Auth v2: xác minh email (Mailpit), quên mật khẩu (15m single-use, `202`), OAuth Google/Facebook (PKCE + `state`/`nonce`, cấm auto-link chưa verify), hồ sơ, avatar strip EXIF, `login_events` | `03`, `04`, `06` | Phase 3, 4 | `tests/integration/test_phase03_auth_v2_profile.py`, `tests/integration/test_phase04_oauth.py`, `frontend/e2e/v2-journeys.spec.ts` |
| **FR-02** | RBAC Policy Engine (`app/core/policy.py`, deny-by-default), `system_role × workspace_role`, route-permission scanner, IDOR `404` vs `403`, Admin đọc bài nộp ghi `audit_logs` | `02`, `06`, `10` | Phase 2, 13 | `tests/architecture/test_route_permissions.py`, `tests/unit/test_policy.py`, `tests/security/test_phase14_security_v2_matrix.py` |
| **FR-03** | Workspace CRUD, quản trị thành viên, bảo vệ Owner cuối (`409`), chuyển quyền Owner, mời qua email & mã mời atomic `use_count` | `03`, `04`, `11` | Phase 5 | `tests/integration/test_phase05_workspaces.py`, `frontend/src/__tests__/phase05-workspaces.test.tsx` |
| **FR-04** | Campaign CRUD (`draft/open/closed/archived`), bất biến `start_at ≤ deadline ≤ end_at`, nộp muộn (`is_late`), MIME whitelist, ngưỡng cờ AI & Similarity | `03`, `04`, `11` | Phase 6 | `tests/integration/test_phase06_campaigns_calendar.py`, `frontend/src/__tests__/phase06-campaigns-calendar.test.tsx` |
| **FR-05** | Calendar quản lý đợt nộp (Month/Week/Day/Agenda), `PATCH /campaigns/{id}/schedule` với `If-Match`/ETag (`409`), múi giờ `Asia/Ho_Chi_Minh`, `.ics`, phân quyền kéo thả | `04`, `17` | Phase 6 | `tests/integration/test_phase06_campaigns_calendar.py`, `frontend/e2e/v2-journeys.spec.ts` |
| **FR-06** | Documents & Versions, upload đa tệp, SHA-256 Dedupe (chặn cùng author `409`; cờ ẩn khác author + tách physical S3 object), Folders (≤5 cấp, chống cycle), Tags, Trash 30 ngày + cron purge, `HotkeyManager` | `03`, `04`, `12` | Phase 7 | `tests/integration/test_phase07_documents_versions_trash.py`, `frontend/src/__tests__/phase07-documents-trash.test.tsx` |
| **FR-07** | Hàng đợi 2 queue (`analysis`, `default`), `jobs`, Redis Pub/Sub → SSE `/api/v1/events/stream` (`Last-Event-ID`, cấm query token), Notifications in-app + email/digest | `02`, `04`, `16` | Phase 1, 8 | `tests/integration/test_phase08_jobs_realtime_notifications.py`, `tests/security/test_phase14_security_v2_matrix.py`, `scripts/load-smoke.py` |
| **FR-08** | Phân tích AI-only v2 (`algorithm_version="2.0"`): gỡ hoàn toàn `manipulation`, cây EXIF/XMP ẩn GPS với author, ELA hỗ trợ AI, Re-run (`run_no+1`), Compare v1 vs v2 | `03`, `04`, `05` | Phase 9 | `tests/integration/test_phase09_ai_core_v2.py`, `tests/architecture/test_four_layer_architecture.py` |
| **FR-09** | Revision Advisor (giải thích đoạn nghi vấn, 3–5 gợi ý nguyên bản/minh bạch, câu hỏi tự kiểm, cấm mẹo lách/humanizer, fallback) & Chatbot SSE | `04`, `05` | Phase 9 | `tests/integration/test_phase09_ai_core_v2.py`, `tests/security/test_phase14_security_v2_matrix.py`, `tests/integration/test_chat_sse.py` |
| **FR-10** | Hệ thống Tương đồng / Đạo văn tách biệt trục AI: Unicode NFC tiếng Việt, 5-word k-shingle + winnowing + `pg_trgm` + span alignment, loại self-version, pHash/dHash, Reference Library, cross-workspace opt-in che danh tính | `03`, `04`, `05`, `13` | Phase 10 | `tests/integration/test_phase10_similarity.py`, `scripts/load-smoke.py` (1.000 tài liệu < 3s) |
| **FR-11** | Quy trình Kiểm duyệt & Kháng cáo: state machine nộp bài, Review Queue, Duyệt/Từ chối bắt buộc lý do, ghi chú `internal` vs `author_visible`, Appeal & khóa chung thẩm `is_final` | `03`, `04`, `14` | Phase 11 | `tests/integration/test_phase11_review_appeal.py`, `frontend/src/__tests__/phase11-review-appeal.test.tsx` |
| **FR-12** | Secure Public Link (`/r/{token}`: Argon2id, TTL, atomic `max_views`, ẩn danh, `noindex`/`no-store`), Xuất PDF+QR HMAC (`/verify/{code}`) + SHA-256, CSV/XLSX chống formula injection | `04`, `06`, `15` | Phase 12 | `tests/integration/test_phase12_sharing_export_api.py`, `tests/security/test_phase14_security_v2_matrix.py`, `frontend/e2e/v2-journeys.spec.ts` |
| **FR-13** | Personal API Keys (`Bearer ak_...`, `scopes ∩ quyền chủ key`, TTL, rate limit) & Webhooks (chống SSRF resolve-and-pin, cấm redirect, HMAC-SHA256 + retry) | `04`, `06`, `15` | Phase 12 | `tests/unit/test_ssrf.py`, `tests/integration/test_phase12_sharing_export_api.py`, `tests/security/test_phase14_security_v2_matrix.py` |
| **FR-14** | Admin Console, Analytics Dashboard theo phạm vi quyền, `audit_logs` bất biến (trigger `trg_audit_logs_immutable` + hash-chain + redaction), `system_settings` động (Pydantic + Redis Pub/Sub + trần Nginx) | `03`, `04`, `06`, `16` | Phase 13 | `tests/integration/test_phase13_admin_analytics_audit.py`, `frontend/src/__tests__/phase13-admin-analytics.test.tsx`, `frontend/e2e/v2-journeys.spec.ts` |
| **FR-15** | Tích hợp giao diện Stitch (`S00..S14`) sang React sạch, Tailwind v4 `@theme`, font Inter tự host, không CDN/inline script, song ngữ `vi`/`en`, dark/light, WCAG 2.1 AA | `01`, `02`, `06`, `docs/i18n.md` | Phase 2.1–14 | `npm run i18n:check`, `npm run check:bundle`, `frontend/src/__tests__/*`, `frontend/e2e/v2-journeys.spec.ts` (`@axe-core/playwright`) |

---

## 2. Ma trận Truy vết Phi chức năng (NFR → Kiểm chứng)

| Mã NFR | Yêu cầu | Kiểm chứng thực tế (v2.0.0) |
|---|---|---|
| **NFR-01** | Kiến trúc 4 tầng (`routes → controllers → services → repositories`) | `lint-imports` (4/4 contracts kept) + `tests/architecture/` trong `make lint` & `make test`. |
| **NFR-02** | Bảo mật (RBAC, OAuth PKCE, SSRF, CSV injection, immutable audit, strict CSP, 0 secrets) | `tests/security/`, `scripts/security-audit.ps1`, `bandit`, `npm audit`, `check:bundle`, `gitleaks` (0 leaks), `docs/security-review.md` (0 High/Critical). |
| **NFR-03** | Hiệu năng & Tải (2 queue tách biệt, Similarity < 3s trên 1.000 tài liệu) | `scripts/load-smoke.py` (concurrent auth + multi-file presign + SSE + benchmark 1.000 tài liệu < 3s). |
| **NFR-04** | Khả dụng & Phục hồi (SSE fallback, DeepSeek fallback, stale job recovery, backup/restore) | `tests/security/test_phase14_security_v2_matrix.py`, `scripts/backup-restore.ps1`/`.sh` (PostgreSQL + RustFS). |
| **NFR-05** | Đa ngôn ngữ `vi`/`en` & Accessibility WCAG 2.1 AA + Responsive | `npm run i18n:check` (15 namespaces, 1.692 khóa), `@axe-core/playwright` (0 Serious/Critical), Desktop/Tablet/Mobile overflow check. |
| **NFR-06** | Coverage & Release Gate (`make release-check`) | Backend coverage ≥ 85% tổng (≥ 95% `auth`, `policy`, `ssrf`, `storage`), Frontend 100% pass, Playwright E2E xanh. |

---

## 3. Quyết định Kiến trúc v2 Đã Chốt

1. **Thư mục Prompt v2**: Giữ nguyên tại `Prompts/` ở thư mục gốc repo.
2. **Thư viện OAuth**: `httpx` + `PyJWT[crypto]` + `cryptography` (nhẹ, kiểm soát toàn phần PKCE/JWKS/`appsecret_proof`).
3. **Thư viện xuất PDF**: `reportlab` + `qrcode` (0 rủi ro SSRF HTML-to-PDF).
4. **Thuật toán Similarity**: Tự cài 5-word k-shingle + winnowing + PostgreSQL `pg_trgm` (tất định 100%, giữ chính xác char offset tiếng Việt).
5. **Calendar FE**: Tự dựng khớp 100% design token Stitch và strict CSP (0 inline style).
6. **Worker 2 hàng đợi**: 2 container độc lập `worker-analysis` (`arq:analysis`) và `worker-default` (`arq:default`).
7. **Tính bất biến `audit_logs`**: Trigger PostgreSQL `trg_audit_logs_immutable` + hash-chain `prev_hash`/`entry_hash` + khuyến nghị DB role `SELECT, INSERT` ở `prod`.
