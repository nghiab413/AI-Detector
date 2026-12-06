# Ma trận Truy vết Yêu cầu — AIDetector v2 (`docs/specs/09-traceability.md`)

Tài liệu ánh xạ đầy đủ mọi yêu cầu chức năng (**FR-01..FR-15**) và phi chức năng (**NFR-01..NFR-06**) của v2 tới tài liệu đặc tả (`docs/specs/01..17.md`), Phase triển khai (`Phase 0..14`), và bộ kiểm thử xác minh (`07-test-plan.md`).

---

## 1. Ma trận Truy vết Chức năng (FR → Spec → Phase v2 → Kiểm thử)

| Mã FR | Tóm tắt yêu cầu | Tài liệu Spec | Phase v2 | Bộ kiểm thử xác minh |
|---|---|---|---|---|
| **FR-01** | Auth v2: xác minh email (Mailpit), quên mật khẩu (15m single-use, `202`), OAuth Google/Facebook (PKCE + `state`/`nonce`, không auto-link email chưa verify), hồ sơ, avatar strip EXIF, `login_events` | `03`, `04`, `06` | Phase 3, Phase 13 | `TC-AUTH2`, E2E #1 |
| **FR-02** | RBAC Policy Engine (`app/core/policy.py`, deny-by-default), `system_role` × `workspace_role`, route-permission scanner, IDOR `404` vs `403`, Admin đọc bài nộp ghi `audit_logs` | `02`, `06`, `10` | Phase 2 | `TC-RBAC`, `make lint` |
| **FR-03** | Workspace CRUD, quản trị thành viên, bảo vệ Owner cuối cùng (`409`), chuyển quyền Owner, mời qua email & mã mời atomic `use_count` | `03`, `04`, `11` | Phase 4, Phase 13 | `TC-WSCAMP`, E2E #2 |
| **FR-04** | Campaign CRUD (`draft/open/closed/archived`), bất biến `start_at ≤ deadline ≤ end_at`, nộp muộn (`is_late`), MIME whitelist, ngưỡng cờ AI & Similarity | `03`, `04`, `11` | Phase 4, Phase 13 | `TC-WSCAMP`, E2E #2 |
| **FR-05** | Calendar quản lý đợt nộp (Month/Week/Day/Agenda, mini-calendar), `PATCH /campaigns/{id}/schedule` với `If-Match`/ETag (`409`), múi giờ `Asia/Ho_Chi_Minh`/DST, `.ics`, phân quyền kéo thả | `04`, `17` | Phase 5, Phase 13 | `TC-CAL`, E2E #2 |
| **FR-06** | Documents & Versions, upload đa tệp, SHA-256 Dedupe (chặn cùng author `409`; cờ ẩn khác author + tách physical S3 object), Folders (≤5 cấp, chống cycle), Tags, Search/Filter URL-synced, Trash 30 ngày + cron purge, Copy/Cut/Paste, `HotkeyManager` | `03`, `04`, `12` | Phase 6, Phase 13 | `TC-DOC`, E2E #3 |
| **FR-07** | Hàng đợi 2 queue (`analysis`, `default`), `jobs` & `JobService.enqueue`, Redis Pub/Sub → SSE `/api/v1/events/stream` (`Last-Event-ID`, fallback polling, không query token), Notifications in-app + email/digest | `02`, `04`, `16` | Phase 1, Phase 7, Phase 13 | `TC-JOBSSE`, E2E #4 |
| **FR-08** | Phân tích AI-only v2 (`algorithm_version="2.0"`): **gỡ hoàn toàn `manipulation`**, cây EXIF/XMP ẩn GPS với author, ELA hỗ trợ AI, Re-run (`run_no+1`), Compare v1 vs v2 | `03`, `04`, `05` | Phase 8, Phase 13 | `TC-AI2`, E2E #4 |
| **FR-09** | Revision Advisor (giải thích đoạn nghi vấn, 3–5 gợi ý nguyên bản/minh bạch, câu hỏi tự kiểm, **cấm mẹo lách/humanizer**, fallback template) & Chatbot SSE ngữ cảnh AI/Similarity | `04`, `05` | Phase 8, Phase 13 | `TC-AI2`, E2E #4 |
| **FR-10** | Hệ thống Tương đồng / Đạo văn tách biệt trục AI: Unicode NFC tiếng Việt, 5-word k-shingle + winnowing + `pg_trgm` + exact span alignment, loại self-version, `imagehash` pHash/dHash, Reference Library, cross-workspace opt-in che danh tính | `03`, `04`, `05`, `13` | Phase 9, Phase 13 | `TC-SIM`, E2E #4 |
| **FR-11** | Quy trình Kiểm duyệt & Kháng cáo: state machine nộp bài, hàng đợi review, Duyệt/Từ chối (bắt buộc lý do), ghi chú `internal` vs `author_visible` theo offset/bbox, Appeal đính kèm tệp gốc & khóa `is_final` | `03`, `04`, `14` | Phase 10, Phase 13 | `TC-REV`, E2E #5 |
| **FR-12** | Secure Public Link (`/r/{token}`: mật khẩu Argon2id, TTL, atomic `max_views`, ẩn danh, `noindex`/`no-store`), Xuất PDF+QR HMAC (`/verify/{code}`) + SHA-256, CSV/XLSX chống formula injection | `04`, `06`, `15` | Phase 11, Phase 13 | `TC-SHARE`, E2E #6 |
| **FR-13** | Personal API Keys (`Bearer ak_...`, scopes ∩ quyền chủ key, TTL, rate limit riêng) & Webhooks (chống SSRF nhiều lớp + resolve-and-pin + cấm redirect + HMAC-SHA256 + retry & delivery log) | `04`, `06`, `15` | Phase 11, Phase 13 | `TC-SHARE`, E2E #6 |
| **FR-14** | Admin Console, Analytics Dashboard theo phạm vi quyền, **`audit_logs` bất biến** (DB trigger + revoke + hash-chain + redaction), `system_settings` động (Pydantic + Redis Pub/Sub + không vượt trần Nginx) | `03`, `04`, `06`, `16` | Phase 12, Phase 13 | `TC-ADMIN`, E2E #7 |
| **FR-15** | Tích hợp giao diện Google Stitch (`S00..S14`) sang React sạch, Tailwind v4 `@theme`, font Inter tự host `/fonts/`, không CDN/inline script, dark/light, WCAG 2.1 AA | `01`, `02`, `06`, `Prompts/INTEGRATION.md` | Phase 13, Phase 14 | `TC-FE`, Axe WCAG AA |

