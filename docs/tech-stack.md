# Kiến trúc Công nghệ & Phiên bản Ghim (`docs/tech-stack.md`)

Tài liệu này chốt toàn bộ công nghệ, phiên bản ghim cụ thể (đã rà soát phiên bản ổn định mới nhất còn được hỗ trợ tính đến tháng 11/2026), lý do lựa chọn, phân tích rủi ro bảo mật khi xử lý tệp không tin cậy và quy ước hạ tầng cho dự án **AIDetector**.

> **Lưu ý về lockfile**: Phiên bản trong tài liệu này là phiên bản mục tiêu để ghim chính xác (`==` trong `pyproject.toml`/`uv.lock`, phiên bản cố định trong `package-lock.json`, tag + `@sha256` digest cho Docker image ở Phase 1). Khi cài đặt thực tế, công cụ giải phụ thuộc (`uv` / `pip-compile` / `npm ci`) sẽ khóa toàn bộ cây phụ thuộc chuyển tiếp.

---

## 1. Bảng tổng quan công nghệ

| Lớp | Công nghệ | Phiên bản ghim | Lý do chọn | Phương án thay thế bị loại |
|---|---|---|---|---|
| Ngôn ngữ Backend | Python | `3.12.x` (`python:3.12-slim`) | Quyết định đã chốt; hệ sinh thái pháp y ảnh & FastAPI ổn định, hỗ trợ dài hạn đến 10/2028 | Python 3.13/3.14 (một số wheel C-extension pháp y cập nhật chậm hơn), Node/Go (thiếu hệ sinh thái OpenCV/SciPy/Pillow) |
| Web API | FastAPI + Uvicorn | `fastapi==0.165.0`, `uvicorn==0.54.0` | Async gốc, tích hợp chặt Pydantic v2, sinh OpenAPI chuẩn, hỗ trợ SSE tốt | Django REST (nặng, không thuần async), Flask (thiếu schema typing gốc) |
| Validation & Config | Pydantic v2 + pydantic-settings | `pydantic==2.14.4`, `pydantic-settings==2.16.3` | Validate tốc độ cao (Rust core), `SecretStr`, hỗ trợ đọc Docker secrets từ thư mục file | Marshmallow (chậm hơn, tách rời type hints), `os.environ` thủ công (dễ sót validate) |
| ORM & Migration | SQLAlchemy 2.0 async + asyncpg + Alembic | `sqlalchemy==2.0.58`, `asyncpg==0.32.0`, `alembic==1.20.1` | Đúng quyết định SQLAlchemy 2.0 async (nhánh bảo trì ổn định 2.0.x); `asyncpg` hiệu năng cao; migration có kiểm soát | SQLAlchemy 2.1 (tránh thay đổi hành vi sớm ngoài spec 2.0), Tortoise ORM (hệ sinh thái migration yếu hơn) |
| Cơ sở dữ liệu | PostgreSQL | `postgres:16-alpine` (16.x) | Quyết định đã chốt; ACID mạnh, JSONB, partial unique index (`LOWER(email)`), cascade rõ ràng | MySQL (JSON/index kém linh hoạt hơn), SQLite (không phù hợp multi-container/worker đồng thời) |
| Hàng đợi & Cache | Redis + arq | `redis:7-alpine`, `arq==0.28.0`, `redis-py` (tương thích arq, ghim qua lockfile) | Async thuần cùng event loop Python/FastAPI, nhẹ hơn Celery, dùng chung Redis cho rate limit | Celery (nặng, đồng bộ mặc định, cấu hình phức tạp), RabbitMQ (thêm thành phần hạ tầng) |
| Object Storage | RustFS + aioboto3/boto3 | `rustfs/rustfs:1.0.5` (ghim digest), `aioboto3==15.5.0` | Đúng quyết định; S3-compatible viết bằng Rust, hiệu năng cao, hỗ trợ presigned URL & bucket private | MinIO (đã thay thế bằng RustFS theo quyết định dự án), lưu đĩa cục bộ (khó cô lập & dọn rác) |
| LLM Client | DeepSeek API qua `httpx` | `httpx==0.28.1` | Kiểm soát hoàn toàn timeout, retry, circuit breaker, stream SSE hủy ngay khi client ngắt, không kéo dependency thừa | `openai` Python SDK (ẩn nhiều cơ chế retry/log bên trong, khó kiểm soát canary/redaction tuyệt đối hơn) |
| Xác thực | `argon2-cffi` + `PyJWT` | `argon2-cffi==25.1.0`, `PyJWT==2.15.1` | Argon2id chuẩn OWASP chống GPU/ASIC; PyJWT gọn, ép buộc `algorithms=[...]` tường minh | bcrypt (giới hạn 72 byte), `python-jose` (ít bảo trì, từng có lỗ hổng CVE) |
| Frontend | React + TypeScript + Vite | `react@19.3.1`, `typescript@7.0.2` (hoặc `5.9.x` nếu plugin ESLint chưa hỗ trợ TS 7 — xem Mục 11), `vite@8.3.8` | Đúng quyết định; hệ sinh thái mạnh, build nhanh, static bundle nhẹ phục vụ qua Nginx | Next.js (không cần SSR, tăng bề mặt tấn công Node server), Vue/Svelte (ngoài quyết định đã chốt) |
| UI & State FE | Tailwind CSS v4 + TanStack Query + React Router + Zod | `tailwindcss@4.3.5`, `@tanstack/react-query@5.108.2`, `react-router-dom@7.18.6`, `zod@4.6.7` | Tốc độ phát triển cao, cache/polling trạng thái phân tích tốt, validate API runtime | Redux Toolkit (dư thừa cho server state), Material UI (bundle nặng) |
| Reverse Proxy | Nginx | `nginx:stable-alpine` (ghim minor tag + digest ở Phase 1) | Nhẹ, chuẩn công nghiệp cho TLS, security header, rate limit, proxy `/storage/` và tắt buffering cho SSE | Traefik/Caddy (cấu hình header/SSE/Storage proxy không tường minh bằng Nginx theo yêu cầu đề tài) |
| Logging | `structlog` | `structlog==26.1.0` | Log JSON có cấu trúc, dễ gắn `request_id` và processor che bí mật (redaction) | `logging` mặc định (dễ in chuỗi tự do làm rò dữ liệu nhạy cảm) |

