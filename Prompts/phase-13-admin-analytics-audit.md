# PHASE 13 — Quản trị, thống kê, nhật ký kiểm toán, cấu hình hệ thống

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/16-notifications-admin-audit.md`. Lập kế hoạch và chờ duyệt.

## Việc phải làm
1. **Dashboard thống kê** (theo phạm vi quyền: admin toàn hệ thống, reviewer theo workspace, author của mình): số file theo ngày, tỷ lệ **Sạch / Nghi ngờ / Vi phạm** (theo ngưỡng campaign), dung lượng đã dùng, top người dùng/campaign hoạt động; API tổng hợp có cache Redis ngắn hạn, truy vấn tối ưu (index/materialized view), khoảng thời gian chọn được.
2. **Audit Log nâng cấp**: ghi **ai – làm gì – lúc nào – trên tài nguyên nào – dữ liệu trước/sau** (diff JSONB, che trường nhạy cảm: mật khẩu, token, secret, nội dung bài); middleware/decorator `@audited` ở tầng controller; **bất biến** (revoke UPDATE/DELETE trên bảng cho role ứng dụng hoặc trigger chặn; tuỳ chọn hash-chain `prev_hash` để phát hiện sửa); API tìm kiếm/lọc/phân trang/xuất CSV cho admin; reviewer xem audit của workspace mình. Phủ toàn bộ thao tác quan trọng của phase 3–12.
3. **System Settings động** (`system_settings`: key, giá trị JSON, schema Pydantic riêng từng key, `updated_by`): `registration_enabled`, `max_upload_mb`, `max_files_per_upload`, `allowed_extensions`, `banned_extensions`, `banned_keywords` (quét văn bản trích xuất → cờ), `large_file_threshold`, `trash_retention_days`, `default_ai_threshold`, cấu hình SMTP không nhạy cảm. Đọc có cache + invalidation qua Redis pub/sub; thay đổi có hiệu lực không cần restart; validate biên an toàn (không vượt trần hạ tầng/Nginx `client_max_body_size`).
4. **Quản lý người dùng (admin)**: danh sách/lọc/khoá/mở khoá, đổi `system_role`, buộc đăng xuất, xem hoạt động đăng nhập; mọi thao tác audit; không tự khoá/hạ quyền admin cuối.
5. **Frontend slice (Stitch S14)**: dashboard (biểu đồ cột theo ngày, donut Sạch/Nghi ngờ/Vi phạm, thanh dung lượng, bảng top), trang Audit Log (bộ lọc, xem diff before/after), Người dùng & Vai trò, System Settings (form theo nhóm, xác nhận thay đổi nguy hiểm).

## Test bắt buộc
- Thống kê: số liệu khớp dữ liệu giả lập; phạm vi quyền (author không thấy toàn cục); biên ngưỡng sạch/nghi ngờ/vi phạm; dải ngày rỗng; múi giờ.
- Audit: mỗi thao tác quan trọng sinh bản ghi đúng `actor/action/resource/before/after`; **dữ liệu nhạy cảm không xuất hiện**; thử UPDATE/DELETE audit → bị từ chối; hash-chain phát hiện sửa; reviewer không đọc audit workspace khác.
- Settings: giá trị sai kiểu/biên, vượt trần Nginx, đổi `registration_enabled=false` → đăng ký bị chặn ngay, `banned_extensions` có hiệu lực, cache invalidation đa instance; chỉ admin sửa.
- Admin user: khoá user → refresh/API key/SSE bị thu hồi; không khoá admin cuối; IDOR.
- Admin đọc nội dung bài → tạo audit.

## DoD
Test xanh; demo: đổi giới hạn upload trong Settings → upload vượt giới hạn bị chặn; audit hiển thị diff.
