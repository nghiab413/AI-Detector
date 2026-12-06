# AI-Detector v2 — Bộ prompt chuyển hướng thành nền tảng web kiểm duyệt bài nộp

Dựa trên repo hiện có: https://github.com/nghiab413/AI-Detector (nhánh `main`, commit `11d44b8`).

## Thứ tự thực hiện
| Bước | File | Dùng cho |
|---|---|---|
| A | `stitch/00-design-system.md` → `stitch/S01…S14` | **Google Stitch**: tạo toàn bộ giao diện trước |
| B | `00-update-agents-specs.md` | Antigravity: cập nhật `AGENTS.md`, specs, tech-stack theo v2 |
| C | `phases/phase-01 … phase-14` (+ `phase-02.1` chèn sau phase 02) | Antigravity: chạy lần lượt, mỗi phase một phiên |
| D | `stitch/INTEGRATION.md` | Quy tắc chuyển HTML của Stitch thành React (mọi phase có FE đều tham chiếu) |

`_context-v2.md` là bối cảnh chung (đọc đầu tiên trong mọi phase). `00-repo-audit.md` là kết quả đọc repo.

## Cách dùng với Antigravity
1. Copy cả thư mục `docs/v2/` vào `docs/v2/` của repo.
2. Mỗi phase: mở phiên mới, dán nội dung file phase, yêu cầu agent **lập kế hoạch trước và chờ bạn duyệt** rồi mới code.
3. Chỉ chuyển phase khi `make test` xanh và `docker compose up` chạy được. Commit một phase = một PR/commit.

## Cách dùng với Stitch
1. Dán `stitch/00-design-system.md` trước để khoá phong cách, sau đó mỗi màn hình một prompt (`S01…S14`), cùng một project để giữ nhất quán.
2. Với mỗi màn: xuất HTML/CSS (+ ảnh chụp) vào `frontend/design/stitch/<mã-màn>/` (`code.html`, `screen.png`).
3. Phase FE trong Antigravity sẽ đọc thư mục đó và chuyển thành React theo `stitch/INTEGRATION.md`.
> Prompt Stitch viết bằng tiếng Anh (cho kết quả ổn định hơn) nhưng yêu cầu toàn bộ chữ trên UI bằng **tiếng Việt**.

## 14 phase
**2.1 (bổ sung): Đa ngôn ngữ Việt ↔ Anh — chạy ngay sau Phase 2.**

1 Dọn nền & refactor 4 tầng · 2 Schema v2, RBAC, mailer · 3 Auth v2 & hồ sơ · 4 OAuth Google/Facebook · 5 Workspace · 6 Chiến dịch & Lịch · 7 Tài liệu, phiên bản, thùng rác · 8 Job queue, realtime, thông báo · 9 Lõi AI v2, giải thích & đề xuất chỉnh sửa · 10 Đối chiếu đạo văn · 11 Kiểm duyệt & khiếu nại · 12 Chia sẻ, xuất báo cáo, API key, webhook · 13 Quản trị, thống kê, audit, cấu hình · 14 Hardening, E2E, phát hành

## Phase 2.1 (i18n) nên chạy khi nào?
- **Khuyến nghị: ngay sau Phase 2** (khi vừa có App shell + khung frontend). Khi đó hạ tầng i18n, bộ chuyển ngôn ngữ, `Intl`, template email/catalog lỗi được dựng một lần; các phase 3–14 chỉ việc dùng `t()` nên không phải sửa lại hàng trăm chuỗi. Nhớ thêm vào `AGENTS.md`: *mọi chuỗi hiển thị phải qua i18n*.
- **Nếu đã chạy quá Phase 2**: chạy **ngay trước Phase 14** (sau Phase 13) để phase 14 hardening/E2E kiểm thử luôn cả hai ngôn ngữ. Đừng chạy sau Phase 14.