---

## 2. Chi tiết lớp Backend

| Thành phần | Thư viện & Phiên bản | Vai trò & Thiết kế cụ thể |
|---|---|---|
| API Framework | `fastapi==0.165.0`, `uvicorn[standard]==0.54.0` | Cung cấp REST `/api/v1/*` và `StreamingResponse` cho SSE. Chạy 1–2 worker Uvicorn non-root sau Nginx. |
| Schema & Config | `pydantic==2.14.4`, `pydantic-settings==2.16.3`, `email-validator` | Mọi input schema bật `ConfigDict(extra="forbid")`. `Settings` đọc `secrets_dir="/run/secrets"` ưu tiên trước biến môi trường; mọi bí mật dùng `SecretStr`. App từ chối khởi động nếu thiếu secret hoặc JWT key < 32 byte. |
| DB Async | `sqlalchemy==2.0.58`, `asyncpg==0.32.0`, `alembic==1.20.1` | Dùng `AsyncSession`, `expire_on_commit=False`, pool size hữu hạn, query timeout. Alembic chạy đồng bộ hoặc async driver khi migrate. |
| Mật khẩu | `argon2-cffi==25.1.0` | Thuật toán **Argon2id**, tham số mặc định theo khuyến nghị OWASP (`time_cost=3`, `memory_cost=65536` KiB, `parallelism=4` — cấu hình thấp hơn riêng cho test để test chạy nhanh). |
| JWT | `PyJWT==2.15.1` (+ `cryptography` nếu dùng EdDSA/RS256) | Mặc định dùng `HS256` với secret ≥ 256-bit (hoặc hỗ trợ `kid` cho key rotation ở Phase 11). Luôn truyền `algorithms=["HS256"]`, `options={"require": ["exp", "iat", "sub", "jti", "iss", "aud", "typ"]}`. |
| S3 / RustFS | `aioboto3==15.5.0` (kéo `boto3`/`botocore`) | Tạo presigned PUT/POST (ràng buộc `Content-Type` và kích thước), presigned GET ngắn hạn, `head_object`, `delete_object`, stream object vào worker. Ký bằng endpoint công khai (`https://<host>/storage`) để khớp chữ ký qua Nginx. |
| DeepSeek API | `httpx==0.28.1` | Gọi trực tiếp `POST https://api.deepseek.com/chat/completions` (OpenAI-compatible) cho `deepseek-chat` (và cấu hình được `deepseek-reasoner`). Tự kiểm soát `Timeout`, exponential backoff (429/5xx), circuit breaker, `asyncio.Semaphore` và redaction header `Authorization` trong mọi exception/log. |
| Hàng đợi Worker | `arq==0.28.0`, `redis` (phiên bản tương thích `arq` được ghim trong lockfile) | Chạy tiến trình tách biệt (`worker` container) xử lý xác thực tệp, trích xuất, pháp y ảnh, chấm điểm văn bản và tạo báo cáo. Hỗ trợ `job_timeout` cứng và retry có giới hạn. |
| Rate Limit | Bộ giới hạn tự viết trên Redis (Lua script sliding window / token bucket) | Không phụ thuộc `slowapi` (tránh giới hạn của `limits` với async key phức tạp như `IP + email` hoặc `user_id + route`). Dùng Lua script nguyên tử trong Redis cho rate limit + khóa tạm thời lũy tiến đăng nhập. |
| Logging | `structlog==26.1.0` | Xuất JSON trên `stdout`. Processor tùy chỉnh tự động che mọi khóa chứa `authorization`, `cookie`, `password`, `secret`, `token`, `api_key`, `deepseek`, cũng như pattern khóa API (`sk-...`). |

