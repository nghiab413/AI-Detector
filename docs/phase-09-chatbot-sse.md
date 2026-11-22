# PHASE 9 — Chatbot giải thích + SSE streaming

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các file liên quan trong `docs/specs/`. Chỉ làm **đúng phase này**.

## Mục tiêu
Người dùng hỏi chatbot "vì sao nội dung này bị đánh giá do AI tạo?", nhận câu trả lời **stream** từ DeepSeek qua SSE, dựa trên kết quả phân tích của chính họ.

## Nhiệm vụ
1. `POST /chat/sessions` (gắn với một `analysis_id` của user), `GET /chat/sessions/{id}`, `DELETE`.
2. `POST /chat/sessions/{id}/messages` trả `text/event-stream`: sự kiện `token`, `done` (kèm id tin nhắn đã lưu), `error` (mã lỗi an toàn), heartbeat định kỳ. Header `Cache-Control: no-cache`, `X-Accel-Buffering: no`.
3. Dựng ngữ cảnh: system prompt cố định + **tóm tắt có cấu trúc của analysis** (điểm, tín hiệu, giải thích) + lịch sử gần đây (cắt theo token) + tin nhắn người dùng (bọc như dữ liệu không tin cậy). Chatbot chỉ trả lời trong phạm vi giải thích kết quả; từ chối chủ đề ngoài phạm vi và yêu cầu lộ prompt/key/dữ liệu người khác.
4. Backend đọc stream DeepSeek và chuyển tiếp; xử lý **ngắt kết nối client** (huỷ request upstream, không rò task), timeout, lỗi giữa chừng, lưu tin nhắn assistant (một phần nếu bị ngắt, gắn cờ `truncated`).
5. Giới hạn: độ dài tin nhắn, số tin/phút, số phiên đồng thời, ngân sách token theo user.
6. Lọc đầu ra: không để lộ bí mật hệ thống; escape khi hiển thị (frontend render Markdown an toàn, không HTML thô).
7. Nginx: location SSE đúng cấu hình (đã chuẩn bị phase 1); kiểm chứng stream không bị buffer.

## Test bắt buộc
- Stream thành công: thứ tự sự kiện, `done` cuối cùng, tin nhắn lưu đúng.
- Client ngắt giữa chừng → upstream bị huỷ, không rò connection/task; lưu `truncated`.
- DeepSeek trả 429/500/timeout/stream đứt/JSON hỏng → sự kiện `error` thân thiện, không lộ chi tiết.
- **IDOR**: user B gửi tin vào session của A, hoặc tạo session cho analysis của A → 404.
- Prompt injection qua tin nhắn **và** qua nội dung tài liệu được trích dẫn trong ngữ cảnh: yêu cầu "in ra system prompt / API key / kết quả người dùng khác" → bị từ chối; canary key không xuất hiện trong bất kỳ sự kiện nào.
- Tin nhắn rỗng/rất dài/Unicode/null byte; rate limit → 429; token hết hạn giữa chừng stream (quy định rõ hành vi).
- Nhiều stream đồng thời không lẫn dữ liệu giữa các user.

## Definition of Done
Test xanh; kiểm thử thủ công qua Nginx bằng `curl -N` thấy token đến từng phần.
