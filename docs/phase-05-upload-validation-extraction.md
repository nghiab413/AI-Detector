# PHASE 5 — Kiểm tra file an toàn & trích xuất nội dung

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các file liên quan trong `docs/specs/`. Chỉ làm **đúng phase này**.

## Mục tiêu
Sau upload, mọi file đều được kiểm tra nghiêm ngặt và trích xuất thành dữ liệu chuẩn (ảnh đã chuẩn hoá, văn bản, metadata) **trong worker**, không bao giờ trong tiến trình API.

## Nhiệm vụ
1. Worker arq + Redis; trạng thái file: `uploaded → validating → ready | rejected`.
2. **Validator**: kiểm tra magic bytes (không tin đuôi/Content-Type), whitelist (JPEG/PNG/WebP/PDF/DOCX), giới hạn kích thước, số trang, kích thước pixel (chống decompression bomb: `Image.MAX_IMAGE_PIXELS`), DOCX là ZIP: giới hạn số entry/tỉ lệ nén/kích thước giải nén, chặn path traversal trong ZIP, chặn `vbaProject.bin`/macro/OLE nhúng/liên kết ngoài; PDF: chặn/ghi nhận JavaScript, `/Launch`, `/EmbeddedFile`, mã hoá; phát hiện polyglot.
3. Phân tích XML bằng `defusedxml` (chống XXE/billion laughs). Không thực thi/render nội dung chủ động.
4. **Extractors** trả Pydantic model:
   - Ảnh: ảnh chuẩn hoá (strip khỏi EXIF khi tạo bản làm việc, giữ bản metadata riêng), kích thước, định dạng, hash.
   - PDF: văn bản theo trang, metadata (Producer, Creator, CreationDate, ModDate, số revision/incremental update), ảnh nhúng, font.
   - DOCX: văn bản theo đoạn, core/app properties, tracked changes (`w:ins/w:del`), comments, revision count, ảnh nhúng.
5. OCR tuỳ chọn cho ảnh/PDF quét (có giới hạn thời gian & tài nguyên).
6. Chạy trong giới hạn tài nguyên: timeout cứng, giới hạn RAM/CPU container worker, thư mục tạm riêng bị xoá sau xử lý, user non-root, không có quyền mạng ra ngoài (trừ RustFS/DB/Redis).
7. File `rejected` có `reject_reason` an toàn (không lộ chi tiết nội bộ).

## Test bắt buộc
- File hợp lệ mỗi loại → trích xuất đúng.
- File giả đuôi (.jpg thực chất .exe/.html), polyglot (GIF/JS, PDF/ZIP), file rỗng, 0 byte, cắt cụt, hỏng, mật khẩu.
- Zip bomb (DOCX), ảnh pixel-flood, PDF nhiều nghìn trang, XML bomb/XXE (test với payload thật trong fixture), DOCX có macro, PDF có JS, ZIP entry `../`.
- Timeout worker → trạng thái `rejected`/`failed` rõ ràng, không treo hàng đợi.
- Unicode/emoji/RTL/văn bản tiếng Việt có dấu được giữ nguyên.
- Worker không ghi file ngoài thư mục tạm (test bằng kiểm tra filesystem).
- Hypothesis/fuzz nhẹ cho validator.

## Definition of Done
Bộ fixture độc hại trong `backend/tests/fixtures/` đều bị từ chối đúng; test xanh.