---

## 3. Thư viện phân tích nội dung & Phân tích rủi ro bảo mật

Mọi thư viện phân tích tệp **chỉ chạy trong container `worker`** (không chạy trong tiến trình API), dưới user `non-root`, giới hạn CPU/RAM (`mem_limit`, `pids_limit`), `read_only` rootfs với thư mục tạm `tmpfs` cô lập bị xóa ngay sau mỗi job, và **timeout cứng**.

| Thư viện | Phiên bản ghim | Mục đích | Rủi ro bảo mật khi parse tệp không tin cậy | Biện pháp giảm thiểu bắt buộc |
|---|---|---|---|---|
| `python-magic` | `0.4.27` (+ `libmagic1` hệ thống) | Kiểm tra magic bytes/MIME thực của tệp (không tin đuôi tệp hay `Content-Type` client) | Lỗ hổng parser `libmagic` với tệp dị dạng; chi phí đọc tệp lớn | Chỉ đọc đầu tệp (ví dụ 8–64 KB đầu) để nhận diện MIME; cập nhật `libmagic1` từ Debian slim security repo; kết hợp kiểm tra cấu trúc thực tế của từng định dạng. |
| `Pillow` | `13.0.0` | Đọc/chuẩn hóa JPEG, PNG, WebP; xuất ảnh làm việc đã strip EXIF; tạo ảnh nén lại cho ELA và overlay heatmap | **Decompression bomb** (ảnh nhỏ nén thành hàng trăm triệu pixel gây OOM); lỗ hổng C decoder (libjpeg/libpng/libwebp); ảnh animated nhiều frame | Đặt `Image.MAX_IMAGE_PIXELS = 25_000_000` (25 MP); kiểm tra kích thước width/height trước khi `load()`; giới hạn chỉ lấy frame đầu cho WebP động; ép giới hạn RAM container & timeout. |
| `numpy` + `scipy` | `numpy==2.5.5`, `scipy==1.18.1` | Tính toán ma trận ELA, phương sai nhiễu theo khối, biến đổi FFT/DCT phổ tần số, thống kê văn bản | Cấp phát mảng khổng lồ gây OOM nếu ảnh không được giới hạn kích thước | Resize ảnh làm việc về cạnh tối đa cấu hình (ví dụ ≤ 2048 px cho tín hiệu tần số/nhiễu) trước khi chuyển sang `float32`; chặn mảng rỗng/NaN/Inf. |
| `opencv-python-headless` | `5.0.0.93` | Phát hiện copy-move (ORB/SIFT keypoints + descriptor matching), phân tích cạnh/khối nhiễu, tô màu heatmap | Bề mặt C++ lớn khi decode ảnh trực tiếp (`cv2.imdecode`); thời gian khớp đặc trưng tăng bậc hai nếu quá nhiều keypoints | **Không** dùng OpenCV để decode tệp gốc trực tiếp; luôn decode & chuẩn hóa qua Pillow trước rồi mới chuyển mảng RGB sang OpenCV; giới hạn số keypoint (vd `nfeatures=1500`) và timeout từng tín hiệu. |
| `piexif` + `exifread` | `piexif==1.1.3`, `exifread==3.5.1` | Đọc EXIF/IFD, phần mềm chỉnh sửa, thời gian chụp/sửa, chuỗi dấu hiệu AI trong metadata | Vòng lặp vô hạn trong cấu trúc IFD lỗi, chuỗi metadata siêu dài, ký tự điều khiển/RTLO/XSS khi hiển thị | Giới hạn số lượng tag và độ dài chuỗi đọc ra (cắt ở 512 ký tự/tag); lọc ký tự điều khiển; đặt timeout đọc metadata; bắt mọi exception để không làm sập pipeline. |
| `c2pa-python` *(tùy chọn, fallback nhẹ nhàng)* | `0.39.0` | Đọc Content Credentials (C2PA manifest) xác minh nguồn gốc ảnh/chữ ký công cụ tạo ảnh AI | Thư viện native Rust/C parse cấu trúc JUMBF phức tạp; có thể không tương thích trên một số kiến trúc hoặc tệp dị dạng | Đóng gói trong adapter độc lập với `status="n/a"` nếu không có manifest hoặc `status="error"` nếu parse lỗi/timeout; không bao giờ tin chữ ký chưa verify chuỗi chứng chỉ (chỉ ghi rõ trạng thái `verified` vs `unverified`). |
| `PyMuPDF` (`pymupdf`) + `pypdf` | `pymupdf==2.1` (hoặc bản 1.26.x ổn định tương thích Python 3.12 nếu 2.1 có yêu cầu hệ thống khác), `pypdf==7.1.1` | `PyMuPDF`: trích văn bản theo trang, font, ảnh nhúng nhanh. `pypdf`: kiểm tra cấu trúc đối tượng PDF (JavaScript, `/Launch`, `/EmbeddedFile`, số lần incremental update/revision) | PDF là định dạng phức tạp: object stream bomb, đệ quy sâu, JavaScript, `/Launch`, `/URI`, tệp mã hóa, polyglot PDF/ZIP | **Không bao giờ** render/thực thi JavaScript hay hành động chủ động; kiểm tra & từ chối/cảnh báo `/JavaScript`, `/JS`, `/Launch`, `/EmbeddedFile`; giới hạn cứng ≤ 100 trang, tổng ký tự trích xuất ≤ 500.000; timeout theo trang và tổng tệp; ảnh nhúng tối đa 20 ảnh/tài liệu. |
| `python-docx` + `defusedxml` | `python-docx==1.2.0`, `defusedxml==0.7.1` | Đọc văn bản theo đoạn, core/app properties, font/style, tracked changes (`w:ins`/`w:del`), comments, ảnh nhúng | DOCX thực chất là tệp **ZIP chứa XML**: **Zip bomb**, path traversal (`../`) trong entry ZIP, **XXE / Billion Laughs XML bomb**, macro (`vbaProject.bin`), OLE nhúng, liên kết ngoài (`external relationship`) | Trước khi mở bằng `python-docx`, validator tự mở bằng `zipfile`: giới hạn ≤ 500 entry, tổng kích thước giải nén ≤ 50 MB, tỉ lệ nén ≤ 100:1, chặn `..` và đường dẫn tuyệt đối, chặn `vbaProject.bin` / `embeddings/` / `TargetMode="External"`. Mọi thao tác parse XML tùy chỉnh (tracked changes, metadata) bắt buộc dùng `defusedxml`. |
| `pytesseract` *(tùy chọn)* | `0.3.13` (+ `tesseract-ocr`, `tesseract-ocr-vie`, `tesseract-ocr-eng`) | OCR văn bản trong ảnh hoặc PDF dạng scan để phục vụ chấm điểm văn bản | Gọi tiến trình con (`subprocess` tesseract): nguy cơ treo CPU, ngốn RAM trên ảnh nhiễu, command injection nếu truyền tên tệp không sạch | Chỉ gọi khi bật cờ cấu hình và ảnh/PDF scan đạt điều kiện; truyền ảnh qua đường dẫn nội bộ do server sinh (không bao giờ dùng tên tệp user); bắt buộc đặt `timeout=15` giây và giới hạn kích thước ảnh đầu vào. |
| `langdetect` | `1.0.9` | Nhận diện ngôn ngữ văn bản (ưu tiên `vi` / `en`) để chọn bộ từ nối khuôn mẫu & ngưỡng tín hiệu văn bản | Có tính ngẫu nhiên nhẹ nếu không cố định seed; văn bản quá ngắn gây sai lệch | Cố định `DetectorFactory.seed = 0` để đảm bảo tính tất định; chỉ chạy khi văn bản ≥ 50 ký tự, dưới ngưỡng gán `unknown`. |
| **ClamAV** *(tùy chọn, mặc định TẮT ở dev)* | `clamav/clamav:stable` (sidecar tùy chọn qua Docker Compose profile `av`) | Quét malware chữ ký trước khi xử lý sâu ở môi trường production | Tiêu tốn RAM lớn (~1–1.5 GB cho cơ sở dữ liệu chữ ký) và cần cập nhật `freshclam` thường xuyên | Không bắt buộc trong profile dev mặc định để giữ máy nhẹ; thiết kế cổng mở rộng (`MalwareScanner` interface với `NoOpScanner` mặc định và `ClamAVScanner` bật qua profile `av` khi triển khai production). |

