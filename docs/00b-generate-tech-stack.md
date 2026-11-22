# PROMPT 0b — Tạo `docs/tech-stack.md`

Đọc `docs/prompts/_context.md` và `AGENTS.md`. Tạo `docs/tech-stack.md` (tiếng Việt) mô tả **đầy đủ công nghệ, phiên bản ghim cụ thể và lý do chọn**. Kiểm tra phiên bản mới nhất còn được hỗ trợ trước khi ghim.

## Cấu trúc bắt buộc
1. **Bảng tổng quan** (Lớp | Công nghệ | Phiên bản | Lý do | Phương án thay thế bị loại).
2. **Backend**: FastAPI, Pydantic v2 + pydantic-settings, SQLAlchemy 2.0 async + asyncpg, Alembic, argon2-cffi, PyJWT (hoặc authlib), aioboto3/boto3, httpx hoặc openai SDK trỏ về DeepSeek, arq + redis, slowapi hoặc limiter tự viết với Redis, structlog.
3. **Phân tích nội dung**: Pillow, numpy, scipy, opencv-python-headless, piexif/exifread, pytesseract (OCR) hoặc phương án khác, pypdf/pdfplumber/PyMuPDF, python-docx, python-magic (kiểm tra magic bytes), defusedxml, c2pa-python (nếu khả thi), ClamAV (tuỳ chọn, ghi rõ).
   - Với mỗi thư viện: giải thích rủi ro bảo mật khi parse file không tin cậy và cách giảm thiểu (sandbox, giới hạn tài nguyên, timeout).
4. **Frontend**: React 18+, TypeScript, Vite, React Router, TanStack Query, Tailwind, Zod, thư viện biểu đồ (gauge/radial), thư viện SSE client (EventSource hoặc fetch-event-source, giải thích vì sao cần fetch-based để gửi header Authorization), Vitest + Testing Library + Playwright.
5. **Hạ tầng**: Docker Compose v2, Nginx (image chính thức), PostgreSQL 16, Redis 7, RustFS (ghim tag/digest), mkcert/self-signed cho dev.
6. **Chất lượng**: pytest, pytest-asyncio, pytest-cov, hypothesis, httpx.AsyncClient, testcontainers, ruff, mypy, bandit, pip-audit, npm audit, trivy (quét image), gitleaks (quét secret), pre-commit.
7. **Sơ đồ service** trong Docker Compose: tên, image, mạng (`edge`, `internal`), port publish (chỉ nginx), volume, healthcheck, user non-root, secrets.
8. **Quản lý bí mật**: bảng liệt kê từng secret (tên, ai dùng, nạp bằng cách nào, cách xoay vòng).
9. **Rủi ro & giới hạn đã biết** (đặc biệt: DeepSeek không nhận ảnh; độ chính xác của bộ phát hiện).
10. **Chính sách nâng cấp dependency**.

Không viết code. Kết thúc bằng danh sách "Quyết định cần tôi xác nhận" nếu có điểm mơ hồ.
