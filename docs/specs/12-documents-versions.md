# Đặc tả Documents, Versions, Folders, Tags, Dedupe, Trash & Hotkeys — AIDetector v2 (`docs/specs/12-documents-versions.md`)

## 1. Mô hình `documents` ↔ `document_versions`

- Mỗi bài nộp logic là một bản ghi **`documents`** gắn với `workspace_id`, `campaign_id` (tùy chọn), `folder_id` (tùy chọn) và `owner_id`.
- Mỗi lần Author nộp tệp đầu tiên hoặc nộp bản chỉnh sửa mới sẽ tạo một **`document_versions`** mới với `version_no = 1, 2, 3, ...` và cập nhật `documents.current_version_id`.
- **Upload đa tệp**: `POST /workspaces/{ws_id}/documents/upload-init` hỗ trợ khởi tạo theo lô (tối đa 20 tệp/lần) trả về danh sách `presigned PUT URL` (TTL ≤ 5 phút) với object key do server sinh `workspaces/{ws_id}/users/{user_id}/{uuid4}`.
- **Giới hạn cập nhật phiên bản**: Không cho phép tải thêm phiên bản mới khi `documents.is_final = true` hoặc `submission_status = 'approved'`.

---

## 2. Chống trùng lặp theo SHA-256 (Dedupe Rules)

Sau khi client tải tệp lên RustFS và gọi `/versions/complete`, backend/worker xác thực magic bytes, tính `SHA-256` trên nội dung nhị phân thực và áp dụng **đúng 2 quy tắc bảo mật**:

| Tình huống trùng `SHA-256` trong cùng Campaign | Hành vi hệ thống | Ràng buộc bảo mật & Lưu trữ |
|---|---|---|
| **Cùng Author + Cùng Campaign** (tệp đang tồn tại, không nằm trong Trash) | **CHẶN NGAY** với mã **`409 Conflict`** (`DUPLICATE_SUBMISSION_BY_SAME_AUTHOR`), xóa object tạm vừa tải lên RustFS. | Tránh spam nộp trùng và tốn quota phân tích DeepSeek. |
| **Khác Author + Cùng Campaign** | **CHẤP NHẬN** nộp bài bình thường; bật cờ nội bộ **`documents.has_cross_author_duplicate = true`**. | **1. Không bao giờ dùng chung physical object S3** (mỗi tác giả có `object_key` độc lập để xóa/purge không ảnh hưởng nhau). **2. Cờ trùng lặp chỉ hiển thị cho `reviewer`** (tuyệt đối ẩn với `author` để không tiết lộ danh tính hay sự tồn tại bài của người khác). |

---

## 3. Cây Thư mục (`folders`), Nhãn (`tags`) & Tìm kiếm đa tiêu chí

### 3.1 Thư mục lồng nhau (`folders`)
- Hỗ trợ cây thư mục theo workspace với **độ sâu tối đa 5 cấp** (`depth ∈ [0..5]`).
- **Chống vòng lặp (Cycle Guard)**: khi di chuyển thư mục `A` vào làm con của `B`, backend dùng truy vấn CTE đệ quy kiểm tra `B` không phải là `A` hoặc hậu duệ của `A`; nếu vi phạm trả **`400 Bad Request`** (`FOLDER_CYCLE_DETECTED`).
- Kiểm tra tổng độ sâu mới (`depth(B) + 1 + max_subtree_height(A) <= 5`), vượt quá trả **`400 Bad Request`** (`FOLDER_MAX_DEPTH_EXCEEDED`).
- Xóa thư mục: chuyển thư mục và các tài liệu con vào Trash (hoặc từ chối nếu chứa tài liệu `is_final` tùy quyền).

