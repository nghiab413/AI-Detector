# Kiến trúc Công nghệ & Phiên bản Ghim — AIDetector v2 (`docs/tech-stack.md`)

Tài liệu này chốt toàn bộ công nghệ, phiên bản ghim (tương thích Python 3.12 và Node 22 trên nền tảng v1 đã kiểm chứng + mở rộng cho v2), lý do lựa chọn, phân tích rủi ro bảo mật khi xử lý tệp không tin cậy / kết nối ngoài và quy ước hạ tầng cho dự án **AIDetector v2**.

> **Lưu ý về lockfile**: Phiên bản trong tài liệu này là phiên bản mục tiêu ghim tường minh trong `pyproject.toml`/`uv.lock` (hoặc `requirements.lock`), `package-lock.json` và Docker image `tag@sha256:<digest>`. Mọi thay đổi/bổ sung dependency ở các phase v2 bắt buộc cập nhật tài liệu này trước khi cài đặt.

---

## 1. Bảng tổng quan công nghệ (v1 + mở rộng v2)

| Lớp | Công nghệ | Phiên bản ghim | Lý do chọn | Phương án thay thế bị loại |
|---|---|---|---|---|
| Ngôn ngữ Backend | Python | `3.12.x` (`python:3.12-slim`) | Kế thừa v1; hệ sinh thái FastAPI, Pillow/NumPy/SciPy, ReportLab, OpenPyXL ổn định, LTS tới 10/2028 | Node/Go (đòi hỏi viết lại toàn bộ backend & forensics v1) |
| Web API | FastAPI + Uvicorn | `fastapi==0.115.12` (nhánh `>=0.115,<1.0`), `uvicorn[standard]==0.34.0` | Async gốc, Pydantic v2, OpenAPI, SSE stream (`/chat`, `/events/stream`) | Django REST, Flask |
| Validation & Config | Pydantic v2 + pydantic-settings | `pydantic[email]==2.11.3`, `pydantic-settings==2.8.1` | Validate nhanh (`extra="forbid"`), `SecretStr`, đọc Docker secrets từ `/run/secrets` | Marshmallow, `os.environ` thủ công |
| ORM & Migration | SQLAlchemy 2.0 async + asyncpg + Alembic | `sqlalchemy[asyncio]==2.0.40`, `asyncpg==0.30.0`, `alembic==1.15.2` | SQLAlchemy 2.0 async nhất quán trong tầng `repositories/`; Alembic quản lý migration sạch | Tortoise ORM |
| Cơ sở dữ liệu | PostgreSQL + **`pg_trgm`** *(v2)* | `postgres:16-alpine` (extension `pg_trgm` tích hợp sẵn trong contrib) | ACID, JSONB, partial unique index, tìm kiếm mờ/ứng viên similarity (`GIN gin_trgm_ops`) mà không cần thêm Elasticsearch | Elasticsearch/OpenSearch (tăng RAM & bề mặt vận hành không cần thiết ở quy mô v2) |
| Hàng đợi, Cache & Pub/Sub | Redis + arq (2 hàng đợi: `analysis`, `default`) *(v2)* | `redis:7-alpine`, `arq==0.26.3`, `redis==5.2.1` | Dùng chung Redis cho rate-limit, 2 hàng đợi arq độc lập và Redis Pub/Sub đẩy sự kiện realtime ra SSE | Celery/RabbitMQ (nặng, tách event loop) |
| Object Storage | RustFS + aioboto3 | `rustfs/rustfs:1.0.5` (ghim digest), `aioboto3==14.1.0` | S3-compatible private bucket, presigned PUT/GET qua Nginx `/storage/` | MinIO, lưu cục bộ |
| LLM Client | DeepSeek API qua `httpx` | `httpx==0.28.1` | Kiểm soát tuyệt đối timeout, retry, circuit breaker, SSE abort, header redaction | `openai` SDK |
| Xác thực & OAuth *(v2)* | `argon2-cffi` + `PyJWT[crypto]` + `cryptography` + **`httpx` thuần** *(hoặc `authlib==1.5.2` — xem Mục 11)* | `argon2-cffi==23.1.0`, `PyJWT==2.10.1`, `cryptography==44.0.2`, `httpx==0.28.1` | Argon2id chuẩn OWASP; `PyJWT[crypto]` + `cryptography` verify chữ ký JWKS RS256 của Google ID Token; `httpx` thuần kiểm soát chặt PKCE, `state`, `nonce`, Facebook `appsecret_proof` và timeout mà ít dependency hơn | `python-jose` (CVE/ít bảo trì), `social-auth` (nặng, cấu hình ẩn) |
| Email & Dev SMTP *(v2)* | `aiosmtplib` + `jinja2` + **Mailpit** | `aiosmtplib==4.0.1`, `jinja2==3.1.6`, `axllent/mailpit:v1.24` | Async SMTP thuần, template HTML có autoescape chống XSS email; Mailpit nhẹ (<30 MB RAM), có API REST giúp test tích hợp đọc email reset/invite/verify tự động | `smtplib` đồng bộ (chặn event loop), Mailhog (ngừng bảo trì) |
| Xuất báo cáo PDF/QR & Excel *(v2)* | `qrcode[pil]` + **`reportlab`** *(hoặc `weasyprint` — xem Mục 11)* + `openpyxl` | `qrcode[pil]==8.2`, `reportlab==4.4.0`, `openpyxl==3.1.5` | `reportlab` tạo PDF thuần Python (hỗ trợ font TTF tiếng Việt DejaVu/Inter), **không có rủi ro SSRF/XSS HTML-to-PDF** như WeasyPrint/Chromium; `qrcode` tạo QR xác thực HMAC; `openpyxl` xuất XLSX chuẩn | `weasyprint` (kéo Cairo/Pango, có bề mặt SSRF nếu render HTML không sạch), `headless Chromium` (nặng RAM) |
| Tương đồng / Đạo văn *(v2)* | **Custom Winnowing + k-shingle** *(hoặc `datasketch==1.6.5` — xem Mục 11)* + `imagehash` + `pg_trgm` | `imagehash==4.3.2` (+ Python stdlib `unicodedata`, `hashlib`, `re`), PostgreSQL `pg_trgm` | Tự cài đặt 5-word k-shingle + winnowing cho phép ánh xạ chính xác vị trí ký tự/đoạn tiếng Việt Unicode NFC (`exact span alignment`), kết quả tất định 100%, không kéo dependency nặng; `imagehash` tính pHash/dHash cho ảnh | `datasketch` MinHash thuần (không lưu vị trí token trực tiếp, cần bước hậu xử lý vẫn phải tự viết) |
| Kiểm soát kiến trúc *(v2)* | **`import-linter`** | `import-linter==2.3` | Cưỡng chế cứng kiến trúc 4 tầng (`routes → controllers → services → repositories`) ngay trong `make lint` và CI | Review thủ công (dễ trôi kiến trúc sau vài phase) |
| Frontend Core | React + TypeScript + Vite | `react@19.1.0`, `typescript@5.8.2`, `vite@6.2.2` | Đã kiểm chứng ở v1; static bundle sạch qua Nginx, tương thích chặt với `typescript-eslint@8.x` | Next.js (không cần SSR) |
| UI, Form, Calendar & State FE *(v2)* | Tailwind CSS v4 + TanStack Query + React Router + Zod + **`react-hook-form`** + **`@dnd-kit/core`** *(hoặc FullCalendar — xem Mục 11)* + self-hosted **Inter** | `tailwindcss@4.1.x`, `@tanstack/react-query@5.72.x`, `react-router-dom@7.4.x`, `zod@4.6.7`, `react-hook-form@7.55.0`, `@hookform/resolvers@5.0.1`, `@dnd-kit/core@6.3.1`, `@dnd-kit/utilities@3.2.2`, `lucide-react@0.487.x` | `react-hook-form` + Zod giảm re-render ở form phức tạp (Campaign/Review/Admin); tự dựng Calendar với `@dnd-kit/core` nhẹ, khớp 100% token Stitch & CSP không inline style, dễ kiểm soát keyboard a11y; font Inter tự host tại `/fonts/` | FullCalendar (bundle lớn, hay chèn inline `<style>` va chạm CSP chặt), Google Fonts CDN (vi phạm CSP/offline) |
| Reverse Proxy | Nginx | `nginx:stable-alpine` | TLS 1.2/1.3, security headers, CSP chặt, rate limit, `/storage/`, tắt buffering cho mọi luồng SSE | Traefik/Caddy |
| Logging | `structlog` | `structlog==25.2.0` | JSON có cấu trúc, gắn `request_id`/`user_id`/`workspace_id`, processor che bí mật | `logging` tự do |

