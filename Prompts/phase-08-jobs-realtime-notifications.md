# PHASE 8 — Hàng đợi tác vụ, tiến độ realtime, thông báo

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/16-notifications-admin-audit.md`. Lập kế hoạch và chờ duyệt.

## Việc phải làm
1. **Bảng `jobs`** + máy trạng thái `Queued → Processing → Completed | Failed | Cancelled`, `progress 0–100`, `attempts`, `error_code` an toàn, `type` (`validate`, `scan`, `rescan`, `similarity`, `export`, `webhook`, `purge`). `JobService.enqueue()` là **cửa duy nhất** đẩy arq; idempotency key; retry có backoff; dead-letter; huỷ job; worker cập nhật tiến độ theo từng bước.
2. **Realtime**: `GET /events/stream` (SSE xác thực, một luồng/người dùng) nhận sự kiện từ **Redis pub/sub** (`job.updated`, `notification.created`, `document.updated`); heartbeat; giới hạn số kết nối/user; hỗ trợ `Last-Event-ID` để bù sự kiện lỡ; **polling dự phòng** `GET /jobs?ids=`. Chỉ phát sự kiện thuộc phạm vi quyền của người nhận.
3. **Auto scan**: khi campaign `auto_scan=true`, hoàn tất validate → tự tạo job scan; nếu tắt, reviewer kích hoạt thủ công.
4. **Thông báo** (in-app + email): `notifications` (loại, tiêu đề, nội dung, link, `read_at`); sự kiện: scan xong, bài mới nộp, có kết quả duyệt, đổi lịch, được mời, khiếu nại, **hoàn tất đọc/xác định tệp lớn** (ngưỡng cấu hình theo dung lượng/số trang). API: liệt kê/phân trang, đánh dấu đã đọc, **đọc tất cả**, đếm chưa đọc; tuỳ chọn tắt email theo loại; gom email (digest) chống spam.
5. **Frontend slice (Stitch S07)**: chuông thông báo (badge, dropdown, trang đầy đủ), ngăn kéo "Tiến trình tác vụ" (thanh tiến độ realtime, thử lại, huỷ), toast khi hoàn tất, tự kết nối lại SSE.

## Test bắt buộc
- Máy trạng thái: chuyển trạng thái bất hợp lệ bị chặn; retry không tạo kết quả trùng; worker chết giữa chừng → job được phục hồi; huỷ job đang chạy.
- SSE: user A không nhận sự kiện của B; ngắt kết nối không rò task; `Last-Event-ID` bù đúng; quá giới hạn kết nối → 429; token hết hạn giữa chừng → hành vi xác định.
- Thông báo: đúng người nhận theo role; đọc tất cả chỉ ảnh hưởng của mình; IDOR; email digest; nội dung thông báo không chứa dữ liệu nhạy cảm.
- Tải: 200 job đồng thời không làm treo API (kiểm tra bằng script nhẹ).
- FE: reconnect SSE, hợp nhất sự kiện trùng, polling fallback.

## DoD
Test xanh; demo: upload nhiều tệp → thấy Queued→Processing→Completed realtime + chuông báo.
