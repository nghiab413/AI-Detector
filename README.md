# AIDetector v2 — Nền tảng Thu nộp, Phát hiện Nội dung AI & Kiểm duyệt

**AIDetector v2** là nền tảng full-stack phân tích khả năng nội dung do **AI tạo sinh** trên **hình ảnh** (`JPEG`, `PNG`, `WebP`) và **tài liệu** (`PDF`, `DOCX`), kiến trúc 4 tầng (`routes → controllers → services → repositories`), tiến hóa hướng tới nền tảng thu nộp, kiểm tra tương đồng và kiểm duyệt đa workspace. Hệ thống trả về **% khả năng do AI tạo**, **độ tin cậy (`confidence`)**, **giải thích chi tiết**, **hướng kiểm chứng** và **chatbot giải thích thời gian thực (SSE)**. *(v2 đã loại bỏ hoàn toàn trục phát hiện chỉnh sửa ảnh/tài liệu `manipulation`.)*

> **Lưu ý quan trọng**: Mọi kết quả từ AIDetector đều là **ước lượng xác suất** dựa trên tổng hợp nhiều tín hiệu kỹ thuật tự động, **KHÔNG phải bằng chứng pháp lý hay khẳng định tuyệt đối**. DeepSeek API chỉ nhận dữ liệu văn bản/JSON đã bọc phòng vệ prompt injection và **không bao giờ** nhận pixel ảnh hoặc tệp gốc nhị phân.

---

## 1. Kiến trúc Hệ thống

```text
Browser ──(HTTPS :443, TLS 1.2/1.3)──► Nginx (edge + internal)
                                         ├── / , /login , /dashboard ... ──► frontend (React static, no secrets)
                                         ├── /api/v1/ (SSE no-buffer)    ──► backend (FastAPI, 4-layer)
                                         └── /storage/uploads/*          ──► rustfs (S3 private presigned only)

backend         ──► { postgres (internal), redis (internal), rustfs (internal), DeepSeek API (egress HTTPS) }
worker-analysis ──► queue: analysis (forensics AI-only, DeepSeek) ──► { postgres, redis, rustfs, DeepSeek API }
worker-default  ──► queue: default (mailpit/SMTP, cleanup, exports) ──► { postgres, redis, rustfs, mailpit (dev) }
```

- **Cô lập mạng**: chỉ `nginx` publish cổng `80`/`443`. Các dịch vụ `postgres`, `redis`, `rustfs`, `frontend` nằm hoàn toàn trong mạng `internal: true` (không có internet). Chỉ `backend` và `worker` có mạng `egress` để gọi HTTPS ra `api.deepseek.com`.
- **Bảo mật chiều sâu**: Argon2id + JWT `HS256` (hỗ trợ xoay vòng `kid`) lưu thuần trong bộ nhớ JS + refresh token xoay vòng trong cookie `HttpOnly; Secure; SameSite=Strict` + CSRF double-submit + cô lập `owner_id` (IDOR → `404`) + worker sandbox (`non-root`, `read_only`, `tmpfs noexec`, `cap_drop: ALL`).

---

## 2. Cài đặt & Khởi chạy Nhanh (< 5 phút)

### Yêu cầu trước
- Docker & Docker Compose v2
- `make` (hoặc chạy trực tiếp các lệnh `docker compose` trên Windows PowerShell)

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

*(Tùy chọn — dùng DeepSeek thật cho báo cáo & chatbot)*: Ghi khóa DeepSeek API của bạn vào `secrets/deepseek_api_key` (tệp này đã nằm trong `.gitignore`, **tuyệt đối không commit**).

### Bước 2: Khởi chạy toàn bộ stack & migrate DB

```bash
make up
make migrate
```

Truy cập ứng dụng tại **`https://localhost`** (chấp nhận chứng chỉ dev tự ký lần đầu trên trình duyệt).

---

## 3. Biến Môi trường & Bí mật

- **Cấu hình không nhạy cảm** đặt trong `.env` (mẫu tại [`.env.example`](.env.example)): `APP_ENV`, `PUBLIC_HOST`, `PUBLIC_ORIGIN`, `POSTGRES_DB`, `POSTGRES_USER`, `REDIS_HOST`, `RUSTFS_BUCKET`, `RUSTFS_PUBLIC_ENDPOINT`, `JWT_KEY_ID`, `JWT_ISSUER`, `JWT_AUDIENCE`, `JWT_ACCESS_TTL_MINUTES`, `JWT_REFRESH_TTL_DAYS`, `DEEPSEEK_BASE_URL`, `DEEPSEEK_MODEL`.
- **Bí mật** đặt trong `./secrets/*` (nạp qua Docker secrets `/run/secrets/*`):
  - `db_password`, `redis_password`, `jwt_secret` (≥ 32 ký tự), `deepseek_api_key`, `rustfs_root_user`, `rustfs_root_password`, `rustfs_app_access_key`, `rustfs_app_secret_key`.

---

## 4. Hướng dẫn Demo Nhanh