---

## 2. Chi tiết các thư viện bổ sung cho v2 & Phân tích rủi ro bảo mật

| Thư viện / Thành phần | Phiên bản ghim | Mục đích trong v2 | Rủi ro bảo mật tiềm ẩn | Biện pháp giảm thiểu bắt buộc |
|---|---|---|---|---|
| `import-linter` | `2.3` | Kiểm tra hợp đồng import 4 tầng (`routes → controllers → services → repositories`), cấm `services` import `fastapi`, cấm `routes` import `sqlalchemy`/`forensics`/`similarity` | Chỉ chạy ở dev/CI (không vào runtime image) | Đưa vào `[project.optional-dependencies] dev`; chạy bắt buộc trong `make lint` cùng AST contract test. |
| `aiosmtplib` + `jinja2` | `4.0.1` / `3.1.6` | Gửi email xác minh, đặt lại mật khẩu, lời mời workspace, thông báo review/kháng cáo và digest qua worker `default` | **Email Header Injection** (CRLF `\r\n` trong `To`/`Subject`); **HTML XSS/Phishing** trong email template; **SSTI** nếu biên dịch template từ chuỗi người dùng; lộ thông tin SMTP | Luôn validate địa chỉ nhận bằng Pydantic `EmailStr` và loại bỏ `\r`/`\n` ở Subject; bật `Environment(autoescape=select_autoescape(["html", "xml"]))`; **không bao giờ** dựng template từ dữ liệu người dùng; bật STARTTLS/TLS khi gửi SMTP thật; mật khẩu SMTP lưu qua `SecretStr`/Docker secret. |
| `axllent/mailpit` | `v1.24` | SMTP trap & Web UI cho môi trường dev/test | Chỉ dùng dev; nếu vô tình lộ ra internet ở prod sẽ lộ token reset mật khẩu & lời mời | Chỉ khởi chạy qua `docker-compose.yml` (dev) / profile `dev` và `docker-compose.test.yml`; không chạy ở prod; không publish qua Nginx; nếu mở UI cục bộ chỉ bind `127.0.0.1:8025` (hoặc truy cập nội bộ trong test). |
| OAuth Client (`httpx` + `PyJWT[crypto]` + `cryptography`) *(hoặc `authlib==1.5.2`)* | `httpx==0.28.1`, `PyJWT==2.10.1`, `cryptography==44.0.2` | Đăng nhập Google OIDC & Facebook Graph API | **CSRF OAuth** (thiếu `state`); **Code interception** (thiếu PKCE); **Account Takeover** qua tự động gộp tài khoản theo email chưa xác minh; **Open Redirect** qua `redirect_uri`; **ID Token spoofing** (không kiểm tra `aud`/`iss`/`nonce`/JWKS) | Bắt buộc PKCE `S256` + `state` ngẫu nhiên lưu Redis TTL 10 phút + `nonce` cho Google; whitelist cứng `redirect_uri`; verify chữ ký Google ID Token bằng JWKS cache có TTL + `algorithms=["RS256"]`; gọi Facebook kèm `appsecret_proof = HMAC-SHA256(access_token, app_secret)`; **cấm auto-link** nếu email chưa xác minh (đặc biệt Facebook). |
| `reportlab` + `qrcode[pil]` | `4.4.0` / `8.2` | Sinh báo cáo PDF tiếng Việt (nhúng font TTF cục bộ), mã QR trỏ `/verify/{code}` có chữ ký HMAC + hash SHA-256 trong worker `default` | **XML/Markup injection** trong `Paragraph` của ReportLab (thẻ `<para>`, `<font>`, `<img>` có thể đọc file cục bộ hoặc gây DoS nếu không escape dữ liệu user/LLM); DoS bảng siêu lớn gây OOM | Escape mọi chuỗi người dùng/LLM qua `xml.sax.saxutils.escape` trước khi đưa vào `Paragraph`; chỉ chạy trong container `worker` có giới hạn RAM & `job_timeout`; giới hạn số trang PDF tối đa (vd 50 trang); font TTF đóng gói sẵn trong image (không tải từ mạng). |
| `openpyxl` | `3.1.5` | Xuất bảng tổng hợp nộp bài/điểm phân tích ra `.xlsx` (bên cạnh `.csv` UTF-8 BOM) | **CSV/Excel Formula Injection (DDE/CSV Injection)**: tên tài liệu/ghi chú bắt đầu bằng `=`, `+`, `-`, `@`, `\t`, `\r` bị Excel thực thi công thức khi người kiểm duyệt mở file; DoS file lớn | Áp dụng hàm `sanitize_spreadsheet_cell()` cho **mọi** ô văn bản ở cả CSV và XLSX (thêm tiền tố `'` nếu ký tự đầu thuộc `=`, `+`, `-`, `@`, `\t`, `\r`); giới hạn tối đa 10.000 dòng/lần xuất; chạy async trong worker `default`. |
| `imagehash` | `4.3.2` | Tính perceptual hash (`phash`, `dhash`) 64-bit để so khớp ảnh trùng lặp/tương đồng gần trong `app/similarity/` | Phụ thuộc Pillow; ảnh kích thước cực lớn gây OOM nếu không kiểm soát trước | Luôn chạy sau bước chuẩn hóa ảnh của `worker` (`Image.MAX_IMAGE_PIXELS = 25_000_000`, đã decode an toàn và giới hạn cạnh ảnh). |
| **Custom Winnowing + `pg_trgm`** *(hoặc `datasketch==1.6.5`)* | Python 3.12 stdlib + PostgreSQL 16 `pg_trgm` | Tách shingle 5 từ trên văn bản chuẩn hóa Unicode NFC, chọn dấu vân tay bằng winnowing (cửa sổ `w`), lưu chỉ mục đảo `document_fingerprints` và lọc ứng viên nhanh bằng `pg_trgm` | **ReDoS** nếu dùng regex backtracking trên văn bản dị dạng; nổ kích thước bảng `document_fingerprints` với tài liệu siêu dài; rò rỉ dữ liệu liên workspace | Chỉ dùng regex tuyến tính đơn giản (`\w+` không lượng từ lồng nhau); giới hạn cứng văn bản đầu vào ≤ 500.000 ký tự và tối đa 50.000 fingerprint/tài liệu; mọi truy vấn ứng viên trong `repositories/` bắt buộc lọc `workspace_id` (liên workspace chỉ khi cả 2 bật opt-in và ẩn nội dung nguồn). |
| `react-hook-form` + `@hookform/resolvers` | `7.55.0` / `5.0.1` | Quản lý form có schema Zod (Campaign, Workspace, Review, Appeal, Admin Settings, Profile) | Không mở bề mặt tấn công mạng; lưu ý không log giá trị mật khẩu ra console | Validation kép: FE bằng Zod + BE bằng Pydantic `extra="forbid"`; xóa state mật khẩu ngay sau submit. |
| `@dnd-kit/core` + `@dnd-kit/utilities` | `6.3.1` / `3.2.2` | Kéo thả/thay đổi hạn campaign trên Calendar kiểu Google Calendar (Phase 5) | Thao tác UI thuần; cần đảm bảo đồng bộ optimistic concurrency với server | Mọi thay đổi kéo thả gửi `PATCH /api/v1/campaigns/{id}/schedule` kèm header `If-Match` (ETag/version); nhận `409 Conflict` thì rollback UI và nạp lại dữ liệu mới nhất; hỗ trợ đầy đủ thao tác bàn phím (KeyboardSensor). |

