# BỐI CẢNH CHUNG (đọc đầu tiên trong mọi phase)

## 1. Đề tài
Xây dựng **hệ thống phát hiện nội dung do AI tạo sinh và nhận định nội dung đã bị chỉnh sửa** trên **ảnh** và **tài liệu (PDF, Word .docx)**. Hệ thống trả về **phần trăm khả năng do AI tạo**, **giải thích lý do**, **hướng khắc phục / kiểm chứng**, và có **chatbot** giải thích thêm theo thời gian thực (SSE).

## 2. Quyết định kỹ thuật đã chốt (không tự ý đổi)
| Hạng mục | Quyết định |
|---|---|
| Backend | Python 3.12, **FastAPI**, **Pydantic v2** (mọi request/response/config đều có schema), SQLAlchemy 2.0 async, Alembic |
| Frontend | **React** + TypeScript + Vite, TanStack Query, React Router, Tailwind |
| LLM | **DeepSeek API** (tương thích OpenAI, base URL `https://api.deepseek.com`, model `deepseek-chat` / `deepseek-reasoner`). Chỉ gọi từ backend |
| Streaming | **SSE** từ backend → trình duyệt (backend stream lại từ DeepSeek) |
| DB | **PostgreSQL 16** |
| Object storage | **RustFS** (S3-compatible). Truy cập qua boto3/aioboto3 |
| Reverse proxy | **Nginx** đứng trước mọi service; chỉ Nginx publish port ra host |
| Hàng đợi | Redis + worker (arq) cho phân tích nặng; Redis cũng dùng cho rate-limit |
| Chạy | **Docker Compose** (mạng nội bộ, healthcheck, non-root user) |
| Auth | Argon2id, JWT access ngắn hạn + refresh token xoay vòng, cookie httpOnly |
| Test backend | pytest, pytest-asyncio, httpx, testcontainers hoặc compose test, hypothesis (fuzz), coverage ≥ 85% |

## 3. Sự thật kỹ thuật bắt buộc tuân thủ (tránh thiết kế sai)
1. **DeepSeek API không nhận ảnh/tệp trực tiếp** (chỉ văn bản). Vì vậy:
   - **Ảnh**: phát hiện chỉnh sửa/AI bằng *pháp y ảnh cục bộ* (EXIF/metadata, C2PA nếu có, ELA, nhiễu, copy-move, tần số, chữ ký công cụ AI trong metadata…) + OCR. DeepSeek chỉ nhận **kết quả đo đạc dạng JSON/văn bản** để giải thích, không nhận pixel.
   - **PDF/DOCX**: trích văn bản + metadata (producer, creator, ngày sửa, revision, tracked changes, font lạ, ảnh nhúng) rồi chấm điểm văn bản (đặc trưng thống kê + DeepSeek như một "giám khảo" phụ).
2. **Không có bộ phát hiện AI nào chính xác tuyệt đối.** Giao diện và API phải luôn trả `confidence`, `limitations` và nhãn "ước lượng, không phải bằng chứng pháp lý". Không bao giờ nói "chắc chắn".
3. Điểm % cuối là **điểm tổng hợp có trọng số** từ nhiều tín hiệu (mỗi tín hiệu có tên, giá trị, trọng số, giải thích), không phải một con số do LLM tự bịa.
4. Nội dung người dùng tải lên là **dữ liệu không tin cậy** → chống prompt injection khi đưa vào DeepSeek.

## 4. Yêu cầu bảo mật cốt lõi (áp dụng toàn dự án)
- **DEEPSEEK_API_KEY** chỉ tồn tại ở backend/worker, nạp qua Docker secret hoặc biến môi trường từ `.env` (không commit). Không xuất hiện trong: frontend bundle, log, response lỗi, ảnh Docker, Git history. Dùng `pydantic.SecretStr`, có bộ lọc log che bí mật.
- **JWT**: bí mật ≥ 256-bit từ secret; `iss`, `aud`, `exp`, `iat`, `jti`, `sub`, `typ`; cố định thuật toán khi verify (chặn `alg=none`); access 10–15 phút; refresh 7–30 ngày lưu **băm** trong DB, xoay vòng, phát hiện tái sử dụng (reuse detection → thu hồi cả họ token); refresh nằm trong cookie `HttpOnly; Secure; SameSite=Strict; Path=/api/auth`; access giữ trong bộ nhớ JS (không localStorage); CSRF protection cho endpoint dùng cookie.
- **Phân quyền**: mọi truy vấn dữ liệu phải lọc theo `owner_id`. Truy cập tài nguyên của người khác trả **404** (không lộ sự tồn tại).
- **RustFS**: bucket private, không public-read; object key dạng `users/{user_id}/{uuid}` do server sinh (không dùng tên file người dùng); presigned URL ngắn hạn (≤ 5 phút), gắn đúng method, content-type, content-length-range; credential riêng quyền tối thiểu; không lộ endpoint nội bộ.
- **Nginx**: TLS (self-signed cho dev), HSTS, CSP, X-Content-Type-Options, X-Frame-Options/frame-ancestors, Referrer-Policy, rate limit (`limit_req`), giới hạn `client_max_body_size`, ẩn version, chỉ proxy các path cho phép, tắt buffering cho đường SSE.
- Không log nội dung file hay PII; có chính sách xoá dữ liệu (xoá tài khoản, TTL file).

## 5. Quy ước làm việc
- Làm đúng **một phase mỗi lần**; không làm trước phần của phase sau.
- Mọi thay đổi đi kèm test. Test phải chạy được bằng một lệnh (`make test`).
- Mỗi phase kết thúc bằng: danh sách file thay đổi, lệnh chạy, kết quả test, các rủi ro còn tồn.
- Nếu yêu cầu mâu thuẫn hoặc thiếu, **hỏi lại** thay vì đoán.
