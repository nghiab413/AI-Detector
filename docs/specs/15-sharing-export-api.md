# Đặc tả Chia sẻ Bảo mật, Xuất Báo cáo, API Keys & Webhooks — AIDetector v2 (`docs/specs/15-sharing-export-api.md`)

## 1. Secure Public Links (`/r/{token}`)

Cho phép Reviewer (hoặc Author trên bài của mình nếu workspace bật) chia sẻ báo cáo AI & Similarity cho người ngoài không có tài khoản mà vẫn kiểm soát chặt bảo mật.

- **Sinh & Lưu token**: sinh ≥ 256-bit ngẫu nhiên (`secrets.token_urlsafe(32)`), hiển thị URL đầy đủ đúng 1 lần lúc tạo; DB (`share_links`) chỉ lưu **`SHA-256(token)`**.
- **Tùy chọn bảo vệ**:
  - `expires_at` (bắt buộc, tối đa 90 ngày).
  - `password` (tùy chọn — lưu băm **Argon2id**; endpoint kiểm mật khẩu rate-limit 5 lần sai / 15 phút / IP+token).
  - `max_views` (tùy chọn `1..1000` — tăng nguyên tử bằng `UPDATE ... WHERE view_count < max_views RETURNING *` chống race condition).
  - `anonymize_author` (mặc định `true` — che tên, email tác giả và tên tệp gốc nếu chứa PII).
  - `include_similarity` (tùy chọn hiển thị kèm trục tương đồng — vẫn giữ nguyên tắc ẩn nguồn bài khác).
- **Bảo vệ nội dung đầu ra**:
  - **Không bao giờ** trả nhánh EXIF `sensitive` (GPS/serial), ghi chú `internal` hay đường dẫn tệp nội bộ.
  - Gắn bắt buộc header **`X-Robots-Tag: noindex, nofollow`** và **`Cache-Control: no-store, private`**.
  - Thu hồi tức thì qua `DELETE /documents/{doc_id}/share-links/{id}` (đặt `revoked_at = NOW()`).

---

## 2. Xuất Báo cáo PDF + QR xác thực (`/verify/{code}`) & CSV / XLSX

Mọi tác vụ xuất chạy bất đồng bộ qua hàng đợi **`default`** (`worker-default`) để không nghẽn API và không chặn phân tích AI.

### 2.1 Báo cáo PDF + Mã QR xác thực
- Sinh bằng **`reportlab`** với bộ font TTF tiếng Việt nhúng cục bộ trong image; escape toàn bộ dữ liệu động bằng `xml.sax.saxutils.escape` trước khi đưa vào `Paragraph`.
- Nội dung PDF gồm: thông tin đợt nộp/bài nộp, **điểm AI (`ai_probability`)**, `confidence`, bảng tín hiệu AI + ảnh ELA (nếu là ảnh), điểm & danh sách nguồn **Tương đồng (`similarity_score`)** tách biệt, quyết định kiểm duyệt (nếu có), nhãn *"Ước lượng xác suất, không phải bằng chứng pháp lý"*, mã SHA-256 của tệp gốc & tệp PDF, và **mã QR** (`qrcode`) trỏ về `https://<host>/verify/{verify_code}`.
- **Cơ chế xác thực (`/public/verify/{code}`)**:
  - `verify_code` được sinh kèm chữ ký `HMAC-SHA256(pdf_qr_hmac_secret, f"{export_id}:{pdf_sha256}:{created_at}")` lưu ở `export_artifacts`.
  - Trang công khai `/verify/{code}` kiểm tra tính hợp lệ chữ ký bằng `hmac.compare_digest` và trả về trạng thái xác thực (hợp lệ / đã hết hạn / không tồn tại), ngày xuất, mã rút gọn tài liệu, `ai_probability`, `similarity_score` và `pdf_sha256` để người kiểm tra đối chiếu file PDF (không lộ nội dung bài viết).