---

## 3. Thư viện phân tích nội dung — Cập nhật phạm vi v2 (AI-only + Similarity)

Mọi thư viện phân tích tệp **chỉ chạy trong container `worker` (queue `analysis`)**, dưới user `non-root`, `read_only` rootfs với `tmpfs` cô lập xóa ngay sau mỗi job và `job_timeout` cứng.

> **Thay đổi quan trọng so với v1**:
> - **ĐÃ GỠ BỎ** hoàn toàn trục phát hiện chỉnh sửa (`manipulation`): bỏ `img_copy_move`, `img_double_jpeg`, `img_metadata_edit`, `img_noise_inconsistency`, và `doc_tracked_changes` (vai trò chỉnh sửa).
> - `Pillow`, `numpy`, `scipy`, `opencv-python-headless` được **giữ lại** chỉ phục vụ: chuẩn hóa ảnh & strip EXIF avatar, tín hiệu AI (`img_ela` với vai trò bằng chứng sai số nén hỗ trợ ước lượng AI + ảnh ELA chuyên dụng, `img_frequency_spectrum` FFT/DCT), và tạo đầu vào an toàn cho `imagehash`.

| Thư viện | Phiên bản ghim | Mục đích (v2) | Rủi ro bảo mật khi parse tệp không tin cậy | Biện pháp giảm thiểu bắt buộc |
|---|---|---|---|---|
| `python-magic` | `0.4.27` (+ `libmagic1`) | Kiểm tra magic bytes/MIME thực của tệp | Lỗ hổng parser `libmagic` với tệp dị dạng | Chỉ đọc 8–64 KB đầu; kết hợp kiểm tra cấu trúc định dạng thực. |
| `Pillow` | `11.1.0` (nhánh `>=11,<14`) | Đọc/chuẩn hóa JPEG/PNG/WebP; strip EXIF cho avatar; nén lại JPEG cho ELA; chuẩn hóa trước `imagehash` | Decompression bomb (OOM); lỗi C decoder; WebP nhiều frame | `Image.MAX_IMAGE_PIXELS = 25_000_000`; kiểm tra width/height trước `load()`; chỉ lấy frame đầu; RAM limit + timeout. |
| `numpy` + `scipy` | `numpy==2.2.4`, `scipy==1.15.2` | Tính ma trận ELA, biến đổi FFT/DCT phổ tần số cho tín hiệu AI ảnh, thống kê văn bản (burstiness, lexical diversity) | Cấp phát mảng lớn gây OOM | Resize cạnh tối đa ≤ 2048 px sang `float32`; chặn NaN/Inf/mảng rỗng. |
| `opencv-python-headless` | `4.11.0.86` | Sinh ảnh bản đồ sai số nén ELA trực quan (colormap) phục vụ bằng chứng AI | Bề mặt C++ lớn nếu decode trực tiếp | **Không** dùng `cv2.imdecode` trên tệp gốc; luôn decode qua Pillow trước rồi truyền mảng RGB sang OpenCV. |
| `piexif` + `exifread` | `piexif==1.1.3`, `exifread==3.0.0` | Trích xuất **cây EXIF/XMP có cấu trúc đầy đủ** (thiết bị, ống kính, thời gian, phần mềm, dấu hiệu generator AI) | Vòng lặp IFD vô hạn, chuỗi siêu dài, ký tự điều khiển/RTLO | Cắt chuỗi tối đa 512 ký tự/tag, giới hạn số tag, lọc ký tự điều khiển, timeout cứng; che GPS/serial với `author`, hiển thị cho `reviewer`. |
| `c2pa-python` *(tùy chọn)* | `0.39.0` | Đọc Content Credentials (C2PA manifest) xác nhận nguồn gốc máy ảnh hoặc công cụ AI | Native parser JUMBF phức tạp | Đóng gói adapter độc lập, fallback `status="n/a"`/`"error"`, phân biệt rõ `verified` vs `unverified`. |
| `PyMuPDF` + `pypdf` | `pymupdf==1.25.5`, `pypdf==5.4.0` | Trích văn bản theo trang, metadata tác giả/phần mềm, cấu trúc font/layout, ảnh nhúng (đưa qua pipeline AI); phát hiện cấu trúc nguy hiểm (`/JavaScript`, `/Launch`, `/EmbeddedFile`) | Object stream bomb, đệ quy sâu, JS/Launch, polyglot | Không bao giờ thực thi JS/action; chặn `/JavaScript`, `/JS`, `/Launch`, `/EmbeddedFile`; giới hạn ≤ 100 trang, ≤ 500.000 ký tự, ≤ 20 ảnh nhúng; timeout theo trang. |
| `python-docx` + `defusedxml` | `python-docx==1.1.2`, `defusedxml==0.7.1` | Trích đoạn văn, metadata core/app, cấu trúc style, ảnh nhúng (không dùng tracked changes làm điểm chỉnh sửa) | Zip bomb, path traversal `../`, XXE/Billion Laughs, macro `vbaProject.bin`, OLE/external links | Validator kiểm tra ZIP trước (`≤ 500` entry, `≤ 50 MB` giải nén, tỉ lệ `≤ 100:1`, chặn `..`, chặn macro/OLE/`TargetMode="External"`); mọi parse XML dùng `defusedxml`. |
| `imagehash` *(v2)* | `4.3.2` | Tính pHash/dHash cho kiểm tra ảnh trùng lặp/tương đồng | Phụ thuộc Pillow | Chỉ chạy trên ảnh đã qua Pillow validator/normalizer. |
| `langdetect` | `1.0.9` | Nhận diện ngôn ngữ (`vi`/`en`) cho tín hiệu AI văn bản | Không tất định nếu thiếu seed | Cố định `DetectorFactory.seed = 0`; tối thiểu 50 ký tự. |
| `pytesseract` / **ClamAV** *(tùy chọn, mặc định TẮT dev)* | `0.3.13` / `clamav/clamav:stable` | OCR tùy chọn (`ENABLE_OCR=false`); quét malware profile `av` | Subprocess timeout / RAM lớn | Bật qua cấu hình/profile riêng, timeout 15s, không truyền tên tệp client. |

