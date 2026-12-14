# AIDetector v2 — Nền tảng Thu nộp, Phát hiện Nội dung AI, Đối chiếu Tương đồng & Kiểm duyệt

**AIDetector v2 (`v2.0.0`)** là nền tảng full-stack phục vụ giảng viên, người kiểm duyệt, nhóm nghiên cứu và tổ chức quản lý quy trình **Workspace → Đợt nộp (Campaign) & Lịch (Calendar) → Tài liệu & Phiên bản → Phân tích AI-only (`algorithm_version="2.0"`) & Revision Advisor → Đối chiếu Tương đồng/Đạo văn tách biệt → Kiểm duyệt & Khiếu nại → Chia sẻ bảo mật (`/r/{token}`) & Xuất PDF+QR (`/verify/{code}`) → API Keys/Webhooks → Admin Console, Analytics & Nhật ký Kiểm toán bất biến**.

> **Lưu ý quan trọng**: Mọi kết quả từ AIDetector đều là **ước lượng xác suất**, **KHÔNG phải bằng chứng pháp lý hay khẳng định tuyệt đối**; trùng khớp văn bản **không đồng nghĩa đạo văn**; mọi quyết định học thuật cần **Reviewer đánh giá**. DeepSeek API chỉ nhận văn bản/JSON đã bọc phòng vệ prompt injection và **không bao giờ** nhận pixel ảnh hoặc tệp nhị phân.

---

## 1. Kiến trúc Hệ thống & 4 Tầng Backend

```text
Browser ──(HTTPS :443, TLS 1.2/1.3, strict CSP)──► Nginx (edge + internal)
                                                     ├── / , /workspaces , /calendar , /admin/* ──► frontend (React 19 + Stitch, no secrets)
                                                     ├── /api/v1/ & /api/v1/events/stream (SSE) ──► backend (FastAPI 4-layer)
                                                     ├── /r/{token} & /verify/{code}            ──► public share & QR verification
                                                     └── /storage/uploads/*                     ──► rustfs (S3 private presigned only)

Backend 4-layer (cưỡng chế bởi import-linter + AST tests):
  routes/ (HTTP + require(Permission.X)) ─► controllers/ (RBAC + Tx + @audited)
         ─► services/ (HTTP-agnostic) ─► repositories/ (Scoped SQLAlchemy) + models/

Workers (arq — 2 hàng đợi độc lập):
  ├── worker-analysis (arq:analysis) ──► validation, AI-only forensics, similarity, DeepSeek judge/advisor
  └── worker-default  (arq:default)  ──► mailpit/SMTP, PDF+QR/CSV/XLSX exports, SSRF-safe webhooks, cleanup crons
```

- **Cô lập mạng**: chỉ `nginx` publish cổng `80`/`443`. Các dịch vụ `postgres`, `redis`, `rustfs`, `mailpit`, `frontend` nằm hoàn toàn trong mạng `internal: true`.
- **Đa ngôn ngữ (`vi` ↔ `en`)**: toàn bộ giao diện React (`i18next`, 15 namespaces), mã lỗi, email hệ thống và phản hồi AI/Advisor hỗ trợ song ngữ.

---

## 2. Cài đặt & Khởi chạy Nhanh (< 5 phút)

### Yêu cầu trước
- Docker & Docker Compose v2
- `make` (hoặc chạy trực tiếp các lệnh tương đương trên PowerShell)

### Bước 1: Tạo `.env`, secrets và chứng chỉ TLS dev

**Linux / macOS:**
```bash
cp .env.example .env
bash scripts/init-dev-secrets.sh
bash scripts/gen-dev-certs.sh
```

**Windows PowerShell:**
```powershell
Copy-Item .env.example .env
.\scripts\init-dev-secrets.ps1
.\scripts\gen-dev-certs.ps1
```

*(Tùy chọn — dùng DeepSeek thật)*: Ghi khóa API vào `secrets/deepseek_api_key` (đã nằm trong `.gitignore`, **tuyệt đối không commit**).

### Bước 2: Khởi chạy, Migrate DB & Nạp dữ liệu mẫu (`make seed-dev`)

```bash
make up
make migrate
make seed-dev   # Chỉ chạy ở APP_ENV=dev; tự từ chối ở prod
```

Truy cập **`https://localhost`** (chấp nhận chứng chỉ dev tự ký lần đầu).

---

## 3. Tài khoản Demo sau `make seed-dev` (chỉ môi trường `dev`)

Mật khẩu chung cho toàn bộ tài khoản mẫu dev: **`DevSeed-Password!2026`**  
Workspace mẫu: **Khoa CNTT — Demo v2** (`khoa-cntt-demo-v2`) kèm 1 đợt nộp đang mở.