### 2.2 Xuất bảng tổng hợp CSV & XLSX
- Hỗ trợ xuất danh sách nộp bài & điểm số theo Campaign hoặc Workspace ra `.csv` (UTF-8 kèm BOM `\ufeff` để Excel hiển thị chuẩn dấu tiếng Việt) và `.xlsx` (`openpyxl`).
- **Chống CSV/Excel Formula Injection (BẮT BUỘC)**:
  - Hàm `sanitize_spreadsheet_cell(value)` kiểm tra mọi giá trị chuỗi (sau khi lstrip khoảng trắng); nếu bắt đầu bằng `=`, `+`, `-`, `@`, `\t`, hoặc `\r` → chèn tiền tố `'` (nháy đơn).
  - Giới hạn tối đa **10.000 dòng / lần xuất**; file xuất lưu tạm trên RustFS với TTL 24 giờ và tải về qua presigned GET ≤ 2 phút (`Content-Disposition: attachment`).

---

## 3. Personal API Keys (`Bearer ak_...`)

- **Định dạng**: `ak_<8-char-prefix>_<32-byte-urlsafe-secret>`. Chỉ trả về nguyên vẹn **đúng 1 lần** khi tạo; DB (`api_keys`) lưu `key_prefix` và `SHA-256(full_key)`.
- **Phạm vi & Thời hạn**:
  - Bắt buộc chọn `scopes` (ví dụ: `documents:read`, `documents:write`, `analyses:read`, `similarity:read`, `reviews:read`, `exports:create`).
  - Bắt buộc có `expires_at` (tối đa 365 ngày).
  - **Ràng buộc thừa kế quyền**: quyền thực thi của API Key luôn là `effective = key.scopes ∩ current_owner_permissions(workspace)` — không bao giờ vượt quá vai trò hiện tại của chủ key.
- **Rate Limit riêng**: bucket Redis tách biệt theo `api_key_id` (mặc định 120 req/phút, có thể chỉnh trong `system_settings`). Mọi thao tác tạo/thu hồi API Key đều ghi `audit_logs`.

---

## 4. Webhooks (Chống SSRF + Chữ ký HMAC-SHA256)

### 4.1 Sự kiện hỗ trợ
`submission.created`, `analysis.completed`, `analysis.failed`, `similarity.completed`, `submission.flagged`, `review.decided`, `appeal.created`, `appeal.resolved`.

### 4.2 Phòng thủ SSRF nhiều lớp (BẮT BUỘC lúc đăng ký VÀ lúc gửi)
1. Chỉ chấp nhận URL **`https://`** cổng `443`, cấm thông tin đăng nhập trong URL (`user:pass@`).
2. Phân giải DNS (`A` và `AAAA`); từ chối nếu bất kỳ địa chỉ nào rơi vào dải nội bộ/đặc biệt (`127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.0.0/16`, `100.64.0.0/10`, `0.0.0.0/8`, `::1`, `fc00::/7`, `fe80::/10`, IPv4-mapped IPv6 `::ffff:0:0/96`, multicast/reserved).
3. **Resolve-and-pin**: mở kết nối TLS trực tiếp tới IP công khai đã kiểm tra với SNI/Host gốc (triệt tiêu DNS rebinding).
4. **Cấm Redirect (`follow_redirects=False`)**, timeout kết nối 3s / đọc 10s, cắt phần thân phản hồi lưu log ở 512 ký tự.

### 4.3 Ký Payload & Cơ chế Retry
- `signing_secret` được mã hóa bằng `webhook_secret_key` khi lưu trong DB (`signing_secret_encrypted`).
- Header gửi kèm:
  - `X-AIDetector-Event`: tên sự kiện
  - `X-AIDetector-Delivery`: `event_id` (UUID chống xử lý trùng phía nhận)
  - `X-AIDetector-Timestamp`: Unix timestamp giây
  - `X-AIDetector-Signature`: `t=<ts>,v1=<HMAC-SHA256(signing_secret, f"{ts}.{raw_body}")>`
- **Retry với exponential backoff** trên `worker-default`: tối đa 5 lần (`30s`, `2m`, `10m`, `1h`, `6h`) khi lỗi mạng hoặc HTTP `5xx`/`429`; ghi đầy đủ lịch sử từng lần gửi vào `webhook_deliveries` và cho phép Reviewer bấm gửi lại thủ công (manual replay).