---

## 4. Chi tiết lớp Frontend (v2 — Tích hợp Google Stitch)

| Thành phần | Thư viện & Phiên bản | Lý do & Yêu cầu bảo mật |
|---|---|---|
| Core & Build | `react@19.1.0`, `react-dom@19.1.0`, `vite@6.2.2`, `typescript@5.8.2` | Static SPA phục vụ qua Nginx; `strict: true`; không runtime Node ở prod; tuân thủ CSP không `'unsafe-inline'`. |
| Routing, Data & Form | `react-router-dom@7.4.x`, `@tanstack/react-query@5.72.x`, `zod@4.6.7`, `react-hook-form@7.55.0`, `@hookform/resolvers@5.0.1` | Route guard theo RBAC & workspace; TanStack Query quản lý cache + invalidation theo SSE; Zod validate mọi payload API. |
| Styling, Font & Icon | `tailwindcss@4.1.x`, `@tailwindcss/vite@4.1.x`, `lucide-react@0.487.x`, **Inter self-hosted** (`/fonts/`) | Chuyển token từ Stitch (`Prompts/00-design-system.md`) vào `@theme` trong `src/styles/tokens.css`. **Cấm** Tailwind CDN và Google Fonts `<link>` để đáp ứng CSP chặt và chạy offline/intranet. |
| Đa ngôn ngữ (i18n) *(v2.1)* | `i18next@25.x`, `react-i18next@15.x` | File dịch JSON tự host (`src/i18n/locales/{vi,en}/*.json`), nạp đồng bộ/lazy theo namespace, không tải bản dịch từ CDN ngoài; escape giá trị nội suy chống XSS; whitelist locale `vi` \| `en`. |
| Calendar & Drag-Drop *(v2)* | `@dnd-kit/core@6.3.1`, `@dnd-kit/utilities@3.2.2` | Dựng Calendar (Month/Week/Day/Agenda + mini-calendar) khớp 100% thiết kế Stitch, hỗ trợ kéo thả/đổi hạn có optimistic lock (`If-Match`) và truy cập bàn phím WCAG AA. |
| Biểu đồ & Gauge | Component SVG Radial Gauge + Recharts (`2.15.x`) | Chỉ hiển thị gauge **% AI** và thẻ **% Tương đồng** tách biệt (không còn gauge chỉnh sửa); có nhãn chữ + icon + `role="meter"`. |
| SSE Client | `fetch` + `AbortController` + `eventsource-parser@3.0.1` | Dùng cho cả Chatbot SSE (`POST`) và Realtime Job/Notification stream (`GET /api/v1/events/stream`) với header `Authorization: Bearer` (tuyệt đối không đặt token trên query string) + `Last-Event-ID`. |
| Render Markdown | `react-markdown@10.1.0`, `rehype-sanitize@6.0.0` | Không `rehype-raw`, không `dangerouslySetInnerHTML`, lọc sạch `javascript:`/`data:`. |
| Kiểm thử FE | `vitest@3.0.9`, `@testing-library/react@16.3.0`, `@playwright/test@1.51.1`, `@axe-core/playwright@4.10.1` | Unit/component tests (RBAC UI, Calendar, Hotkeys, Markdown XSS, Share/Review), E2E 7 hành trình v2, Axe WCAG AA. |

