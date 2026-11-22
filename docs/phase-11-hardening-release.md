# PHASE 11 — Rà soát bảo mật, kiểm thử toàn diện, phát hành

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các file liên quan trong `docs/specs/`. Chỉ làm **đúng phase này**.

## Mục tiêu
Chứng minh hệ thống không rò rỉ dữ liệu và sẵn sàng triển khai.

## Nhiệm vụ
1. **Rà soát bảo mật theo `06-security-spec.md`**: đối chiếu từng mục, ghi kết quả vào `docs/security-review.md` (đạt/không đạt/ngoại lệ có lý do).
2. **Quét tự động**: `bandit`, `pip-audit`, `npm audit`, `trivy` (image + cấu hình), `gitleaks` (kể cả lịch sử Git), kiểm tra header Nginx, quét cổng mở từ host. Sửa hoặc ghi nhận mọi phát hiện.
3. **Kiểm tra rò rỉ bí mật**: tìm key DeepSeek/JWT secret/credential RustFS trong: bundle frontend, image Docker (`docker history`, layer), log, response lỗi, biến môi trường của container không liên quan, DB dump. Tự động hoá bằng test với giá trị canary.
4. **Nginx production**: TLS cấu hình chuẩn (TLS 1.2+/1.3, cipher hiện đại, OCSP stapling nếu dùng cert thật), HSTS preload tuỳ chọn, rate limit theo route (auth chặt hơn), chặn user-agent/method bất thường, log truy cập không chứa token/query nhạy cảm, tài liệu hoá việc thay cert thật (Let's Encrypt).
5. **Vận hành**: xoay vòng secret (JWT key rotation với `kid`, đổi key DeepSeek không downtime), backup/restore PostgreSQL và RustFS (có kiểm thử khôi phục), migration an toàn, healthcheck/readiness, giới hạn tài nguyên, chính sách TTL/xoá dữ liệu, quyền riêng tư (điều khoản, xoá tài khoản xoá sạch kể cả object).
6. **Test tổng thể**: chạy toàn bộ test backend + frontend + E2E; kiểm tra coverage backend ≥ 85% (module auth, storage, phân quyền ≥ 95%); test tải nhẹ (k6/locust) cho login, upload, SSE đồng thời; test hỗn loạn nhẹ (tắt RustFS/Redis/DeepSeek giữa chừng → lỗi được xử lý đẹp, không rò dữ liệu).
7. **Test thâm nhập tự viết** (script): IDOR toàn bộ endpoint (ma trận user A/B × endpoint), JWT tampering, refresh reuse, presigned URL abuse, upload độc hại, prompt injection, SSE abuse, CORS/CSRF, rate-limit bypass bằng header giả (`X-Forwarded-For`).
8. Tài liệu: `README.md` gốc (cài đặt, chạy, biến môi trường, kiến trúc), `docs/runbook.md`, `docs/threat-model.md` cập nhật, `CHANGELOG.md`, hướng dẫn demo, bảng **giới hạn đã biết của bộ phát hiện** (viết trung thực).
9. Cập nhật `docs/specs/09-traceability.md`: mọi yêu cầu đều ánh xạ tới test đã chạy xanh.

## Definition of Done
- Một lệnh `make release-check` chạy toàn bộ: lint, type-check, test, quét bảo mật, e2e → xanh.
- `docs/security-review.md` không còn mục "không đạt" mức cao/nghiêm trọng.
- Người mới clone repo chạy được bằng `cp .env.example .env` + tạo secrets theo README + `make up`.
