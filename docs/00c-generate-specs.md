# PROMPT 0c — Tạo bộ specs trong `docs/specs/`

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md`. Tạo các file sau (tiếng Việt, rõ ràng, có thể kiểm thử được; dùng ID yêu cầu như `FR-AUTH-01`, `NFR-SEC-03`):

## 1. `docs/specs/01-product-spec.md`
- Persona, user stories, phạm vi / ngoài phạm vi.
- Luồng chính: đăng ký → đăng nhập → tải file → xem tiến trình → xem kết quả (% AI, % nghi chỉnh sửa, bằng chứng, giải thích, hướng khắc phục) → hỏi chatbot → xoá dữ liệu.
- Wireframe dạng text cho: Đăng nhập/Đăng ký, Dashboard, Upload, Kết quả (gauge %, danh sách tín hiệu, heatmap vùng nghi chỉnh sửa trên ảnh, đoạn văn bị đánh dấu trong tài liệu), Chat.
- Cách diễn giải % cho người dùng (các mức: thấp / trung bình / cao) và **nội dung cảnh báo giới hạn** bắt buộc hiển thị.
- Định dạng hỗ trợ: JPEG, PNG, WebP; PDF; DOCX. Giới hạn kích thước, số trang, kích thước ảnh.

## 2. `docs/specs/02-architecture.md`
Sơ đồ thành phần, luồng dữ liệu (upload bằng presigned URL → xác nhận → hàng đợi → worker → kết quả), sơ đồ tuần tự cho: auth/refresh, upload, phân tích, chat SSE. Ranh giới tin cậy (trust boundaries).

## 3. `docs/specs/03-data-model.md`
Bảng PostgreSQL: `users`, `refresh_tokens` (lưu băm, family_id, replaced_by, revoked_at), `files`, `analyses`, `analysis_signals`, `chat_sessions`, `chat_messages`, `audit_logs`. Cột, kiểu, ràng buộc, index, quan hệ, chính sách xoá (cascade/TTL). Mọi bảng dữ liệu người dùng có `owner_id`. Kèm Pydantic schema tương ứng (tên và trường, không cần code đầy đủ).

## 4. `docs/specs/04-api-spec.md`
Bảng endpoint dưới `/api/v1`: method, path, auth, request schema, response schema, mã lỗi, rate limit. Tối thiểu:
`POST /auth/register|login|refresh|logout`, `GET /auth/me`, `POST /files/presign-upload`, `POST /files/{id}/complete`, `GET /files`, `GET /files/{id}`, `GET /files/{id}/download-url`, `DELETE /files/{id}`, `POST /analyses`, `GET /analyses/{id}`, `GET /analyses`, `POST /chat/sessions`, `POST /chat/sessions/{id}/messages` (SSE), `GET /chat/sessions/{id}`, `DELETE /account`.
Định nghĩa **định dạng lỗi thống nhất**, định dạng sự kiện SSE (`event: token|done|error`, heartbeat), và schema `AnalysisResult` (ai_probability, manipulation_probability, confidence, verdict_level, signals[], explanation, remediation[], limitations[]).

## 5. `docs/specs/05-detection-spec.md`
- Danh sách tín hiệu cho **ảnh** (metadata/EXIF, C2PA, ELA, nhiễu/PRNU xấp xỉ, copy-move, phổ tần số, chữ ký công cụ AI, nhất quán ánh sáng nếu khả thi) và cho **văn bản/tài liệu** (perplexity xấp xỉ, burstiness, lặp cấu trúc, đa dạng từ vựng, metadata tài liệu, tracked changes, DeepSeek-judge).
- Với mỗi tín hiệu: mục đích, input, output chuẩn hoá 0–1, trọng số mặc định, giới hạn/false-positive đã biết.
- **Công thức tổng hợp** điểm, cách tính `confidence`, cách xử lý khi thiếu tín hiệu, quy tắc ánh xạ sang mức (thấp/trung bình/cao).
- **Thiết kế prompt DeepSeek**: system prompt, cấu trúc JSON đầu ra, cách bọc nội dung không tin cậy (delimiter + chỉ dẫn bỏ qua lệnh trong nội dung), giới hạn token, xử lý tài liệu dài (chia đoạn + tổng hợp).
- Nội dung hướng khắc phục (xác minh nguồn, tìm ảnh ngược, hỏi tác giả bản gốc, so sánh phiên bản…).
- Bộ dữ liệu mẫu để hiệu chỉnh/đánh giá (nêu rõ phải tự thu thập hợp pháp).

## 6. `docs/specs/06-security-spec.md`
Threat model (STRIDE) cho từng thành phần; ma trận phân quyền (vai trò × tài nguyên × hành động); chi tiết JWT/refresh/cookie/CSRF; chính sách mật khẩu; rate limit & khoá tạm thời; cấu hình Nginx header; chính sách RustFS (bucket policy, IAM, presigned URL, CORS); quản lý secret; chống upload độc hại (magic bytes, zip bomb, XXE, macro, polyglot, decompression); chống prompt injection; log & audit; quyền riêng tư & xoá dữ liệu.

## 7. `docs/specs/07-test-plan.md`
Chiến lược test theo tầng và **danh sách test case cụ thể** (tổng quát + edge case) cho: auth (token hết hạn, sai alg, `alg=none`, sai aud/iss, tái sử dụng refresh, cookie thiếu cờ, brute-force), phân quyền IDOR (user A truy cập file/analysis/chat của user B → 404), presigned URL (hết hạn, sai method, sai content-type, vượt size, key traversal), upload (file giả đuôi, polyglot, zip bomb, file rỗng, file khổng lồ, tên file có ký tự đặc biệt, Unicode), prompt injection, SSE (ngắt kết nối giữa chừng, timeout upstream, lỗi 429/500 từ DeepSeek), rò rỉ dữ liệu (response/log không chứa secret, hash mật khẩu, token, PII), Pydantic validation, race condition. Ghi rõ ngưỡng coverage và cách chạy.

## 8. `docs/specs/08-phases.md`
Nhắc lại 11 phase (xem `docs/README.md`), với mỗi phase: mục tiêu, phụ thuộc, deliverable, tiêu chí Done.

Sau cùng: tạo bảng truy vết yêu cầu → phase → test trong `docs/specs/09-traceability.md`. Liệt kê mâu thuẫn hoặc câu hỏi mở nếu có.