| Email | Vai trò hệ thống | Vai trò Workspace | Phạm vi thử nghiệm |
|---|---|---|---|
| `admin@aidetector.dev` | `admin` | `reviewer` | Toàn quyền + Admin Console (`/admin/users`, `/admin/settings`, `/admin/audit`) |
| `reviewer@aidetector.dev` | `user` | `reviewer` (`owner`) | Quản lý Workspace, Campaign/Calendar, Review Queue, Webhook, Analytics |
| `author@aidetector.dev` | `user` | `author` | Nộp bài, nộp lại v2, xem Revision Advisor, gửi khiếu nại, tạo Share Link bài mình |
| `member@aidetector.dev` | `user` | `member` | Xem tài liệu/kết quả của bản thân trong Workspace |
| `guest@aidetector.dev` | `user` | `guest` | Chỉ đọc nội dung được chia sẻ |

---

## 4. Biến Môi trường, Bí mật & Tài liệu API

- **Cấu hình không nhạy cảm** trong `.env` (mẫu tại [`.env.example`](.env.example)): `APP_ENV`, `PUBLIC_HOST`, `PUBLIC_ORIGIN`, `POSTGRES_*`, `REDIS_*`, `RUSTFS_*`, `JWT_*`, `DEEPSEEK_*`, `SMTP_*`, `OAUTH_GOOGLE_CLIENT_ID`, `OAUTH_FACEBOOK_APP_ID`, `NGINX_MAX_BODY_MB`.
- **Bí mật Docker (`/run/secrets/*`)**: `db_password`, `redis_password`, `jwt_secret`, `deepseek_api_key`, `rustfs_root_user`, `rustfs_root_password`, `rustfs_app_access_key`, `rustfs_app_secret_key`, `oauth_google_client_secret`, `oauth_facebook_app_secret`.
- **OpenAPI 3.1 công khai**: [`docs/api/openapi.json`](docs/api/openapi.json) (và trực tiếp tại `GET /api/v1/developer/openapi.json`).

---

## 5. Bảng Giới hạn Đã biết (Known Limitations)

| Thành phần | Giới hạn kỹ thuật & Rủi ro dương tính giả (False Positive) | Hướng dẫn diễn giải đúng |
|---|---|---|
| **Ước lượng nội dung AI (Văn bản)** | Văn bản ngắn (< 120 từ), văn bản chuẩn hóa (biểu mẫu, điều luật, định nghĩa sách giáo khoa), văn bản dịch máy hoặc bài viết bởi người học ngoại ngữ có thể tăng tỷ lệ **dương tính giả (false positive)**. | Luôn kết hợp độ tin cậy (`confidence`), các đoạn nghi ngờ (`suspicious_spans`), lịch sử phiên bản/bản nháp và đánh giá của Reviewer. |
| **Pháp y Ảnh AI & ELA** | Ảnh đã nén lại nhiều lần qua mạng xã hội (Zalo, Messenger, Facebook) bị mất siêu dữ liệu EXIF/XMP/C2PA; ELA chỉ phản ánh chênh lệch mức nén JPEG phục vụ bằng chứng phụ trợ AI, **không** khẳng định tuyệt đối ảnh do AI tạo. | Yêu cầu tác giả cung cấp tệp gốc chưa nén lại hoặc tệp nguồn khi điểm AI cao. |
| **Đối chiếu Tương đồng (Similarity)** | Thuật toán 5-word k-shingle + winnowing + `pg_trgm` phát hiện tốt sao chép nguyên văn và gần nguyên văn tiếng Việt, nhưng có thể trùng khớp hợp lệ trên trích dẫn, tài liệu tham khảo, công thức chuẩn; chưa phát hiện diễn giải lại hoàn toàn khác từ vựng (*deep paraphrase*). | Trùng khớp ≠ đạo văn; bật tùy chọn loại trừ trích dẫn/tài liệu tham khảo theo Campaign và kiểm tra trực tiếp nguồn đối chiếu. |
| **Revision Advisor & Chatbot** | Không cung cấp mẹo lách bộ phát hiện AI (*humanizer*/*bypass*) và không viết lại nguyên bài hộ tác giả; khi DeepSeek gián đoạn sẽ tự chuyển về gợi ý mẫu quy tắc an toàn. | Dùng gợi ý để bổ sung phân tích cá nhân, ví dụ thực nghiệm, trích dẫn nguồn và minh bạch công cụ đã dùng. |

---

## 6. Lệnh Chuẩn & Kiểm thử

| Lệnh | Mục đích |
|---|---|
| `make up` / `make down` | Khởi chạy / dừng toàn bộ 9 service Docker |
| `make migrate` / `make seed-dev` | Chạy Alembic migration / nạp dữ liệu mẫu dev |
| `make lint` | `ruff`, `mypy --strict`, `lint-imports`, AST architecture, `bandit`, FE `eslint`/`tsc`/`i18n:check` |
| `make test` | Backend `pytest` (coverage ≥ 85%) + Frontend `vitest` + `build` + `check:bundle` |
| `make e2e` | Playwright E2E qua Nginx HTTPS thật + `@axe-core/playwright` WCAG 2.1 AA |
| `make release-check` | Cổng phát hành toàn phần (`lint`, `test`, `gitleaks`, `check-nginx`, `backup-restore`, `e2e`, `npm audit`) |
