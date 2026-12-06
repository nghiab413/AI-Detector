# PHASE 6 — Đợt thu nhận (Campaign), ngưỡng cảnh báo, Trang Lịch

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/11-workspace-campaign.md`, `17-calendar.md`. Lập kế hoạch và chờ duyệt.

## Việc phải làm
1. **Campaign** CRUD trong workspace: tiêu đề, mô tả, `start_at`, `deadline`, `end_at` (ràng buộc `start ≤ deadline ≤ end`), giới hạn dung lượng/tệp (≤ trần hệ thống), số tệp tối đa, **định dạng cho phép** (`.jpg .png .webp .pdf .docx` — whitelist, đối chiếu MIME thực tế ở phase 7), `auto_scan` bật/tắt, **ngưỡng**: `ai_flag_threshold` (mặc định 70), `similarity_flag_threshold`, hành vi khi vượt (gắn cờ đỏ + chuyển `pending_review`), màu hiển thị, trạng thái (`draft/open/closed/archived`), cho phép nộp muộn.
2. Quy tắc thời gian: UTC trong DB; API nhận/trả ISO-8601 có offset; kiểm tra hợp lệ; thay đổi lịch gửi notification cho author đã tham gia; lịch sử thay đổi vào audit.
3. **API Lịch**: `GET /calendar/events?from&to&workspace_id&campaign_status` (trả campaign như sự kiện: `start_at`, `end_at`, `deadline`, màu, `editable` theo quyền người xem), `PATCH /campaigns/{id}/schedule` (kéo/giãn). Dùng **ETag/`If-Match`** hoặc `version` để chống ghi đè đồng thời. Có thể xuất `.ics` (tuỳ chọn). Author chỉ thấy campaign của workspace mình thuộc và **không sửa** được.
4. **Frontend slice (Stitch S04, S05)**: form tạo/sửa campaign nhiều bước; **trang Lịch giống Google Calendar**: chế độ Tháng/Tuần/Ngày/Lịch trình (agenda), mini-calendar, bộ lọc workspace/campaign, mỗi campaign là một khối sự kiện có màu; **kéo thả để dời, kéo mép để đổi `start_at`/`end_at`, mốc `deadline` kéo riêng**; click ô trống để tạo nhanh; popover chi tiết; tôn trọng quyền (author xem-only); optimistic update + hoàn tác khi lỗi/409; múi giờ người dùng; điều hướng bằng bàn phím (←/→, T = hôm nay, M/W/D = đổi chế độ) và truy cập được (aria).

## Test bắt buộc
- Validation: `start > deadline`, `deadline > end`, thiếu múi giờ, năm bất thường, ngưỡng ngoài 0–100, định dạng ngoài whitelist, dung lượng vượt trần hệ thống.
- Quyền: author PATCH lịch → 403; user ngoài workspace → 404; reviewer workspace A sửa workspace B → 404.
- Concurrency: hai reviewer cùng kéo → một cái 409; không mất dữ liệu.
- DST/múi giờ: hiển thị đúng giữa Asia/Ho_Chi_Minh và UTC; sự kiện qua nửa đêm.
- Đổi lịch tạo notification đúng đối tượng, không trùng.
- FE (Vitest + Playwright): kéo/thả đổi giờ gọi đúng API; resize mép; hoàn tác khi 409; keyboard nav; axe.

## DoD
Test xanh; demo: tạo campaign từ lịch, kéo dời deadline, author thấy cập nhật + nhận thông báo.
