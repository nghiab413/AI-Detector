# PHASE 4 — RustFS, presigned URL, phân quyền

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các file liên quan trong `docs/specs/`. Chỉ làm **đúng phase này**.

## Mục tiêu
Lưu trữ object an toàn; trình duyệt tải lên/xuống trực tiếp qua presigned URL nhưng không thể truy cập dữ liệu người khác.

## Nhiệm vụ
1. Cấu hình RustFS trong compose (volume, healthcheck, credential admin riêng **chỉ** dùng để khởi tạo). Script khởi tạo: tạo bucket `uploads` (private, không public-read), tạo **service account/credential quyền tối thiểu** cho backend (chỉ bucket này), tắt/ẩn console khỏi Nginx.
2. `services/storage.py` (S3 client): `create_presigned_put`, `create_presigned_get`, `head_object`, `delete_object`, `get_object_stream`.
3. **Key do server sinh**: `users/{user_id}/{uuid4}`; tuyệt đối không dùng tên file client trong key; tên gốc chỉ lưu trong DB (đã làm sạch).
4. Presigned PUT: hết hạn ≤ 300s, ràng buộc `Content-Type` và `Content-Length` (dùng presigned POST với policy `content-length-range` nếu PUT không ép được kích thước), `checksum` nếu hỗ trợ.
5. Presigned GET: ngắn hạn (≤ 60–120s), `Content-Disposition: attachment`, `response-content-type` cố định; chỉ cấp sau khi kiểm tra `owner_id`.
6. **Vấn đề Host/endpoint**: URL phải ký với host công khai (qua Nginx `/storage/`), Nginx giữ nguyên `Host` khi proxy, không lộ hostname nội bộ `rustfs:9000`. Tài liệu hoá và test.
7. API: `POST /files/presign-upload` (validate tên, mime, size theo whitelist) → tạo bản ghi `files` trạng thái `pending`; `POST /files/{id}/complete` (HEAD object, kiểm tra size/etag, chuyển `uploaded`); `GET /files`, `GET /files/{id}`, `GET /files/{id}/download-url`, `DELETE /files/{id}` (xoá DB + object).
8. Dọn rác: job xoá file `pending` quá hạn và object mồ côi; vòng đời bucket (TTL cấu hình).
9. Hạn mức theo user (số file, dung lượng) để chống lạm dụng.

## Test bắt buộc
- Luồng thành công: presign → PUT thật lên RustFS (test tích hợp) → complete → download-url.
- **IDOR**: user B gọi `/files/{id}`, `download-url`, `complete`, `DELETE` trên file của A → **404**; không lộ qua thông báo lỗi khác nhau.
- Presigned URL: hết hạn → 403; đổi method; đổi key (path traversal `../`, `%2e%2e`, key của user khác); sai content-type; vượt size; tái sử dụng sau khi xoá.
- Truy cập bucket ẩn danh (không chữ ký) → bị từ chối; liệt kê bucket bị từ chối.
- `complete` khi chưa upload / size không khớp / gọi hai lần (idempotent) / race.
- Tên file độc hại: `../../x`, Unicode đảo chiều (RTLO), null byte, quá dài, ký tự điều khiển.
- Response API và log không chứa credential S3, endpoint nội bộ.

## Definition of Done
Test xanh; chứng minh bằng test rằng không user nào đọc/ghi được object ngoài `users/{own_id}/`.
