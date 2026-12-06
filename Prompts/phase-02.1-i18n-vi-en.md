# PHASE 2.1 (bổ sung) — Đa ngôn ngữ giao diện: Tiếng Việt ↔ English

> Chạy **ngay sau Phase 2**, trước Phase 3. Từ phase này trở đi, mọi chuỗi hiển thị cho người dùng phải đi qua i18n.

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/v2/stitch/INTEGRATION.md`. Lập kế hoạch và chờ duyệt. Phase này **không đổi nghiệp vụ**, chỉ thêm lớp ngôn ngữ; thiết kế để thêm ngôn ngữ thứ 3 chỉ cần thêm file dịch.

## Mục tiêu
Người dùng đổi được ngôn ngữ giao diện `vi` ↔ `en` ở mọi nơi họ nhìn thấy chữ: web, email, thông báo, lỗi API, báo cáo PDF/CSV, trang chia sẻ công khai, và câu trả lời của AI (giải thích, chatbot, đề xuất chỉnh sửa).

## Việc phải làm
### A. Frontend
1. Cài `react-i18next` + `i18next` (hoặc phương án nhẹ tương đương, ghi vào `docs/tech-stack.md`). File dịch **tự host** `src/i18n/locales/{vi,en}/<namespace>.json`, tách namespace theo khu vực (`common, auth, profile, workspace, campaign, calendar, documents, jobs, analysis, similarity, review, share, developer, admin, errors`), nạp lazy theo route. Khoá có kiểu (type-safe) để sai khoá là lỗi biên dịch.
2. Chuyển **toàn bộ** chuỗi hard-code trong JSX/TS (kể cả `aria-label`, `title`, placeholder, toast, trạng thái rỗng, nhãn biểu đồ, tooltip lịch) sang `t()`. Gộp `src/i18n/vi.ts` hiện có (nếu có) vào hệ thống mới.
3. **Định dạng theo locale** bằng `Intl.*`: ngày giờ (kết hợp múi giờ người dùng), số, %, dung lượng (KB/MB), thời gian tương đối ("2 giờ trước"/"2 hours ago"), số nhiều tiếng Anh (`1 file / 2 files`, tiếng Việt không chia số nhiều), danh sách. Lịch: **ngày đầu tuần theo locale** (vi: Thứ Hai, en: Chủ Nhật — cho phép ghi đè trong Hồ sơ), tên thứ/tháng theo locale.
4. **Bộ chuyển ngôn ngữ**: nút trên thanh trên cùng (cả trang chưa đăng nhập) + mục trong Hồ sơ. Thứ tự xác định ngôn ngữ: `users.locale` (đã đăng nhập) → lựa chọn cục bộ (`localStorage`, chỉ lưu `"vi"|"en"`) → `navigator.languages` → mặc định `vi`. Đổi ngôn ngữ **không tải lại trang**, cập nhật `<html lang>`, `document.title`, và gọi `PATCH /me/profile {locale}` khi đã đăng nhập.
5. Với nội dung chứa thẻ/link dùng `<Trans>` với danh sách thẻ cho phép; **cấm** `dangerouslySetInnerHTML` cho chuỗi dịch; escape giá trị nội suy (`escapeValue`).
6. Trang theo dõi layout: tiếng Anh thường dài/ngắn hơn tiếng Việt → rà soát tràn chữ ở sidebar, nút, bảng, lịch, gauge, dialog; dùng `truncate` + tooltip hợp lý. Nếu cần, dùng Stitch tạo biến thể tiếng Anh cho vài màn nhiều chữ nhất (S05, S06, S08, S11) rồi đối chiếu.
7. **Công cụ chất lượng**: script `npm run i18n:check` (khoá thiếu/thừa giữa `vi` và `en`, biến nội suy không khớp, khoá không dùng), ESLint `no-literal-string` (cho phép ngoại lệ có chú thích), chế độ **pseudo-locale** để soi chuỗi còn sót. Chạy trong CI.

### B. Backend
1. **Whitelist locale** `SUPPORTED_LOCALES = {"vi","en"}` (config). Xác định locale từng request: `users.locale` → header `Accept-Language` (parse an toàn, chọn theo `q`, bỏ giá trị không hợp lệ) → mặc định. **Không bao giờ** dùng giá trị locale thô để ghép đường dẫn file/tên template.
2. **Lỗi API**: giữ `error.code` ổn định, thêm `error.message` đã dịch theo locale (từ catalog `app/i18n/catalog/{vi,en}.json` hoặc gettext/Babel); lỗi validation Pydantic ánh xạ sang catalog; không dịch dữ liệu kỹ thuật (field name, log, audit action).
3. **Email**: template Jinja theo locale (`templates/email/{locale}/…`), cả tiêu đề; người nhận được gửi theo **locale của người nhận** (không phải của người kích hoạt); fallback `en` rồi `vi` nếu thiếu.
4. **Thông báo in-app**: lưu `type + params` (khoá + biến), **render theo locale tại thời điểm đọc**, nên đổi ngôn ngữ thì thông báo cũ cũng đổi. Cập nhật schema/migration nếu hiện đang lưu chuỗi đã render.
5. **Báo cáo**: PDF biên bản (nhãn, tiêu đề, cảnh báo giới hạn, ngày giờ), trang xác thực `/verify`, trang chia sẻ công khai (`/r/{token}`, thêm tham số/lựa chọn ngôn ngữ cho người xem ngoài), tiêu đề cột CSV/Excel theo locale; font PDF phải hiển thị tốt cả hai ngôn ngữ.
6. **AI**: truyền `output_language` (đã whitelist) vào prompt của `report_explainer`, `chat`, `revision_advisor`, DeepSeek-judge phần lý do; yêu cầu đầu ra JSON giữ **khoá cố định không dịch**, chỉ dịch giá trị văn bản; fallback mẫu có đủ hai ngôn ngữ; ngôn ngữ của bài nộp **độc lập** với ngôn ngữ giao diện (bài tiếng Việt vẫn được phân tích đúng khi UI là English). Lời nhắc hệ thống về cảnh báo giới hạn cũng có bản `en`.
7. Dữ liệu do người dùng tạo (tên workspace, tiêu đề campaign, ghi chú, tên file) **không dịch**. Nhãn hệ thống (tên role, trạng thái, loại tín hiệu, tên tín hiệu) dịch bằng khoá, **không** lưu chuỗi dịch trong DB.
8. Audit log, tên sự kiện webhook, mã lỗi, khoá cấu hình: trung tính về ngôn ngữ.

### C. Tài liệu
`docs/i18n.md`: cách thêm khoá, thêm ngôn ngữ mới, quy tắc đặt khoá, quy tắc số nhiều/ngày giờ, quy trình dịch và kiểm tra. Cập nhật `AGENTS.md`: **mọi chuỗi hiển thị cho người dùng phải đi qua i18n** (từ Phase 2.1 trở đi, ở mọi phase).

## Test bắt buộc
- Parity khoá `vi`/`en` (thiếu/thừa/biến không khớp) → CI đỏ; còn chuỗi hard-code mới → lint đỏ.
- Locale: đổi ngôn ngữ cập nhật toàn UI không reload; ghi nhớ sau đăng nhập lại; khách (chưa đăng nhập) giữ lựa chọn; `<html lang>` đúng; giá trị lạ trong `localStorage`/`PATCH /me/profile` (`"fr"`, `"../etc"`, chuỗi rất dài, null) bị từ chối hoặc về mặc định.
- Định dạng: ngày/giờ/số/dung lượng/thời gian tương đối đúng ở hai locale và theo múi giờ; số nhiều tiếng Anh (0/1/2); lịch bắt đầu tuần đúng và ghi đè được.
- Bố cục: Playwright chụp các trang chính ở `en` và `vi` tại 390/768/1440px, không tràn/che chữ; axe pass ở cả hai ngôn ngữ.
- Backend: `Accept-Language` độc hại (`en;q=abc`, rất dài, ký tự điều khiển/CRLF, hàng trăm mục) không gây lỗi/injection; lỗi API trả đúng ngôn ngữ và **giữ nguyên `code`**; locale của người nhận quyết định email/thông báo (A kích hoạt bằng `en`, B nhận `vi`); thông báo cũ đổi ngôn ngữ khi người dùng đổi locale.
- Email/PDF/CSV: render đủ hai ngôn ngữ, ký tự Unicode/dấu tiếng Việt không vỡ, không có khoá dịch "trần" lọt ra (`auth.login.title`).
- AI (client giả): prompt chứa `output_language` đúng; đầu ra JSON vẫn qua validate (khoá không bị dịch); bài tiếng Việt + UI `en` cho giải thích tiếng Anh; prompt injection đòi đổi ngôn ngữ/bỏ hướng dẫn trong nội dung bài không có tác dụng.
- Bảo mật: chuỗi dịch có HTML/`<script>`/biến nội suy độc hại không gây XSS; không tải bản dịch từ CDN ngoài (CSP không đổi); không lộ dữ liệu chéo user qua cache catalog.

## Definition of Done
- Chuyển `vi` ↔ `en` hoạt động trên mọi trang, email, thông báo, báo cáo, lỗi API và câu trả lời AI.
- `make test`, `npm run i18n:check`, lint và Playwright (hai locale) đều xanh.
- Demo: đăng ký bằng `en` → nhận email tiếng Anh → đổi sang `vi` ở Hồ sơ → thông báo cũ, biên bản PDF mới và giải thích AI chuyển sang tiếng Việt.
