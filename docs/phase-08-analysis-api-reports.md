# PHASE 8 — API phân tích, báo cáo giải thích & hướng khắc phục

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các file liên quan trong `docs/specs/`. Chỉ làm **đúng phase này**.

## Mục tiêu
Kết nối upload → worker → tín hiệu → điểm % → báo cáo dễ hiểu, qua API an toàn.

## Nhiệm vụ
1. `POST /analyses` (body: `file_id`), chỉ cho file `ready` của chính user; tạo analysis `queued`, đẩy job; idempotent theo (file, phiên bản thuật toán).
2. Pipeline worker: chọn nhánh theo loại file (ảnh → forensics; PDF/DOCX → văn bản + metadata + ảnh nhúng), chạy tín hiệu song song có timeout, aggregator, lưu `analyses` + `analysis_signals`, cập nhật tiến trình (`queued|running|done|failed`, `progress`).
3. **Báo cáo giải thích** do DeepSeek sinh từ **JSON tín hiệu** (không gửi pixel hay toàn bộ nội dung nếu không cần): giải thích bằng tiếng Việt dễ hiểu *vì sao* ra điểm này, tín hiệu nào đóng góp nhiều nhất, và **hướng khắc phục/kiểm chứng** (tìm ảnh ngược, kiểm tra nguồn gốc, yêu cầu file gốc/RAW, so sánh phiên bản tài liệu, hỏi tác giả, dùng thêm công cụ khác…). Đầu ra validate bằng Pydantic; nếu DeepSeek lỗi → báo cáo dự phòng dạng mẫu từ tín hiệu.
4. `GET /analyses/{id}`, `GET /analyses` (phân trang, lọc, sắp xếp có whitelist), `DELETE /analyses/{id}`. Polling hoặc SSE tiến trình (tuỳ chọn).
5. Schema `AnalysisResult` đúng `04-api-spec.md`; luôn kèm `limitations` và nhãn "ước lượng". Với ảnh: danh sách URL presigned ngắn hạn cho overlay/heatmap. Với tài liệu: các `suspicious_spans` có offset hợp lệ.
6. Rate limit & hạn mức phân tích theo user.

## Test bắt buộc
- E2E backend (DeepSeek giả): upload ảnh/PDF/DOCX → analysis done → kết quả đúng cấu trúc.
- **IDOR**: user B đọc/xoá/tạo analysis trên file của A → 404; liệt kê không lẫn dữ liệu.
- Phân trang/sort/filter: tham số bất thường (limit âm/quá lớn, sort theo cột không whitelist, SQL injection string) → 422 hoặc bỏ qua an toàn.
- Job lỗi giữa chừng, worker chết, retry không tạo bản ghi trùng; DeepSeek lỗi → báo cáo dự phòng.
- Xoá file → analysis, signals, derived objects bị xoá theo.
- Response không chứa: đường dẫn nội bộ, key S3 đầy đủ của người khác, prompt hệ thống, dữ liệu thô vượt mức cần thiết.
- Trường hợp analysis đồng thời nhiều file, hai request tạo analysis cùng lúc.

## Definition of Done
Test xanh; ví dụ JSON kết quả thật được thêm vào `docs/specs/04-api-spec.md`.