---

## 4. Chi tiết lớp Frontend

| Thành phần | Thư viện & Phiên bản | Lý do & Yêu cầu bảo mật |
|---|---|---|
| Core & Build | `react@19.3.1`, `react-dom@19.3.1`, `vite@8.3.8`, `typescript@7.0.2` *(hoặc `5.9.x` — xem Mục 11)* | Build ra tệp tĩnh thuần (HTML/JS/CSS) phục vụ trực tiếp từ Nginx; không có runtime Node ở production; tuân thủ CSP không inline script. |
| Routing & Data | `react-router-dom@7.18.6`, `@tanstack/react-query@5.108.2`, `zod@4.6.7` | Route guard cho trang yêu cầu đăng nhập; TanStack Query tự quản lý polling tiến trình phân tích, cache và hủy request khi rời trang; Zod validate toàn bộ payload từ API. |
| Styling & Icon | `tailwindcss@4.3.5`, `@tailwindcss/vite@4.3.5`, `lucide-react@1.77.0` | Thiết kế responsive, hỗ trợ dark/light mode và tương phản WCAG AA. |
| Biểu đồ & Gauge | `recharts` (`2.x` ổn định mới nhất) + component SVG Radial Gauge tùy biến nhẹ | Hiển thị gauge % AI / % nghi chỉnh sửa có nhãn chữ + màu + icon (không chỉ dựa vào màu), thanh tín hiệu dễ đọc, tối ưu a11y (`role="meter"`, `aria-valuenow`). |
| SSE Client | `fetch` API chuẩn + `eventsource-parser@4.1.3` | **Tại sao KHÔNG dùng `EventSource` mặc định?** `EventSource` của trình duyệt chỉ hỗ trợ phương thức `GET` và **không cho phép gắn header tùy biến** như `Authorization: Bearer <access_token>`. Đưa access token lên query string sẽ vi phạm bảo mật (rò rỉ vào log Nginx, lịch sử trình duyệt, Referer). Dùng `fetch` (`POST /api/v1/chat/sessions/{id}/messages`) kết hợp `AbortController` và `eventsource-parser` cho phép gửi `Authorization` header an toàn, gửi body JSON, hủy stream ngay lập tức khi bấm "Dừng" và xử lý chunk bị cắt giữa chừng chuẩn xác. |
| Render Markdown | `react-markdown@10.1.0`, `rehype-sanitize@6.0.0` | Không cho phép HTML thô (không dùng `rehype-raw`, không `dangerouslySetInnerHTML`), lọc sạch các liên kết `javascript:` / `data:` để chống XSS từ phản hồi LLM hoặc trích dẫn tài liệu. |
| Kiểm thử FE | `vitest@5.1.1`, `@testing-library/react@16.3.3`, `@playwright/test@1.65.1`, `@axe-core/playwright` | Unit/component test cho form, gauge, SSE parser, Markdown XSS sanitizer; E2E qua Nginx; kiểm tra accessibility tự động. |

