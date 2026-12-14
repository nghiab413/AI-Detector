# Quy tắc chuyển thiết kế Stitch → React (dùng trong mọi phase có "Frontend slice")

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`. Thiết kế nằm trong `frontend/design/stitch/<mã>/` (`code.html`, `screen.png`). **Thiết kế là nguồn sự thật về giao diện; API/policy là nguồn sự thật về dữ liệu và quyền.**

## Quy trình cho mỗi màn hình
1. Xem `screen.png` + `code.html`, liệt kê: component dùng lại được, dữ liệu cần từ API, trạng thái (loading/empty/error/403), biến thể theo role.
2. Tách thành component React TypeScript nhỏ trong `frontend/src/components/<nhóm>/`; trang trong `frontend/src/pages/`. Dùng lại component sẵn có (`ProbabilityGauge`, `SignalList`, `ImageHeatmapViewer`, `DocumentSpansViewer`, `ChatPanel`, `SafeMarkdown`) thay vì viết lại.
3. Thay dữ liệu mẫu bằng TanStack Query + Zod schema; mọi response được parse bằng Zod.
4. Thêm đủ trạng thái: skeleton, empty, lỗi, không có quyền (`RoleGate`/`can()`), mất kết nối.
5. Viết test (Vitest + Testing Library; Playwright cho luồng chính) + axe.

## Bắt buộc để qua được CSP & bảo mật
- **Gỡ mọi thứ Stitch nhúng ngoài**: `<script src="https://cdn.tailwindcss.com">`, script inline, `<link>` Google Fonts, ảnh từ URL ngoài, `onclick=` inline. Dùng **Tailwind v4 build-time** (token màu/bo góc đưa vào `@theme`), **font Inter tự host** (`/fonts`, có subset tiếng Việt), icon bằng `lucide-react`, ảnh minh hoạ nhúng cục bộ.
- Không `dangerouslySetInnerHTML` với dữ liệu người dùng/LLM; Markdown qua `SafeMarkdown`.
- CSP của Nginx không được nới (`unsafe-inline`, `unsafe-eval` bị cấm); chạy `npm run check:bundle` + test CSP.
- Không để secret, token hay URL nội bộ trong bundle; access token chỉ trong bộ nhớ.
- Ẩn/hiện hành động theo quyền phía UI **chỉ là UX**; server vẫn là nơi quyết định.

## Chất lượng giao diện
- Giữ đúng token thiết kế (màu, bo góc, khoảng cách) từ `S00-shell`; hỗ trợ dark/light; responsive 390/768/1440.
- Không dựa vào màu để truyền nghĩa (kèm icon + chữ); focus ring rõ; điều hướng bàn phím; `aria-*` cho lịch, menu ngữ cảnh, dialog, SSE live region.
- Văn bản UI nằm trong `src/i18n/vi.ts` (không hard-code chuỗi trong JSX).
- Hiệu năng: route lazy-load, virtualized list cho bảng dài, debounce tìm kiếm, tránh re-render lịch khi kéo thả.

## Bảng ánh xạ màn hình → phase
| Mã | Màn hình | Phase |
|---|---|---|
| S00 | Design system & App shell | 2 |
| S01, S02 | Auth, Hồ sơ & Bảo mật | 3 (OAuth: 4) |
| S03 | Workspace & thành viên | 5 |
| S04, S05 | Campaign, Lịch | 6 |
| S06 | Quản lý tài liệu | 7 |
| S07 | Tác vụ & Thông báo | 8 |
| S08, S09 | Kết quả ảnh / tài liệu (+ so sánh, đề xuất) | 9 |
| S10 | Đối chiếu đạo văn | 10 |
| S11 | Duyệt & khiếu nại | 11 |
| S12, S13 | Chia sẻ/Xuất, Developer | 12 |
| S14 | Admin & thống kê | 13 |

## Khi thiết kế thiếu hoặc mâu thuẫn với backend
Không tự bịa API. Ghi vào `docs/v2/design-gaps.md` (màn hình, vấn đề, đề xuất) và hỏi lại người dùng.