---

## 5. Công cụ Chất lượng & Bảo mật (QA / DevSecOps)

| Nhóm | Công cụ | Phiên bản ghim | Mục đích |
|---|---|---|---|
| Test Backend | `pytest==8.3.5`, `pytest-asyncio==0.25.3`, `pytest-cov==6.0.0`, `hypothesis==6.130.0` | Ghim trong lockfile | Unit, integration (PostgreSQL thật), fuzz validator/parser, coverage ≥ 85% tổng, ≥ 95% auth/policy/storage/webhook. |
| Lint, Type & Architecture BE | `ruff==0.11.2`, `mypy==1.15.0`, **`import-linter==2.3`** | Ghim trong lockfile | Format, lint (`S` security rules), `mypy --strict`, kiểm tra cứng kiến trúc 4 tầng & route-permission scanner. |
| Lint & Type FE | `eslint@9.22.x`, `typescript-eslint@8.26.x`, `tsc --noEmit` | Ghim trong `package-lock.json` | Kiểm tra cú pháp, React hooks, strict TS, kiểm tra không rò secret/CDN trong bundle (`check:bundle`). |
| SAST, Dependency & Secret | `bandit==1.8.3`, `pip-audit`, `npm audit`, `trivy`, `gitleaks` (v8.x), `pre-commit` | Ghim trong CI & `.pre-commit-config.yaml` | Quét lỗ hổng mã nguồn, CVE dependency/image, chặn rò secret từ máy dev & Git history. |

