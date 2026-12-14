# PHASE 5 — Workspace / Phòng ban / Lớp học

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/10-rbac-policy.md`, `11-workspace-campaign.md`. Lập kế hoạch và chờ duyệt.

## Việc phải làm
1. CRUD workspace (`type`: class/department/team, tên, mô tả, ảnh bìa, múi giờ, `allow_cross_workspace_matching` mặc định tắt). Người tạo = `reviewer` + `is_owner`. Yêu cầu email đã xác minh.
2. **Mời thành viên**: (a) qua **email** (token băm, hạn 7 ngày, gắn role đích, một lần), (b) qua **Invite Code** (8–10 ký tự không nhập nhằng, sinh bằng `secrets`, lưu băm hoặc kèm rate limit; tuỳ chọn: role mặc định, hạn dùng, số lượt, bật/tắt, đổi mã). Tham gia bằng mã giới hạn tốc độ chống dò.
3. Quản lý thành viên: danh sách (phân trang, lọc theo role), đổi role, xoá, rời workspace; owner không thể tự hạ quyền nếu là owner duy nhất; chuyển quyền owner.
4. Mọi thao tác dùng `authorize()` + ghi audit (before/after). Gửi notification/email khi được mời/duyệt vào.
5. **Frontend slice (Stitch S03)**: danh sách workspace, tạo/tham gia bằng mã, trang tổng quan workspace, tab Thành viên (mời email/mã, đổi role), cài đặt workspace.

## Test bắt buộc
- Ma trận quyền workspace (reviewer/owner/author/member/guest/ngoài workspace) cho mọi endpoint.
- Invite: hết hạn, đã dùng, thu hồi, sai email, brute-force mã (429), mã đã đổi; role không được phép leo thang (author không tự mời reviewer).
- Chặn xoá/hạ quyền owner cuối; race hai người dùng cùng một mã giới hạn lượt.
- IDOR: liệt kê/xem workspace người khác → 404; không lộ tên workspace qua thông báo lỗi.
- Email mời chứa dữ liệu độc hại (tên workspace có HTML) được escape.
- FE: ẩn/hiện hành động theo role; luồng tham gia bằng mã.

## DoD
Test xanh; demo: tạo workspace → mời bằng mã → thành viên tham gia với role `author`.