---

## 5. Hạ tầng & Đóng gói

| Thành phần | Image / Công cụ | Phiên bản ghim | Ghi chú triển khai |
|---|---|---|---|
| Orchestrator | Docker Compose v2 | Compose Specification v2 | Chạy cục bộ và staging bằng `docker compose up -d`; có `docker-compose.test.yml` riêng cho CI/test. |
| Reverse Proxy | `nginx` | `nginx:stable-alpine` *(ghim minor + digest ở Phase 1)* | TLS 1.2/1.3; self-signed cert cho dev (tạo qua `scripts/gen-dev-certs.sh` bằng OpenSSL hoặc `mkcert`); proxy `/` → frontend, `/api/v1/` → backend, `/storage/` → rustfs. |
| Database | `postgres` | `postgres:16-alpine` | Volume bền vững `pg_data`, healthcheck `pg_isready`, mật khẩu qua Docker secret `POSTGRES_PASSWORD_FILE`. |
| Queue / Cache | `redis` | `redis:7-alpine` | Bật `requirepass` (nạp từ secret), tắt các lệnh nguy hiểm (`FLUSHALL`, `CONFIG` ở prod), `maxmemory` + `noeviction` cho hàng đợi hoặc tách DB index (DB 0: arq queue, DB 1: rate-limit/cache). |
| Object Storage | `rustfs/rustfs` | `rustfs/rustfs:1.0.5` *(ghim digest ở Phase 1)* | Lưu trữ object S3-compatible, volume `rustfs_data`, chỉ phục vụ bucket `uploads` private qua Nginx `/storage/`; tắt/không mở console web ra ngoài Nginx. |
| Chứng chỉ Dev | `openssl` / `mkcert` | Hệ thống | Script `scripts/gen-dev-certs.sh` sinh cert cho `localhost` vào thư mục `nginx/certs/` (gitignored). |

---

## 6. Công cụ Chất lượng & Bảo mật (QA / DevSecOps)