### 3.2 Nhãn (`tags`) & Tìm kiếm đồng bộ URL
- Nhãn thuộc phạm vi workspace (`UNIQUE (workspace_id, LOWER(name))`), giới hạn tối đa 20 nhãn/tài liệu.
- `GET /workspaces/{ws_id}/documents` hỗ trợ lọc kết hợp và đồng bộ hoàn toàn qua URL query string trên Frontend:
  - `q` (tìm theo tiêu đề/tên file dùng index `pg_trgm`)
  - `campaign_id`, `folder_id`, `tag_ids` (nhiều tag), `status` (`submission_status`), `is_late`
  - `ai_min`, `ai_max`, `sim_min`, `sim_max`, `has_duplicate` (chỉ có hiệu lực với `reviewer`)
  - `sort` (`created_at`, `updated_at`, `ai_probability`, `similarity_score`, `title`) + phân trang cursor/limit ổn định.

---

## 4. Thùng rác 30 ngày (Soft Delete, Restore & Permanent Purge)

1. **Xóa mềm (`DELETE /documents/{doc_id}`)**:
   - Không xóa ngay dữ liệu; đặt `deleted_at = NOW()` và `purge_after = NOW() + INTERVAL '<workspace.retention_days> days'` (mặc định 30 ngày).
   - Tài liệu trong Trash bị loại khỏi danh sách tìm kiếm mặc định, hàng đợi review và kết quả kiểm tra similarity mới.
2. **Khôi phục (`POST /trash/{doc_id}/restore`)**:
   - Xóa `deleted_at` và `purge_after` (nếu thư mục gốc đã bị xóa thì đưa về gốc workspace `folder_id = NULL`).
3. **Xóa vĩnh viễn (`DELETE /trash/{doc_id}/purge` & Cron tự động)**:
   - Chạy thủ công bởi chủ sở hữu/Reviewer hoặc tự động hằng ngày qua cron trên **`worker-default`** khi `purge_after <= NOW()`.
   - **Dọn sạch hoàn toàn**: xóa mọi `object_key` của tất cả `document_versions`, `extracted_text_key`, `ela_artifact_key`, `appeal_attachments` trên RustFS, xóa toàn bộ `document_fingerprints` và các bản ghi DB liên quan trong transaction; ghi `audit_logs`.

---

## 5. Thao tác Copy / Cut / Paste (Server-side Clipboard)

Endpoint `POST /workspaces/{ws_id}/documents/clipboard` nhận `{action: "copy" | "move", document_ids: [...], target_folder_id: UUID | null}`:
- **`move` (Cut/Paste)**: cập nhật `folder_id` của các tài liệu thuộc phạm vi quyền trong cùng workspace; chặn di chuyển sang workspace khác.
- **`copy` (Copy/Paste)**: nhân bản bản ghi `documents` & `document_versions` sang thư mục đích trong cùng workspace; **bắt buộc sao chép physical object trên RustFS (`copy_object`) sang `object_key` mới** để đảm bảo cô lập vòng đời xóa giữa bản gốc và bản sao. Không sao chép kết quả `reviews`/`appeals` cũ (bản sao bắt đầu trạng thái mới nếu được nộp vào campaign).

---

## 6. Trình quản lý Phím tắt Frontend (`HotkeyManager`)

- Đăng ký tập trung cho màn hình quản lý tài liệu (`S07`) và trình xem báo cáo (`S09`):
  - `Ctrl/Cmd + K` hoặc `/`: focus ô tìm kiếm nhanh.
  - `Ctrl/Cmd + C` / `Ctrl/Cmd + X` / `Ctrl/Cmd + V`: sao chép / cắt / dán tài liệu đang chọn.
  - `Delete` / `Backspace`: đưa tài liệu đang chọn vào Trash (có hộp thoại xác nhận).
  - `Escape`: đóng modal/drawer hoặc bỏ chọn.
  - `↑` / `↓` / `Enter`: di chuyển và mở chi tiết tài liệu trong danh sách.
  - `?`: mở bảng trợ giúp phím tắt.
- **Quy tắc an toàn UX bắt buộc**: `HotkeyManager` **tự động bỏ qua** mọi phím tắt đơn ký tự (`Delete`, `Backspace`, `/`, `?`, mũi tên) khi `document.activeElement` nằm trong `<input>`, `<textarea>`, `<select>` hoặc `[contenteditable="true"]` (có unit test Vitest xác minh).
