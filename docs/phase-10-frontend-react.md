# PHASE 10 — Frontend React trực quan, dễ hiểu

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các file liên quan trong `docs/specs/`. Chỉ làm **đúng phase này**.

## Mục tiêu
Giao diện cho người không chuyên: thấy ngay **% khả năng do AI tạo**, hiểu **vì sao**, biết **làm gì tiếp theo**.

## Nhiệm vụ
1. Vite + React + TypeScript strict + Tailwind + React Router + TanStack Query + Zod (validate response từ API). **Không có bất kỳ khoá/bí mật nào trong frontend**; chỉ gọi `/api/v1` cùng origin qua Nginx.
2. **Auth**: trang Đăng ký/Đăng nhập (hiển thị yêu cầu mật khẩu, lỗi rõ ràng, không lộ tài khoản có tồn tại). Access token **chỉ giữ trong bộ nhớ** (không localStorage/sessionStorage); refresh im lặng qua cookie httpOnly; xử lý 401 → refresh một lần → thử lại; đăng xuất xoá state; route guard.
3. **Upload**: kéo-thả, kiểm tra sơ bộ phía client (loại/kích thước — chỉ là UX, server vẫn quyết định), luồng presign → PUT trực tiếp lên URL → complete, thanh tiến trình, huỷ, báo lỗi dễ hiểu.
4. **Dashboard**: danh sách phân tích (trạng thái, thời gian, % AI), phân trang, xoá file/phân tích, xoá tài khoản.
5. **Trang kết quả**:
   - Đồng hồ/gauge **% AI** và **% nghi chỉnh sửa** + mức (thấp/trung bình/cao) bằng màu **và** chữ/icon (không chỉ dựa vào màu); luôn kèm cảnh báo "ước lượng, không phải bằng chứng tuyệt đối" và độ tin cậy.
   - Danh sách tín hiệu: tên dễ hiểu, thanh mức độ, giải thích ngắn, mở rộng xem chi tiết.
   - Ảnh: xem ảnh gốc với **lớp phủ heatmap** bật/tắt, thanh trượt độ mờ. Tài liệu: hiển thị văn bản với **đoạn nghi ngờ được tô nổi**, bấm để xem lý do.
   - Phần **Giải thích** và **Hướng khắc phục / kiểm chứng** (checklist).
6. **Chatbot**: khung chat gắn với kết quả; nhận SSE bằng `fetch` streaming (để gửi header Authorization), hiển thị token dần, nút dừng, thử lại, xử lý ngắt/lỗi; render Markdown **an toàn** (không HTML thô, sanitize), gợi ý câu hỏi mẫu.
7. UX: responsive, dark/light, trạng thái loading/skeleton/empty/error, tiếng Việt (chuẩn bị i18n), truy cập được (WCAG AA: focus, aria, tương phản, bàn phím).
8. Bảo mật frontend: không `dangerouslySetInnerHTML` với dữ liệu người dùng/LLM; tuân thủ CSP của Nginx (không inline script); không log token; dọn blob URL.

## Test bắt buộc
- Vitest + Testing Library: form auth (validate, lỗi), gauge hiển thị đúng với giá trị biên 0/50/100, danh sách tín hiệu, parser SSE (chunk bị cắt giữa chừng, nhiều event một chunk, `error`, ngắt kết nối), Markdown sanitizer với payload XSS (`<script>`, `onerror`, `javascript:` link).
- Kiểm tra token không nằm trong `localStorage/sessionStorage/cookie đọc được` sau đăng nhập.
- Quét bundle build: **không** chứa chuỗi giống API key/`DEEPSEEK`/secret (script CI).
- Playwright E2E qua Nginx: đăng ký → đăng nhập → upload ảnh → xem kết quả → hỏi chatbot (stream) → xoá → đăng xuất; kịch bản user B không thấy dữ liệu user A; token hết hạn giữa chừng được refresh.
- Kiểm thử a11y cơ bản (axe).

## Definition of Done
`make test` (cả frontend) xanh; demo E2E chạy được bằng `docker compose up`.
