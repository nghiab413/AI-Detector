# Đặc tả Kiểm duyệt, Gắn cờ, Ghi chú & Kháng cáo — AIDetector v2 (`docs/specs/14-review-appeal.md`)

## 1. Máy trạng thái Bài nộp (Submission State Machine)

```mermaid
stateDiagram-v2
    [*] --> submitted : Author tải tệp & /complete
    submitted --> scanning : worker-analysis bắt đầu chạy
    scanning --> flagged : AI >= ai_flag_threshold HOẶC Sim >= sim_flag_threshold
    scanning --> pending_review : Cả AI & Sim dưới ngưỡng gắn cờ
    pending_review --> approved : Reviewer duyệt (approved)
    pending_review --> rejected : Reviewer từ chối (rejected + lý do bắt buộc)
    flagged --> approved : Reviewer duyệt sau xác minh
    flagged --> rejected : Reviewer từ chối (+ lý do bắt buộc)
    rejected --> appealed : Author gửi kháng cáo (+ minh chứng tùy chọn)
    appealed --> approved : Reviewer chấp nhận kháng cáo [is_final = true]
    appealed --> rejected : Reviewer bác kháng cáo [is_final = true]
```

### Quy tắc chuyển trạng thái bắt buộc
- Chuyển trạng thái bất hợp lệ (ví dụ: gửi kháng cáo khi đang `approved` hoặc `pending_review`; Reviewer duyệt lại bài đã `is_final = true`) trả về **`409 Conflict`** (`INVALID_STATE_TRANSITION` / `SUBMISSION_FINALIZED`).
- **Trạng thái cuối (`is_final = true`)**: sau khi kháng cáo được giải quyết (`approved` hoặc `rejected`), bài nộp bị khóa cứng không cho nộp thêm phiên bản, không cho gửi kháng cáo lần 2, không cho Reviewer thông thường sửa quyết định.
- **Ngoại lệ quản trị (Admin Override)**: chỉ `system_role = admin` mới có thể mở khóa/điều chỉnh bài `is_final` trong tình huống khẩn cấp, bắt buộc nhập lý do (`reason ≥ 20 ký tự`) và tự động ghi `audit_logs` (`action="admin.override_final_decision"`).

---

## 2. Hàng đợi Kiểm duyệt (Review Queue)

- Endpoint `GET /workspaces/{ws_id}/review-queue` (chỉ `reviewer`) hiển thị các bài cần xử lý với bộ lọc:
  - `status`: `flagged` (mặc định ưu tiên đầu), `appealed`, `pending_review`, `approved`, `rejected`.
  - `campaign_id`, `ai_min`, `sim_min`, `is_late`, `has_cross_author_duplicate`.
  - Sắp xếp theo độ ưu tiên (`appealed` → `flagged` cao điểm → `pending_review` cũ nhất).
- Mỗi quyết định trong `POST /documents/{doc_id}/reviews`:
  - Lưu bản ghi bất biến vào bảng `reviews` kèm snapshot `ai_score_snapshot`, `similarity_score_snapshot` tại thời điểm duyệt.
  - Khi `decision = 'rejected'`: trường **`reason` bắt buộc** (`10..2000` ký tự); thiếu lý do trả **`422 Unprocessable Entity`**.
  - Kích hoạt đồng thời: cập nhật `documents.submission_status`, tạo thông báo (`notifications`) + email (queue `default`) gửi Author, bắn sự kiện webhook `review.decided`, ghi `audit_logs`.

---

## 3. Ghi chú gắn vị trí (`review_notes`)

- Hỗ trợ 3 loại neo (`anchor_type`):
  1. `text_offset`: `{ "start": int, "end": int }` (đoạn văn cụ thể trong PDF/DOCX).
  2. `image_bbox`: `{ "x": float, "y": float, "w": float, "h": float }` (tọa độ chuẩn hóa `0.0..1.0` trên ảnh).
  3. `general`: nhận xét chung toàn bài.
- **Phân biệt phạm vi hiển thị (`visibility`) — BẢO MẬT NGHIÊM NGẶT**:
  - `internal`: **chỉ `reviewer` trong workspace thấy** (dùng để trao đổi nội bộ giữa các giảng viên/người kiểm duyệt). Tầng `repositories/` tự động loại bỏ hoàn toàn bản ghi `internal` khi `scope.workspace_role != 'reviewer'`.
  - `author_visible`: hiển thị cho cả `reviewer` và `author` (chủ bài nộp). `author` có thể gửi ghi chú phản hồi với `visibility = 'author_visible'` (không bao giờ tạo hoặc đọc được `internal`).

---

## 4. Quy trình Kháng cáo (`appeals` & `appeal_attachments`)

1. **Điều kiện tạo kháng cáo (`POST /documents/{doc_id}/appeals`)**:
   - Người gọi phải là `owner_id` (Author) của tài liệu.
   - `documents.submission_status == 'rejected'` và `is_final == false`.
   - Chưa có bản ghi `appeals` cho chu kỳ từ chối (`review_id`) hiện tại (`UNIQUE (review_id)`).
   - Bắt buộc giải trình lý do (`reason`, `20..4000` ký tự).
2. **Đính kèm minh chứng gốc (`appeal_attachments`)**:
   - Author được tải lên tối đa 5 tệp minh chứng (ví dụ: bản nháp trước đó, ảnh chụp lịch sử soạn thảo, tệp gốc trước nén, `JPEG/PNG/WebP/PDF/DOCX`, mỗi tệp ≤ 20 MB) qua presigned PUT của RustFS + kiểm tra magic bytes trong worker.
3. **Giải quyết kháng cáo (`POST /appeals/{appeal_id}/resolve`)**:
   - Chỉ `reviewer` thực hiện; nhập `decision` (`approved` | `rejected`) và `resolution_note` bắt buộc.
   - Trong cùng transaction: cập nhật `appeals.status`, cập nhật `documents.submission_status` và đặt **`documents.is_final = true`**, ghi `audit_logs`, gửi thông báo + email tới Author và bắn webhook `appeal.resolved`.