| Nhóm | Công cụ | Phiên bản ghim | Mục đích |
|---|---|---|---|
| Test Backend | `pytest==9.2.0`, `pytest-asyncio==1.5.0`, `pytest-cov==7.1.0`, `hypothesis==6.170.15`, `testcontainers==4.15.0` | Đã ghim | Unit, integration, fuzz validator/parser, đo coverage (≥ 85% tổng, ≥ 95% auth/storage/authz). |
| Lint & Type BE | `ruff==0.17.4`, `mypy==2.4.1` | Đã ghim | Format, lint (bao gồm luật bảo mật `S`/flake8-bandit), kiểm tra kiểu nghiêm ngặt (`--strict`). |
| Lint & Type FE | `eslint` (v9+ flat config), `typescript-eslint`, `tsc --noEmit` | Ghim trong `package-lock.json` | Kiểm tra cú pháp, React hooks, kiểu nghiêm ngặt. |
| SAST & Dependency | `bandit==1.9.4`, `pip-audit==2.10.1`, `npm audit` | Đã ghim | Quét lỗ hổng mã nguồn Python và CVE trong dependency backend/frontend. |
| Container & Secret | `trivy` (latest stable binary/action), `gitleaks` (v8.x), `pre-commit` | Ghim trong `.pre-commit-config.yaml` & CI | Quét CVE image Docker & Dockerfile/Compose; chặn commit secret từ máy lập trình viên và quét toàn bộ Git history. |

---

## 7. Sơ đồ Service trong Docker Compose

Hai mạng cô lập:
- `edge`: chỉ kết nối `nginx` ra ngoài host (publish port `80` và `443`).
- `internal` (`internal: true`, không ra internet trực tiếp từ Docker bridge nội bộ; ngoại lệ: `backend` và `worker` cần egress HTTPS tới `api.deepseek.com` nên có mạng `egress` riêng không publish port hoặc firewall egress chỉ cho phép HTTPS 443 — xem ghi chú bên dưới).

> **Lưu ý kiến trúc mạng cho DeepSeek API**: Mạng Docker có `internal: true` chặn hoàn toàn kết nối ra internet. Vì `backend` (chatbot SSE) và `worker` (DeepSeek-judge, giải thích báo cáo) cần gọi `https://api.deepseek.com`, thiết kế dùng 3 mạng tường minh (hoặc 2 mạng + egress):
> - `edge`: `nginx` (publish 80/443).
> - `internal` (`internal: true`): `nginx`, `frontend`, `backend`, `worker`, `postgres`, `redis`, `rustfs` — mọi giao tiếp nội bộ đi qua đây; `postgres`, `redis`, `rustfs`, `frontend` **không có internet**.
> - `egress` (bridge thường, không publish port): chỉ gắn cho `backend` và `worker` để gọi HTTPS ra `api.deepseek.com`.

| Service | Image | Mạng | Port Publish | Volume | Healthcheck | User | Secrets được nạp | Giới hạn tài nguyên (dev/base) |
|---|---|---|---|---|---|---|---|---|
| `nginx` | `nginx:stable-alpine` | `edge`, `internal` | `80:80`, `443:443` | `./nginx/nginx.conf:ro`, `./nginx/certs:ro`, `frontend_dist:/usr/share/nginx/html:ro` (hoặc proxy tới `frontend`) | `wget -qO- --no-check-certificate https://127.0.0.1/healthz` | non-root (`nginx` hoặc `101:101`) | Không | `0.5 CPU`, `128 MB` |
| `frontend` | Build đa tầng (`node:22-alpine` → `nginxinc/nginx-unprivileged:stable-alpine`) | `internal` | **Không** | Không (rootfs `read_only: true`, tmpfs `/tmp`, `/var/cache/nginx`) | `wget -qO- http://127.0.0.1:8080/` | `101:101` (non-root) | **Không có bất kỳ secret nào** | `0.25 CPU`, `64 MB` |
| `backend` | Build đa tầng (`python:3.12-slim`) | `internal`, `egress` | **Không** | `tmpfs /tmp` (`read_only: true`) | `python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health')"` | `appuser` (`1000:1000`) | `db_password`, `redis_password`, `jwt_secret`, `rustfs_app_access_key`, `rustfs_app_secret_key`, `deepseek_api_key` | `1.0 CPU`, `512 MB` |
| `worker` | Chung image backend (`python:3.12-slim`, entrypoint `arq`) | `internal`, `egress` | **Không** | `tmpfs /tmp/aidetector-work` (giới hạn `256 MB`, `noexec,nosuid,nodev`), rootfs `read_only: true` | Kiểm tra tiến trình arq / Redis ping | `appuser` (`1000:1000`) | `db_password`, `redis_password`, `rustfs_app_access_key`, `rustfs_app_secret_key`, `deepseek_api_key` | `2.0 CPU`, `1536 MB`, `pids_limit: 128` |
| `postgres` | `postgres:16-alpine` | `internal` | **Không** | `pg_data:/var/lib/postgresql/data` | `pg_isready -U $POSTGRES_USER -d $POSTGRES_DB` | `postgres` (non-root) | `db_password` | `1.0 CPU`, `512 MB` |
| `redis` | `redis:7-alpine` | `internal` | **Không** | `redis_data:/data` | `redis-cli -a "$(cat /run/secrets/redis_password)" ping` | `redis` (non-root) | `redis_password` | `0.5 CPU`, `256 MB` |
| `rustfs` | `rustfs/rustfs:1.0.5` | `internal` | **Không** | `rustfs_data:/data` | HTTP/TCP check cổng nội bộ `9000` | non-root (theo image) | `rustfs_root_user`, `rustfs_root_password` | `1.0 CPU`, `512 MB` |

