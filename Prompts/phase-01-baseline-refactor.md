# PHASE 1 — Dọn nền, gỡ phát hiện chỉnh sửa, refactor 4 tầng

Đọc `docs/v2/_context-v2.md`, `docs/v2/00-repo-audit.md`, `AGENTS.md`. Chỉ làm đúng phase này; **lập kế hoạch và chờ tôi duyệt trước khi code**.

## Mục tiêu
Đưa code hiện tại về nền v2 sạch: bỏ trục chỉnh sửa, tách 4 tầng, giữ toàn bộ test xanh.

## Việc phải làm
1. **Gỡ phát hiện chỉnh sửa**: xoá `forensics/copy_move.py`, `double_jpeg.py`, `noise.py`, `MetadataEditSignal`; trong `pipeline.py` chỉ còn `AiMetadataSignatureSignal`, `C2paSignal`, `ElaSignal`, `FrequencySpectrumSignal`. Gỡ trục `manipulation` khỏi `aggregator.py`, `scoring.py`, `document_scoring.py`, `doc_signals.py` (bỏ tracked-changes như tín hiệu chỉnh sửa; vẫn đọc làm metadata thông tin). Schema/API: bỏ `manipulation_probability`, `target_axis` chỉ còn `ai`. Giữ `ela` nhưng đổi `evidence` sang diễn đạt "mức lỗi nén phục vụ ước lượng AI".
2. **Migration `0002`**: drop `analyses.manipulation_probability`; xoá `analysis_signals` có trục manipulation; ràng buộc `target_axis='ai'`; nâng `algorithm_version` lên `2.0` (invalidate cache `analysis_cache`).
3. **Refactor 4 tầng** (xem mục 3 `_context-v2.md`): đổi `api/` → `routes/`; tạo `controllers/` và `repositories/`; chuyển SQL trong `services/*` sang `repositories/*` (`UserRepository`, `FileRepository`, `AnalysisRepository`, `ChatRepository`, `AuditRepository`, `RefreshTokenRepository`); service chỉ gọi repository. Mỗi route chỉ gọi một controller. Giữ nguyên hành vi/URL/test.
4. **Ràng buộc kiến trúc**: thêm `import-linter` contracts + test AST: `routes` không import `sqlalchemy`/`forensics`/`workers`/`aioboto3`/`httpx`; `services` không import `fastapi`; chỉ `repositories` import `sqlalchemy.select/insert/...`. Thêm vào `make lint`.
5. **Frontend**: bỏ gauge "% Chỉnh sửa", cập nhật Zod schema và test; chuẩn bị thư mục `frontend/design/stitch/` (gitkeep) và README ngắn.
6. Thêm service **Mailpit** vào compose (dev), chưa dùng.
7. Cập nhật `README.md`, `CHANGELOG.md` (mục `[2.0.0-dev]`).

## Test bắt buộc
- Toàn bộ test cũ (đã chỉnh) xanh; coverage ≥ 85%.
- Test migration lên/xuống trên dữ liệu có sẵn analysis v1.
- Test kiến trúc: cố tình thêm import vi phạm → `make lint` đỏ.
- Test: API không còn trả `manipulation_*`; pipeline ảnh chỉ chạy 4 tín hiệu AI; aggregator tất định, tổng trọng số chuẩn hoá khi thiếu tín hiệu.

## Definition of Done
`make lint && make test` xanh, `docker compose up` chạy, luồng upload→phân tích cũ vẫn hoạt động (không còn chỉnh sửa).
