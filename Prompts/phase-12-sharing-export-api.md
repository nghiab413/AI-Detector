# PHASE 12 — Chia sẻ, xuất báo cáo, API Key & Webhook

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/15-sharing-export-api.md`. Lập kế hoạch và chờ duyệt.

## Việc phải làm
1. **Secure Public Link**: tạo link báo cáo cho bên thứ ba: token ≥ 256-bit (lưu băm), tuỳ chọn **mật khẩu** (Argon2id), **ngày hết hạn**, **giới hạn lượt xem** (đếm nguyên tử trong DB/Redis Lua), **ẩn thông tin người nộp**, thu hồi ngay. Trang công khai `/r/{token}` chỉ trả dữ liệu tối thiểu theo allowlist; `noindex`, `Cache-Control: no-store`, rate limit, phản hồi 404 đồng nhất cho token sai/hết hạn/thu hồi; ghi log lượt xem (IP băm).
2. **Xuất biên bản kiểm định PDF**: kết quả phân tích + đối chiếu + lịch sử duyệt, **mã QR** trỏ tới `/verify/{code}` (`code` = id ký HMAC); lưu SHA-256 của PDF đã sinh; trang xác thực công khai chỉ hiện trạng thái hợp lệ + hash + thời điểm (không lộ nội dung); sinh PDF trong worker (job `export`), làm sạch mọi chuỗi người dùng, font hỗ trợ tiếng Việt, tải qua presigned GET ngắn hạn.
3. **Xuất CSV/Excel** danh sách tổng hợp (theo bộ lọc hiện tại, phân quyền theo role): chống **formula injection**, giới hạn số dòng, job nền cho tập lớn, mã hoá UTF-8 BOM cho Excel.
4. **API Key cá nhân**: tạo (hiển thị **một lần**), lưu băm + prefix, `scopes` (đọc kết quả, nộp bài…), hạn dùng, thu hồi, `last_used_at`, rate limit riêng; xác thực bằng header `Authorization: Bearer ak_…` đi qua cùng policy RBAC (key chỉ có quyền ⊆ quyền chủ sở hữu).
5. **Webhook**: cấu hình URL nhận JSON khi `analysis.completed`, `submission.flagged`, `review.decided`…; **chống SSRF** (https bắt buộc, chặn IP nội bộ/loopback/link-local/metadata/IPv6 tương đương, resolve-and-pin, không theo redirect, timeout nhỏ); chữ ký `X-Signature: HMAC-SHA256(secret, timestamp.body)` + `X-Timestamp`; retry backoff, `webhook_deliveries` lưu lịch sử, nút gửi thử; secret hiển thị một lần.
6. **Tài liệu tích hợp**: OpenAPI cho API công khai, trang hướng dẫn kèm ví dụ cURL/Python, cách verify chữ ký webhook.
7. **Frontend slice (Stitch S12, S13)**: hộp thoại chia sẻ (mật khẩu, hạn, lượt xem, ẩn người nộp), trang báo cáo công khai (cổng mật khẩu), hộp thoại xuất PDF/CSV/Excel + trạng thái job, trang Developer (API keys, webhooks, lịch sử giao hàng, tài liệu).

## Test bắt buộc
- Share link: token sai/hết hạn/thu hồi/vượt lượt xem (race 50 request song song không vượt giới hạn), mật khẩu sai (rate limit), ẩn người nộp thật sự không có trong JSON/HTML/PDF, không lộ trường ngoài allowlist.
- PDF: nội dung độc hại (`<script>`, chuỗi cực dài, Unicode đảo chiều) không phá layout; QR/`code` bị sửa → xác thực thất bại; hash khớp; IDOR khi tải.
- CSV/XLSX: ô bắt đầu `=+-@\t` được vô hiệu; quyền theo role; tập lớn → job.
- API key: lộ prefix không lộ khoá; key hết hạn/thu hồi/scope thiếu → 401/403; key không vượt quyền chủ; không có trong log.
- **SSRF**: `http://169.254.169.254`, `localhost`, `127.0.0.1`, `10.x`, `[::1]`, DNS rebinding, redirect sang nội bộ, URL có credential → tất cả bị chặn.
- Webhook: chữ ký đúng/sai, replay (timestamp cũ), retry/backoff, người nhận trả 500 không làm treo worker.

## DoD
Test xanh; demo: chia sẻ link có mật khẩu + hạn, xuất PDF quét QR xác thực, webhook về server thử nhận JSON.
