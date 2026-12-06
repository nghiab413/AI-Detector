# PHASE 14 — Hardening, E2E, hiệu năng, phát hành

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/security-review.md`, `docs/threat-model.md`. Lập kế hoạch và chờ duyệt.

## Việc phải làm
1. **Rà soát bảo mật v2**: cập nhật `docs/threat-model.md` (STRIDE) cho: OAuth, reset password, workspace/invite, RBAC, share link, API key, webhook (SSRF), export PDF/CSV, SSE realtime, similarity (rò rỉ chéo workspace); cập nhật `docs/security-review.md` (đạt/không đạt/ngoại lệ).
2. **Ma trận pentest tự động** mở rộng `tests/security/`: IDOR toàn bộ endpoint (user/workspace/role × endpoint), leo thang đặc quyền (author→reviewer), JWT/refresh/OAuth state, invite code brute-force, share-link abuse, API key scope, SSRF, CSV injection, prompt injection (bài nộp, ghi chú, chatbot, advisor), upload độc hại, SSE abuse, CORS/CSRF, rate-limit bypass (`X-Forwarded-For`).
3. **Quét tự động**: bandit, pip-audit, npm audit, trivy (image+config), gitleaks (lịch sử), kiểm tra bundle FE không chứa secret, kiểm tra CSP không `unsafe-inline` sau khi tích hợp Stitch.
4. **Kiểm tra kiến trúc**: import-linter xanh; không route nào chứa SQL/AI; mọi endpoint có khai báo permission (test quét routes).
5. **E2E Playwright** các hành trình: (a) đăng ký → xác minh email (Mailpit) → tạo workspace → mời bằng mã → (b) tạo campaign từ Lịch → author nộp 3 tệp (có 1 trùng hash) → job realtime → vượt ngưỡng → flagged → reviewer reject → author khiếu nại → chốt; (c) nộp v2 và so sánh điểm; (d) tạo share link có mật khẩu/hạn, xuất PDF + xác thực QR; (e) thùng rác/khôi phục/xoá vĩnh viễn + phím tắt; (f) OAuth giả lập; (g) admin đổi System Settings + xem audit. Kèm axe (WCAG AA), kiểm tra responsive (mobile/tablet/desktop).
6. **Hiệu năng & ổn định**: load test nhẹ (k6/locust) cho login, upload đa tệp, SSE đồng thời, similarity trên 1.000 tài liệu; chaos nhẹ (tắt Redis/RustFS/DeepSeek/SMTP giữa chừng → lỗi được xử lý, không rò dữ liệu, job phục hồi).
7. **Vận hành**: backup/restore PostgreSQL + RustFS có kiểm thử khôi phục, cron dọn (trash, token hết hạn, pending, webhook deliveries cũ), xoay vòng secret (JWT `kid`, OAuth, webhook, API key), healthcheck/readiness cho worker, giới hạn tài nguyên, hướng dẫn Let's Encrypt, `docs/runbook.md` cập nhật (OAuth app, SMTP).
8. **Tài liệu & phát hành**: `README.md` (cài đặt, kiến trúc 4 tầng, biến môi trường, demo), `docs/api/` (OpenAPI công khai), `CHANGELOG.md` `[2.0.0]`, **bảng giới hạn đã biết** (AI detector, ELA, similarity, false-positive), `docs/specs/09-traceability.md` ánh xạ yêu cầu→test xanh.

## DoD
- `make release-check` xanh (lint, import-linter, test, quét bảo mật, e2e).
- Không còn mục "không đạt" mức cao/nghiêm trọng trong `docs/security-review.md`.
- Người mới clone repo chạy được bằng `.env.example` + script secrets + `make up`, đăng nhập thử bằng dữ liệu seed (`make seed-dev`: admin, reviewer, author, member, guest + workspace + campaign mẫu).