Tất cả container (nơi khả thi) bật: `security_opt: ["no-new-privileges:true"]`, `cap_drop: ["ALL"]`, `restart: unless-stopped`.

---

## 8. Quản lý Bí mật (Secrets Management)

Mọi secret dev nằm trong thư mục `./secrets/` (bắt buộc trong `.gitignore` và `.dockerignore`), được mount vào `/run/secrets/<tên>` trong Docker Compose. Tuyệt đối không đưa vào `environment:` của compose trừ đường dẫn `*_FILE`.

| Tên Secret (file trong `/run/secrets/`) | Service sử dụng | Cách nạp | Quy tắc sinh & Xoay vòng |
|---|---|---|---|
| `deepseek_api_key` | `backend`, `worker` | `pydantic-settings` (`SecretStr`) đọc từ `/run/secrets/deepseek_api_key` | Tạo trên DeepSeek Console với hạn mức chi tiêu; xoay vòng bằng cách tạo key mới → cập nhật secret → `docker compose up -d --force-recreate backend worker` → thu hồi key cũ. |
| `jwt_secret` (và `jwt_secret_prev` khi xoay vòng) | `backend` | `SecretStr`, yêu cầu ≥ 32 byte ngẫu nhiên (`openssl rand -hex 32`) | Hỗ trợ `kid` (Phase 11): thêm key mới làm khóa ký chính, giữ key cũ ở `jwt_secret_prev` để verify trong tối đa 15 phút (vòng đời access token) rồi xóa key cũ. |
| `db_password` | `postgres`, `backend`, `worker` | `POSTGRES_PASSWORD_FILE` (postgres) và `SecretStr` (backend/worker) | ≥ 24 ký tự ngẫu nhiên; xoay vòng bằng tạo role mới/đổi mật khẩu trong cửa sổ bảo trì ngắn hoặc dual-user migration. |
| `redis_password` | `redis`, `backend`, `worker` | Nạp vào lệnh khởi chạy Redis + `SecretStr` phía Python | ≥ 32 ký tự ngẫu nhiên; hỗ trợ Redis ACL để thêm mật khẩu mới trước khi bỏ mật khẩu cũ. |
| `rustfs_root_user`, `rustfs_root_password` | `rustfs`, script init (chạy 1 lần) | Chỉ dùng cho dịch vụ `rustfs` và script khởi tạo bucket/IAM | **Không bao giờ** cấp cho `backend` hoặc `worker`. |
| `rustfs_app_access_key`, `rustfs_app_secret_key` | `backend`, `worker` | `SecretStr` đọc từ `/run/secrets/` | Tài khoản dịch vụ quyền tối thiểu (chỉ `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`, `s3:HeadObject` trên bucket `uploads/*`). Xoay vòng bằng tạo cặp khóa mới trên RustFS → cập nhật secret → vô hiệu hóa khóa cũ. |

---

## 9. Rủi ro & Giới hạn đã biết

1. **DeepSeek API chỉ xử lý văn bản (không nhận ảnh/tệp nhị phân)**:
   - Mọi phân tích pixel (ELA, nhiễu, copy-move, phổ tần số, EXIF/C2PA) phải thực hiện hoàn toàn cục bộ trong `worker`. DeepSeek chỉ nhận JSON tín hiệu đo đạc và đoạn văn bản trích xuất đã bọc chống prompt injection để hỗ trợ đánh giá ngữ nghĩa và sinh giải thích dễ hiểu.
2. **Độ chính xác có giới hạn của mọi bộ phát hiện AI/chỉnh sửa**:
   - **Ảnh**: Ảnh gửi qua mạng xã hội (Facebook, Zalo, Messenger) bị nén lại mạnh và bị xóa EXIF → làm giảm mạnh độ tin cậy của ELA, double JPEG và metadata (dễ gây âm tính giả hoặc dương tính giả). Ảnh chụp màn hình hoặc xuất lại từ công cụ thiết kế cũng thiếu EXIF camera.
   - **Văn bản**: Văn bản ngắn (< 150 từ), văn bản hành chính/khuôn mẫu, văn bản dịch máy hoặc văn bản do người không phải bản ngữ viết dễ bị nhận nhầm là AI (dương tính giả). Văn bản AI đã được người viết chỉnh sửa lại dễ bị bỏ sót (âm tính giả).
   - **Biện pháp sản phẩm**: Luôn hạ `confidence` khi tín hiệu yếu/mâu thuẫn và bắt buộc hiển thị cảnh báo *"ước lượng, không phải bằng chứng pháp lý"*.
