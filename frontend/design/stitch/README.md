# Thư mục lưu Export từ Google Stitch (`S00` – `S14`)

Thư mục này dùng để lưu trữ các tệp HTML/ảnh tham chiếu xuất từ **Google Stitch** cho 15 màn hình AIDetector v2 (`S00` đến `S14`) trước khi chuyển đổi thành React components trong Phase 13.

## Quy ước bắt buộc (xem `Prompts/INTEGRATION.md`)
1. Đặt tệp theo mã màn hình: `S00-app-shell.html`, `S01-auth.html`, ..., `S14-public-verify.html`.
2. **Không bao giờ** phục vụ trực tiếp HTML xuất từ Stitch trong bản production.
3. Khi chuyển sang React trong `frontend/src/`:
   - Gỡ bỏ hoàn toàn `<script src="https://cdn.tailwindcss.com">`, `<link href="https://fonts.googleapis.com/...">`, mọi `<script>` nội tuyến và inline event handler (`onclick=`).
   - Sử dụng Tailwind CSS v4 `@theme` trong `src/styles/tokens.css`, font **Inter** tự host tại `/fonts/`, và icon `lucide-react`.
   - Tuyệt đối không giữ lại dữ liệu giả hay chỉ số *"Chỉnh sửa ảnh"* từ mockup.