---

## 2. Ma trận Truy vết Phi chức năng (NFR → Spec → Phase v2 → Kiểm thử)

| Mã NFR | Yêu cầu | Tài liệu Spec | Phase kiểm soát | Công cụ / Kiểm chứng |
|---|---|---|---|---|
| **NFR-01** | Kiến trúc 4 tầng (`routes → controllers → services → repositories`) | `AGENTS.md`, `02` | Phase 1 (duy trì tới Phase 14) | `import-linter` (`lint-imports`) + `TC-ARCH` trong `make lint` & `make test` |
| **NFR-02** | Bảo mật (RBAC, OAuth PKCE, SSRF, CSV injection, immutable audit, CSP, no secrets) | `AGENTS.md`, `06`, `10`, `15`, `16` | Mọi phase, tổng kiểm Phase 14 | `TC-RBAC`, `TC-SHARE`, `TC-ADMIN`, `bandit`, `pip-audit`, `npm audit`, `trivy`, `gitleaks`, `check:bundle` |
| **NFR-03** | Hiệu năng & Tải (200 job đồng thời, 2 queue tách biệt, Similarity < 3s trên 1.000 tài liệu) | `01`, `02`, `13`, `16` | Phase 7, Phase 9, Phase 14 | Load test `TC-JOBSSE`, Benchmark `TC-SIM` |
| **NFR-04** | Khả dụng & Phục hồi (SSE `Last-Event-ID` + polling fallback, DeepSeek fallback, Trash 30 ngày) | `02`, `05`, `12`, `16` | Phase 6, 7, 8, 14 | `TC-DOC`, `TC-JOBSSE`, `TC-AI2` |
| **NFR-05** | Ngôn ngữ tiếng Việt & Accessibility WCAG 2.1 AA | `01`, `12`, `17`, `Prompts/00-design-system.md` | Phase 5, 6, 13, 14 | `TC-CAL`, `TC-FE`, `@axe-core/playwright` |
| **NFR-06** | Coverage & Release Gate (≥ 85% tổng, ≥ 95% `auth`/`policy`/`storage`/`webhook`, 7 E2E xanh) | `AGENTS.md`, `07`, `08` | Mọi phase, chốt Phase 14 | `make lint`, `make test`, Playwright E2E Suite |

