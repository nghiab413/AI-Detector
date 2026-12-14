# PROMPT B — Cập nhật `AGENTS.md`, specs, tech-stack cho v2

Đọc `docs/v2/_context-v2.md`, `docs/v2/00-repo-audit.md`, `AGENTS.md`, `docs/tech-stack.md`, `docs/specs/*`. Chỉ sửa **tài liệu**, không sửa code.

1. **`AGENTS.md`**: giữ cấu trúc cũ nhưng cập nhật: tổng quan v2; sơ đồ kiến trúc (thêm mailpit, worker hai hàng đợi `analysis` & `default`); cây thư mục mới (`routes/ controllers/ services/ repositories/ models/ schemas/ workers/ forensics/ similarity/ core/policy.py`); **quy tắc 4 tầng** và lệnh `make lint` có import-linter; quy tắc RBAC (mọi endpoint phải khai báo permission, deny-by-default); quy tắc "không còn phát hiện chỉnh sửa"; quy tắc Stitch → React; danh sách phase v2.
2. **`docs/tech-stack.md`**: thêm `import-linter`, `aiosmtplib` + Mailpit, `authlib` (hoặc httpx thuần) cho OAuth, `qrcode` + `reportlab` (hoặc `weasyprint`), `openpyxl`, `imagehash`, `datasketch`/tự cài winnowing, `pg_trgm`, thư viện lịch (FullCalendar hoặc tự dựng với `@dnd-kit`), `react-hook-form`. Với mỗi lib: phiên bản ghim, lý do, rủi ro bảo mật.
3. **`docs/specs/`**: cập nhật 01–09 theo v2 — thêm các file mới `10-rbac-policy.md`, `11-workspace-campaign.md`, `12-documents-versions.md`, `13-similarity-spec.md`, `14-review-appeal.md`, `15-sharing-export-api.md`, `16-notifications-admin-audit.md`, `17-calendar.md`. `05-detection-spec.md` phải gỡ trục manipulation và mô tả trục `similarity`.
4. Cập nhật `docs/specs/09-traceability.md` (yêu cầu → phase v2 → test).
5. Liệt kê mâu thuẫn/câu hỏi mở cần tôi quyết định.