---

## 6. Sơ đồ Service trong Docker Compose (v2)

Ba mạng cô lập:
- `edge`: chỉ `nginx` publish port `80` và `443`.
- `internal` (`internal: true`): `nginx`, `frontend`, `backend`, `worker-analysis`, `worker-default`, `postgres`, `redis`, `rustfs`, `mailpit` (dev) — không ra internet.
- `egress` (bridge thường, không publish port): chỉ gắn cho `backend` (DeepSeek API, Google/Facebook OAuth) và `worker-analysis` (DeepSeek API) & `worker-default` (Webhooks HTTPS đã lọc SSRF, SMTP prod).

| Service | Image | Mạng | Port Publish | Volume / Rootfs | User | Secrets được nạp | Tài nguyên (dev/base) |
|---|---|---|---|---|---|---|---|
| `nginx` | `nginx:stable-alpine` | `edge`, `internal` | `80:80`, `443:443` | `./nginx/nginx.conf:ro`, `./nginx/certs:ro` | non-root (`101:101`) | Không | `0.5 CPU`, `128 MB` |
| `frontend` | `node:22-alpine` → `nginxinc/nginx-unprivileged:stable-alpine` | `internal` | **Không** | `read_only: true`, tmpfs `/tmp` | `101:101` | **Không** | `0.25 CPU`, `64 MB` |
| `backend` | `python:3.12-slim` (multi-stage) | `internal`, `egress` | **Không** | `read_only: true`, tmpfs `/tmp` | `appuser (1000)` | `db_password`, `redis_password`, `jwt_secret`, `rustfs_app_*`, `deepseek_api_key`, `oauth_*`, `pdf_qr_hmac_secret` | `1.0 CPU`, `512 MB` |
| `worker-analysis` *(v2)* | Chung image backend (`arq ...AnalysisWorkerSettings`, queue `analysis`) | `internal`, `egress` | **Không** | `read_only: true`, tmpfs `/tmp/aidetector-work` (`256 MB`, `noexec,nosuid,nodev`) | `appuser (1000)` | `db_password`, `redis_password`, `rustfs_app_*`, `deepseek_api_key` | `2.0 CPU`, `1536 MB`, `pids_limit: 128` |
| `worker-default` *(v2)* | Chung image backend (`arq ...DefaultWorkerSettings`, queue `default`) | `internal`, `egress` | **Không** | `read_only: true`, tmpfs `/tmp/aidetector-export` (`128 MB`, `noexec,nosuid,nodev`) | `appuser (1000)` | `db_password`, `redis_password`, `rustfs_app_*`, `smtp_password`, `pdf_qr_hmac_secret`, `webhook_secret_key` | `1.0 CPU`, `512 MB`, `pids_limit: 64` |
| `postgres` | `postgres:16-alpine` (kèm extension `pg_trgm`) | `internal` | **Không** | `pg_data:/var/lib/postgresql/data` | `postgres` | `db_password` | `1.0 CPU`, `512 MB` |
| `redis` | `redis:7-alpine` | `internal` | **Không** | `redis_data:/data` | `redis` | `redis_password` | `0.5 CPU`, `256 MB` |
| `rustfs` | `rustfs/rustfs:1.0.5` | `internal` | **Không** | `rustfs_data:/data` | non-root | `rustfs_root_*` | `1.0 CPU`, `512 MB` |
| `mailpit` *(dev/test only — v2)* | `axllent/mailpit:v1.24` | `internal` | `127.0.0.1:8025:8025` *(chỉ dev loopback, không có ở prod)* | Không | non-root | Không | `0.25 CPU`, `64 MB` |

