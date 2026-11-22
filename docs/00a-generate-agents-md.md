# PROMPT 0a — Tạo `AGENTS.md`

Đọc `docs/prompts/_context.md`. Hãy tạo file `AGENTS.md` ở **gốc repo** làm hướng dẫn cố định cho mọi AI agent làm việc trên dự án này. Viết bằng tiếng Việt, ngắn gọn, dạng mệnh lệnh, dưới 250 dòng.

## Nội dung bắt buộc
1. **Tổng quan dự án** (3–5 dòng) và sơ đồ kiến trúc dạng ASCII: Browser → Nginx → {frontend, backend} ; backend → {postgres, redis, rustfs, DeepSeek} ; worker → {postgres, redis, rustfs, DeepSeek}.
2. **Cấu trúc thư mục** mục tiêu:
   `backend/app/{api,core,db,models,schemas,services,workers,forensics}`, `backend/tests/`, `frontend/src/`, `nginx/`, `docs/`, `scripts/`, `docker-compose.yml`, `Makefile`.
3. **Lệnh chuẩn**: `make up`, `make down`, `make test`, `make lint`, `make migrate`, `make seed-dev`.
4. **Quy tắc code**: type hint đầy đủ, ruff + mypy strict (backend), ESLint + tsc strict (frontend), Pydantic cho mọi I/O, không dùng `Any` không cần thiết, hàm < 50 dòng, không logic nghiệp vụ trong router.
5. **Quy tắc bảo mật BẤT KHẢ XÂM PHẠM** (liệt kê dạng checklist, lấy từ mục 4 của `_context.md`): bí mật, JWT, phân quyền theo owner, presigned URL, Nginx, chống prompt injection, không log PII.
6. **Quy tắc test**: mỗi endpoint cần test thành công + thất bại + phân quyền + đầu vào độc hại; không mock DB cho test phân quyền; mục tiêu coverage; test không gọi DeepSeek thật (dùng fake client).
7. **Quy tắc làm việc theo phase**: đọc `docs/specs`, làm đúng phase, chạy test, báo cáo; cấm làm trước phase sau; cấm tự thêm dependency nặng mà không ghi vào `docs/tech-stack.md`.
8. **Điều CẤM**: commit secret, đặt key DeepSeek trong frontend, public bucket, dùng `localStorage` cho token, tắt kiểm tra TLS/chữ ký, `eval`/`pickle` dữ liệu người dùng, trả stacktrace cho client, tuyên bố "chắc chắn là AI".
9. **Định nghĩa Done** chung cho một phase.

Sau khi tạo, tự rà soát: file có mâu thuẫn với `_context.md` không? Liệt kê nếu có.
