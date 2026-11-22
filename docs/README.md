# Bộ prompt xây dựng hệ thống phát hiện nội dung AI & chỉnh sửa (ảnh / PDF / Word)

## Cách dùng
1. Copy thư mục `docs/` vào gốc repo mới.
2. Mở AI coding agent (Claude Code, Codex, Cursor…) tại gốc repo.
3. Chạy lần lượt, **mỗi prompt một phiên làm việc**, kiểm tra kết quả rồi mới sang prompt kế tiếp:

| Thứ tự | File | Kết quả |
|---|---|---|
| 0a | `prompts/00a-generate-agents-md.md` | `AGENTS.md` ở gốc repo |
| 0b | `prompts/00b-generate-tech-stack.md` | `docs/tech-stack.md` |
| 0c | `prompts/00c-generate-specs.md` | `docs/specs/*.md` |
| 1 | `prompts/phase-01-scaffold-docker-nginx.md` | Khung repo, Docker Compose, Nginx |
| 2 | `prompts/phase-02-backend-core-db.md` | FastAPI core, PostgreSQL, Alembic |
| 3 | `prompts/phase-03-auth-jwt.md` | Đăng ký / đăng nhập / JWT |
| 4 | `prompts/phase-04-rustfs-presigned.md` | RustFS, presigned URL, phân quyền |
| 5 | `prompts/phase-05-upload-validation-extraction.md` | Upload, kiểm tra file, trích xuất PDF/DOCX |
| 6 | `prompts/phase-06-image-forensics.md` | Pháp y ảnh (phát hiện chỉnh sửa) |
| 7 | `prompts/phase-07-deepseek-text-scoring.md` | DeepSeek, chấm điểm văn bản & tổng hợp % |
| 8 | `prompts/phase-08-analysis-api-reports.md` | API phân tích, giải thích, hướng khắc phục |
| 9 | `prompts/phase-09-chatbot-sse.md` | Chatbot giải thích + SSE |
| 10 | `prompts/phase-10-frontend-react.md` | Giao diện React |
| 11 | `prompts/phase-11-hardening-release.md` | Rà soát bảo mật, e2e, phát hành |

`prompts/_context.md` là **bối cảnh chung**; mọi prompt đều yêu cầu agent đọc file này trước.

## Quy tắc vàng
- Mỗi phase kết thúc khi **toàn bộ test xanh** và `docker compose up` chạy được.
- Không sang phase mới nếu Definition of Done của phase trước chưa đạt.
- Không bao giờ commit `.env`, `secrets/`, khoá API.
