# PHASE 11 — Kiểm duyệt, ghi chú, khiếu nại

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/14-review-appeal.md`. Lập kế hoạch và chờ duyệt.

## Việc phải làm
1. **Review Queue**: `GET /workspaces/{id}/review-queue` lọc theo `pending_review | flagged | approved | rejected | appealed`, campaign, khoảng điểm AI/tương đồng, người nộp, ngày, phân trang + sort + **trạng thái lọc trên URL**; đếm theo trạng thái; gán reviewer phụ trách (tuỳ chọn), khoá tạm khi đang xem xét (chống hai reviewer quyết định cùng lúc).
2. **Quyết định**: `POST /submissions/{id}/decision` (`approve|reject`, lý do bắt buộc khi reject) với máy trạng thái chặt; ghi `reviews`; notification + email cho author; audit before/after.
3. **Ghi chú & đánh dấu (annotations)**: `review_notes` (nội dung, phạm vi: toàn bài / đoạn văn offset / vùng ảnh toạ độ chuẩn hoá, hiển thị cho: nội bộ reviewer hoặc cả author); sửa/xoá có lịch sử; mẫu nhận xét nhanh ("ELA cao do chỉnh sáng Lightroom → xác nhận hợp lệ").
4. **Khiếu nại**: author gửi giải trình (≤ N ký tự) + **file gốc/nguồn (RAW, bản nháp)** qua presigned upload qua cùng validator/hash; mỗi quyết định cho phép một số lần khiếu nại cấu hình; trong hạn khiếu nại của campaign; reviewer (nên khác người quyết định ban đầu nếu có thể) xem xét và **chốt trạng thái cuối** (`final`), sau đó không đổi được trừ admin (có audit).
5. **Frontend slice (Stitch S11)**: bảng điều khiển hàng đợi (tab trạng thái, bộ lọc, thao tác hàng loạt an toàn), trang duyệt chi tiết (kết quả AI + đối chiếu + ghi chú + quyết định + lịch sử), annotation trực tiếp trên ảnh/đoạn văn, form khiếu nại của author kèm tải file, dòng thời gian trạng thái.

## Test bắt buộc
- Máy trạng thái: mọi chuyển trạng thái hợp lệ/không hợp lệ; quyết định lặp; reject không lý do; quyết định sau `final`.
- Quyền: author không quyết định/không đọc ghi chú nội bộ; reviewer workspace khác → 404; member/guest không thấy queue.
- Race: hai reviewer quyết định cùng lúc → chỉ một thành công.
- Khiếu nại: quá hạn, quá số lần, file độc hại/giả đuôi, file thuộc bài người khác, chỉ author của bài được khiếu nại; reviewer chốt xong thì khoá.
- Annotation: offset/toạ độ ngoài biên bị từ chối; nội dung có HTML được escape; xoá/sửa ghi lịch sử.
- Notification/email gửi đúng đối tượng, không lộ ghi chú nội bộ cho author.
- FE: lọc ↔ URL, optimistic UI có rollback, a11y.

## DoD
Test xanh; demo: bài vượt ngưỡng 70% → flagged → reviewer reject → author khiếu nại kèm file gốc → reviewer chốt approved.