Tất cả container bật `security_opt: ["no-new-privileges:true"]`, `cap_drop: ["ALL"]`, `restart: unless-stopped`.

---

## 7. Quản lý Bí mật (Secrets Management — v2)

Mọi secret dev nằm trong `./secrets/` (gitignored, dockerignored), mount vào `/run/secrets/<tên>`.

| Tên Secret (`/run/secrets/`) | Service sử dụng | Quy tắc sinh & Xoay vòng |
|---|---|---|
| `deepseek_api_key` | `backend`, `worker-analysis` | Tạo trên DeepSeek Console có giới hạn chi tiêu; xoay vòng zero-downtime. |
| `jwt_secret` (+ `jwt_secret_prev`) | `backend` | ≥ 32 byte ngẫu nhiên (`openssl rand -hex 32`); hỗ trợ `kid` rotation (giữ key cũ ≤ 15 phút). |
| `db_password` | `postgres`, `backend`, `worker-*` | ≥ 24 ký tự ngẫu nhiên. |
| `redis_password` | `redis`, `backend`, `worker-*` | ≥ 32 ký tự ngẫu nhiên. |
| `rustfs_root_user`, `rustfs_root_password` | `rustfs`, script init | Tuyệt đối không cấp cho `backend` hoặc `worker-*`. |
| `rustfs_app_access_key`, `rustfs_app_secret_key` | `backend`, `worker-*` | Tài khoản quyền tối thiểu trên bucket `uploads/*`. |
| `oauth_google_client_secret` *(v2)* | `backend` | Từ Google Cloud Console (chỉ nạp khi bật Google OAuth); client_id có thể để env không nhạy cảm. |
| `oauth_facebook_app_secret` *(v2)* | `backend` | Từ Meta Developer Console; dùng để ký `appsecret_proof` trên mọi lệnh Graph API. |
| `smtp_password` *(v2)* | `worker-default` | Không cần với Mailpit dev; bắt buộc ở prod SMTP. |
| `pdf_qr_hmac_secret` *(v2)* | `backend`, `worker-default` | ≥ 32 byte ngẫu nhiên để ký và xác thực mã QR báo cáo PDF (`/verify/{code}`). |
| `webhook_secret_key` *(v2)* | `backend`, `worker-default` | Khóa mã hóa đối xứng (Fernet/AES-GCM) dùng để mã hóa `webhooks.signing_secret` tại nghỉ (at rest) trong DB. |

