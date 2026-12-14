# PHASE 7 — Tài liệu: đa tệp, phiên bản, tag/thư mục, thùng rác, phím tắt

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/12-documents-versions.md`. Lập kế hoạch và chờ duyệt. Tái sử dụng presigned upload + validator hiện có.

## Việc phải làm
1. **Upload đa tệp** vào một campaign: nhiều presigned PUT song song (giới hạn đồng thời), `POST .../complete`; kiểm tra **MIME thực tế** (magic bytes, worker) đối chiếu whitelist campaign + giới hạn hệ thống; **SHA-256** tính trong worker; áp dụng quy tắc dedupe (`_context-v2.md` mục 6); trạng thái `documents`: `uploading → validating → ready | rejected`.
2. **Phiên bản**: `documents` (1 bài) ↔ `document_versions` (v1, v2…); tác giả nộp lại bản mới khi campaign cho phép; giữ lịch sử; đặt version hiện hành; mỗi version có file, hash, trạng thái scan riêng. API `GET /documents/{id}/versions`, `POST /documents/{id}/versions`.
3. **Thẻ & thư mục**: folder phân cấp (chống vòng lặp khi di chuyển, giới hạn độ sâu), tag có màu (unique theo workspace), gán nhiều tag; **tìm kiếm & lọc đa tiêu chí qua query string** (tên, hash, người nộp, khoảng ngày, tag, folder, trạng thái, loại file) + phân trang + sort whitelist; trạng thái lọc phản chiếu lên URL.
4. **Thùng rác**: soft delete (`deleted_at`, `purge_after = +30 ngày`), khôi phục (kiểm tra xung đột tên/folder), xoá vĩnh viễn (xoá DB + **object RustFS + artifacts + fingerprints**), cron arq dọn quá hạn, audit đầy đủ.
5. **Copy / Cut / Paste**: copy = nhân bản bản ghi + `copy_object` phía server (không chia sẻ object giữa bản ghi), cut/paste = di chuyển; kiểm tra quyền ở cả nguồn và đích; không vượt hạn mức.
6. **Frontend slice (Stitch S06)**: trình quản lý tài liệu (lưới/danh sách, kéo-thả upload, thanh tiến trình từng tệp, thư mục + breadcrumb, tag màu, panel phiên bản, thùng rác, menu chuột phải, bộ lọc đồng bộ URL). **Phím tắt** qua một `HotkeyManager` trung tâm (bỏ qua khi đang gõ trong input/textarea/contenteditable): `Ctrl/Cmd+C/X/V` (clipboard nội bộ của app), `Ctrl+A`, `Ctrl+Z` (hoàn tác xoá/di chuyển gần nhất), `Delete` → thùng rác, `Shift+Delete` → xoá vĩnh viễn (xác nhận), `F2` đổi tên, `Ctrl+F` tìm kiếm, `Ctrl+U` upload, `Enter` mở, `Esc` bỏ chọn, phím mũi tên, Shift/Ctrl+click chọn nhiều, `?` mở bảng phím tắt. Không chặn hành vi mặc định của trình duyệt khi người dùng đang bôi đen văn bản.

## Test bắt buộc
- Upload: file giả đuôi, polyglot, vượt size campaign, định dạng ngoài whitelist, tên file độc hại/Unicode/RTLO, 0 byte, 50 tệp cùng lúc, hủy giữa chừng.
- Dedupe: cùng tác giả+campaign → chặn; khác tác giả → chấp nhận + cờ reviewer, **author không thấy** thông tin người kia; hash khác hoa thường.
- Version: nộp v2 sau deadline/đóng campaign → bị từ chối; hai request tạo v2 đồng thời → số version không trùng; author A không thêm version vào bài của B (404).
- Trash: khôi phục trong/ngoài 30 ngày, purge xoá thật object (kiểm tra RustFS), cron idempotent, restore xung đột tên.
- Folder: di chuyển vào chính con của nó → chặn; IDOR giữa workspace.
- Query string: tham số bất thường, SQLi, `limit` quá lớn, sort cột ngoài whitelist.
- Copy/cut/paste: thiếu quyền ở đích, vượt hạn mức, paste hai lần.
- FE: HotkeyManager (không kích hoạt khi gõ), chọn nhiều, undo, URL ↔ bộ lọc, a11y của menu ngữ cảnh.

## DoD
Test xanh; demo kéo-thả 5 tệp, nộp v2, xoá → khôi phục → xoá vĩnh viễn.
