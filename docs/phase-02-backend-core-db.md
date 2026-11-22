# PHASE 2 — Backend core, PostgreSQL, Alembic

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các file liên quan trong `docs/specs/`. Chỉ làm **đúng phase này**.

## Mục tiêu
Nền tảng backend: cấu hình, DB, logging, xử lý lỗi, mô hình dữ liệu, migration.

## Nhiệm vụ
1. `core/config.py`: `pydantic-settings`, đọc secret từ file/env, dùng `SecretStr`, validate bắt buộc (app không khởi động nếu thiếu secret hoặc secret yếu), tách `dev/test/prod`.
2. `db/`: engine async, session dependency, Alembic + migration đầu tiên cho toàn bộ bảng trong `03-data-model.md` (ràng buộc, index, FK, `owner_id`).
3. Models SQLAlchemy + Pydantic schemas tách biệt (không trả model ORM ra ngoài; schema response **không** chứa `password_hash`, token hash, đường dẫn nội bộ).
4. `core/logging.py`: structlog JSON, request-id, **bộ lọc che** Authorization, cookie, password, api key, token; không log body.
5. Exception handler thống nhất theo `04-api-spec.md`: không lộ stacktrace/SQL/đường dẫn; lỗi validation trả đúng định dạng.
6. Middleware: request-id, giới hạn kích thước body, bắt timeout, CORS chặt (chỉ origin cho phép; thực tế đi qua nginx cùng origin).
7. `audit_logs` service (ghi sự kiện bảo mật: đăng nhập, thất bại, thu hồi token, xoá dữ liệu).

## Test bắt buộc
- Config: thiếu secret → fail khởi động; secret ngắn → fail; `repr(settings)` không lộ secret.
- Migration lên/xuống sạch; ràng buộc DB hoạt động (unique email không phân biệt hoa thường, FK, NOT NULL).
- Lỗi 500 cố ý → response không chứa stacktrace; log không chứa bí mật (test bằng chuỗi canary).
- Validation Pydantic: kiểu sai, thiếu trường, trường thừa (`extra=forbid`), chuỗi quá dài.

## Definition of Done
`make migrate && make test` xanh; coverage phase ≥ 85%.