---

## 8. Rủi ro & Giới hạn đã biết (v2)

1. **DeepSeek API chỉ xử lý văn bản**: mọi tín hiệu pixel (ELA, FFT, EXIF/XMP, C2PA, pHash/dHash) chạy cục bộ trong `worker-analysis`.
2. **Độ chính xác xác suất của AI Detection & Similarity**:
   - Ảnh qua mạng xã hội mất EXIF và bị nén lại mạnh → giảm `confidence` của tín hiệu AI ảnh.
   - Văn bản ngắn (< 150 từ), văn bản mẫu hành chính, hoặc trích dẫn pháp luật/thơ ca có thể tăng dương tính giả ở cả AI và Similarity → luôn hiển thị `confidence`, `limitations`, nguồn đối chiếu và cảnh báo *"ước lượng, không phải bằng chứng pháp lý"*.
3. **Hiệu năng Similarity ở quy mô lớn**: chỉ mục `document_fingerprints` + `pg_trgm` hoạt động tốt cho hàng nghìn đến vài chục nghìn tài liệu trên PostgreSQL 16; nếu mở rộng hàng triệu tài liệu cần phân vùng bảng theo `workspace_id` hoặc chuyển sang kho chỉ mục chuyên dụng.
4. **Rủi ro SSRF từ Webhooks**: luôn xác thực DNS + IP trước kết nối (resolve-and-pin) để chống DNS rebinding và cấm redirect tuyệt đối.

---

## 9. Chính sách nâng cấp Dependency

- Khóa chặt bằng lockfile (`uv.lock`/`requirements.lock`, `package-lock.json`, image `@sha256`).
- Chạy `pip-audit`, `npm audit`, `trivy` định kỳ và trong `make release-check`.
- SLA vá: Critical/High trong **24–72 giờ**, Medium trong **14 ngày**, minor/patch hằng tháng kèm `make lint && make test`.

---

## 10. Quyết định kỹ thuật mở cần người dùng xác nhận trước Phase 1

Các lựa chọn dưới đây đã có **giá trị mặc định an toàn** trong tài liệu; vui lòng xác nhận hoặc chọn phương án thay thế:

1. **Thư viện OAuth (Phase 3)**: Mặc định đề xuất **`httpx` thuần + `PyJWT[crypto]` + `cryptography`** (ít dependency, kiểm soát chặt PKCE, JWKS và Facebook `appsecret_proof`). Phương án thay thế: **`authlib==1.5.2`**.
2. **Thư viện xuất PDF (Phase 11)**: Mặc định đề xuất **`reportlab==4.4.0`** (thuần Python, nhẹ, không có rủi ro SSRF HTML-to-PDF). Phương án thay thế: **`weasyprint`** (dễ dàn trang CSS hơn nhưng kéo Cairo/Pango và cần chặn tuyệt đối URL fetcher ngoài).
3. **Thuật toán Similarity (Phase 9)**: Mặc định đề xuất **tự cài 5-word k-shingle + winnowing thuần Python + PostgreSQL `pg_trgm`** (tất định 100%, giữ chính xác offset đoạn trùng tiếng Việt). Phương án thay thế: **`datasketch==1.6.5`** (MinHash LSH).
4. **Thư viện Calendar FE (Phase 5)**: Mặc định đề xuất **tự dựng Calendar với `@dnd-kit/core`** (nhẹ, khớp 100% token Stitch & CSP không inline style). Phương án thay thế: **FullCalendar (`@fullcalendar/react`)**.
5. **Tách container Worker (Phase 1)**: Mặc định đề xuất **2 container `worker-analysis` và `worker-default`** dùng chung image backend nhưng chạy 2 hàng đợi arq riêng (`analysis` và `default`) để job nặng không bao giờ chặn email/PDF/webhook. Phương án thay thế: 1 container chạy 2 tiến trình arq con.