---

## 3. Mâu thuẫn & Quyết định Mở cần xác nhận trước Phase 1

1. **Quy ước đường dẫn thư mục Prompt v2 (`Prompts/` vs `docs/v2/`)**:
   - Nội dung các file prompt (`Prompts/00-update-agents-specs.md`, `Prompts/phase-*.md`) đang tham chiếu đường dẫn `docs/v2/_context-v2.md` và `docs/v2/00-repo-audit.md`, trong khi các file thực tế hiện nằm tại `Prompts/` ở thư mục gốc repo. Tài liệu `AGENTS.md` và `docs/specs/` hiện đã trỏ đúng đường dẫn thực tế `Prompts/`. Cần xác nhận: giữ nguyên `Prompts/` hay di chuyển sang `docs/v2/`?
2. **Thư viện OAuth (Phase 3)**: Mặc định chọn **`httpx` thuần + `PyJWT[crypto]` + `cryptography`** vs lựa chọn thay thế **`authlib==1.5.2`**.
3. **Thư viện xuất PDF (Phase 11)**: Mặc định chọn **`reportlab==4.4.0`** (nhẹ, không rủi ro SSRF HTML-to-PDF) vs lựa chọn thay thế **`weasyprint`**.
4. **Thuật toán Similarity (Phase 9)**: Mặc định chọn **tự cài 5-word k-shingle + winnowing + PostgreSQL `pg_trgm`** (tất định 100%, giữ chính xác char offset tiếng Việt) vs lựa chọn thay thế **`datasketch==1.6.5`**.
5. **Thư viện Calendar FE (Phase 5)**: Mặc định chọn **tự dựng với `@dnd-kit/core`** (nhẹ, khớp 100% token Stitch & CSP không inline style) vs lựa chọn thay thế **FullCalendar (`@fullcalendar/react`)**.
6. **Mô hình chạy Worker 2 hàng đợi (Phase 1)**: Mặc định đề xuất **2 container `worker-analysis` và `worker-default`** (chung image, cô lập RAM/CPU tốt nhất) vs 1 container chạy 2 tiến trình `arq`.
7. **Tính bất biến `audit_logs` (Phase 12)**: Đề xuất áp dụng **cả 2 lớp** (PostgreSQL trigger chặn `UPDATE`/`DELETE` + thu hồi quyền sửa/xóa của app DB role + hash-chain `prev_hash`/`entry_hash`) để vừa đơn giản khi vận hành 1 DB user trong dev, vừa tách quyền sạch ở prod.
8. **Trạng thái file cũ trong Git trước khi commit Phase 0**:
   - Hiện working tree có sẵn các file prompt v1 đã xóa trong `docs/` (`docs/00a..00c`, `docs/phase-01..11`, `docs/_context.md`, `docs/README.md`), thư mục `Prompts/` mới chưa track, và 1 chỉnh sửa định dạng nhỏ ở `backend/tests/unit/test_security.py` (không thuộc Phase 0). Cần xác nhận bạn có muốn giữ/commit các thay đổi tài liệu Phase 0 ngay hay chờ chốt các quyết định trên trước.