3. **Độ trưởng thành của RustFS**:
   - RustFS là hệ thống lưu trữ S3-compatible mã nguồn mở tương đối mới (`1.0.5`). Một số tính năng S3 nâng cao (như presigned POST policy `content-length-range` hoặc bucket lifecycle tự động) cần kiểm chứng thực tế bằng test tích hợp ở Phase 4; nếu presigned POST policy chưa tương thích hoàn toàn, fallback sang presigned PUT có ký cứng `Content-Length` + kiểm tra hậu kiểm bằng `HEAD` ở bước `/complete` và job dọn rác định kỳ bằng `arq` cron.
4. **Hiệu năng & Chi phí DeepSeek**:
   - Phụ thuộc vào độ trễ mạng và rate limit (429) của DeepSeek API. Giảm thiểu bằng cache theo `(sha256_nội_dung, algorithm_version)`, ngân sách token theo user/ngày, circuit breaker và báo cáo giải thích dự phòng dạng mẫu khi DeepSeek gián đoạn.

---

## 10. Chính sách nâng cấp Dependency

- **Khóa phiên bản đầy đủ**: Sử dụng lockfile (`uv.lock` / `requirements.lock` cho backend, `package-lock.json` cho frontend) và ghim Docker image theo `tag@sha256:<digest>` từ Phase 1.
- **Quét tự động liên tục**: Chạy `pip-audit`, `npm audit` và `trivy` trong mọi quy trình `make release-check` và CI định kỳ hằng tuần.
- **SLA vá bảo mật**:
  - CVE mức **Critical / High**: đánh giá và nâng cấp trong vòng **24–72 giờ**.
  - CVE mức **Medium**: gộp vào đợt bảo trì trong vòng **14 ngày**.
  - Cập nhật minor/patch định kỳ: **hằng tháng**, chạy đủ `make lint && make test` trước khi merge.
- **Kiểm soát thay đổi**: Mọi lần thêm mới hoặc nâng cấp major dependency phải cập nhật lại bảng trong `docs/tech-stack.md` kèm phân tích rủi ro nếu thư viện đó chạm tới tệp không tin cậy hoặc đường dẫn xác thực.

---

## 11. Quyết định cần người dùng xác nhận (nếu muốn điều chỉnh trước Phase 1)

Các lựa chọn dưới đây đã có **giá trị mặc định an toàn** trong tài liệu; chỉ cần xác nhận nếu bạn muốn đổi hướng:

1. **Client gọi DeepSeek**: Đang chọn **`httpx` trực tiếp** (gọn, kiểm soát tuyệt đối retry/stream/redaction). Bạn có muốn giữ `httpx` hay muốn dùng `openai` Python SDK trỏ `base_url` về DeepSeek?
2. **OCR (`pytesseract`)**: Đang để **tùy chọn (bật qua cờ cấu hình `ENABLE_OCR=false` mặc định ở Phase 5, có thể bật `true` khi cần)** vì thêm gói `tesseract-ocr` + bộ ngôn ngữ `vie`/`eng` làm tăng kích thước image `worker` thêm ~150–200 MB. Bạn muốn bật sẵn hay giữ tùy chọn?
3. **ClamAV**: Đang để **tùy chọn qua Docker Compose profile `av` (mặc định tắt ở dev)** vì cần ~1.5 GB RAM. Bạn có đồng ý giữ mặc định tắt ở dev và mở rộng được ở prod?
4. **Mạng `egress` tách biệt cho `backend`/`worker`**: Vì `_context.md` và Phase 1 nói `internal: true` cho mạng nội bộ, nhưng `backend` và `worker` bắt buộc phải gọi ra `https://api.deepseek.com`, tài liệu đề xuất thêm mạng `egress` (không publish port) chỉ cho `backend` và `worker`, trong khi `postgres`, `redis`, `rustfs`, `frontend` nằm hoàn toàn trong `internal: true`. Bạn xác nhận phương án này?
5. **Phiên bản TypeScript & PyMuPDF**: Các công cụ tìm kiếm ghi nhận `typescript@7.0.2` (TSGo) và `pymupdf@2.1`; ở Phase 1/10 khi cài thực tế, nếu plugin ESLint hoặc wheel Python 3.12 gặp bất tương thích với major mới nhất, cho phép ghim về nhánh ổn định tương thích kế cận (`typescript@5.9.x`, `pymupdf@1.26.x`) và cập nhật lại bảng phiên bản trong tài liệu này.