1. Mở `https://localhost/register` → tạo tài khoản (mật khẩu ≥ 12 ký tự) → đăng nhập tại `/login`.
2. Vào **Phân tích mới (`/upload`)** → kéo thả một ảnh (`JPEG`/`PNG`/`WebP` ≤ 20 MB) hoặc tài liệu (`PDF`/`DOCX` ≤ 25 MB).
3. Hệ thống tự động: xin presigned URL → tải trực tiếp lên RustFS qua Nginx `/storage/uploads/` → worker xác thực an toàn & chạy phân tích → chuyển sang trang **Kết quả (`/analyses/{id}`)**.
4. Xem đồng hồ **% Khả năng do AI tạo sinh**, **độ tin cậy**, **cảnh báo giới hạn**, bật/tắt **bản đồ mức lỗi nén ELA hỗ trợ ước lượng AI** (ảnh) hoặc **đoạn văn bản đáng lưu ý** (PDF/DOCX), mở rộng từng tín hiệu kỹ thuật và đánh dấu **checklist kiểm chứng**.
5. Đặt câu hỏi ngay trong khung **Chatbot giải thích** (streaming SSE theo thời gian thực, hỗ trợ nút Dừng & Thử lại).
6. Quản lý/xóa phân tích ở `/dashboard`, đăng xuất mọi thiết bị hoặc xóa vĩnh viễn tài khoản ở `/settings`.

---

## 5. Lệnh Kiểm thử & Kiểm toán Phát hành

| Lệnh | Mục đích |
|---|---|
| `make up` / `make down` | Khởi chạy / dừng toàn bộ stack Docker Compose |
| `make migrate` | Áp dụng migration Alembic lên PostgreSQL |
| `make lint` | Chạy `ruff`, `mypy --strict`, `import-linter` (`lint-imports`), AST 4-layer tests, `bandit` (backend) và `eslint`, `tsc --noEmit` (frontend) |
| `make test` | Chạy `pytest` + coverage ≥ 85% (backend) và `vitest` + `vite build` + `check:bundle` (frontend) |
| `make release-check` | Chạy trọn gói: `lint` + `test` + `gitleaks` (toàn lịch sử Git) + `check-nginx` + `backup-restore` + Playwright E2E |
| `.\scripts\security-audit.ps1` | Quét cổng host, kiểm tra rò secret trong container/layer, `bandit`, `npm audit --omit=dev`, `gitleaks` |

---

## 6. Bảng Giới hạn Đã biết của Bộ Phát hiện (Viết Trung thực)

Không có công cụ phát hiện AI hay pháp y ảnh nào đạt độ chính xác 100%. Người dùng **bắt buộc** đối chiếu kết quả cùng nguồn gốc tệp và bối cảnh thực tế:

| Nhóm tệp | Tình huống làm suy giảm độ chính xác | Ảnh hưởng điển hình | Cách hệ thống xử lý |
|---|---|---|---|
| **Hình ảnh** | Ảnh gửi qua mạng xã hội/ứng dụng nhắn tin (Facebook, Zalo, Messenger, Telegram) | Bị nén lại nhiều lần và xóa sạch EXIF → giảm mạnh độ nhạy của ELA, FFT và metadata AI | Tự động hạ `confidence`, liệt kê rõ giới hạn trong `limitations` |
| **Hình ảnh** | Ảnh chụp màn hình, ảnh xuất từ công cụ thiết kế (Canva, Figma, Photoshop) | Không có EXIF máy ảnh và có vùng đồ họa phẳng → có thể tạo dương tính giả nhẹ trên tín hiệu metadata/ELA | Không kết luận tuyệt đối; đề xuất xin tệp gốc (RAW/HEIC/JPEG gốc) |
| **Hình ảnh** | Ảnh AI chất lượng cao đã qua chụp lại màn hình hoặc thêm nhiễu giả | Che giấu dấu vết phổ tần số & metadata công cụ AI → nguy cơ âm tính giả | Kết hợp đa tín hiệu độc lập và luôn hiển thị khuyến nghị kiểm chứng ngược |
| **Hình ảnh** | Chứng thực Content Credentials (C2PA) | Phần lớn máy ảnh và mạng xã hội hiện chưa gắn/giữ nguyên C2PA → thường ở trạng thái `n/a` | Tự động chuẩn hóa lại trọng số các tín hiệu khả dụng |
| **PDF / DOCX** | Văn bản ngắn (< 150 từ) | Không đủ mẫu thống kê cho độ biến thiên câu (`burstiness`) và đa dạng từ vựng | Giảm mạnh `confidence` và cảnh báo văn bản quá ngắn |
| **PDF / DOCX** | Văn bản hành chính, hợp đồng, thông báo khuôn mẫu, báo cáo kỹ thuật hoặc dịch máy | Độ dài câu đều và nhiều cụm từ chuyển ý trang trọng → dễ bị chấm cao (dương tính giả) | Nêu rõ trong `limitations` và khuyến nghị đối chiếu lịch sử phiên bản / bản nháp |
| **PDF / DOCX** | Văn bản do AI tạo sau đó con người biên tập kỹ lại | Làm mờ các đặc trưng thống kê và mẫu cụm từ → nguy cơ âm tính giả | Kết hợp metadata tài liệu, tracked changes, ảnh nhúng và trao đổi trực tiếp với tác giả |

---

## 7. Tài liệu Liên quan

- [Báo cáo Rà soát Bảo mật](docs/security-review.md)
- [Sổ tay Vận hành & Xoay vòng Bí mật](docs/runbook.md)
- [Mô hình Đe dọa STRIDE](docs/threat-model.md)
- [Kiến trúc Công nghệ](docs/tech-stack.md)
- [Ma trận Truy vết Yêu cầu](docs/specs/09-traceability.md)
- [Nhật ký Thay đổi](CHANGELOG.md)
