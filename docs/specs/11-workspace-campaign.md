# Đặc tả Workspace & Campaign (Đợt nộp) — AIDetector v2 (`docs/specs/11-workspace-campaign.md`)

## 1. Workspace (Không gian làm việc)

### 1.1 Vòng đời & Thuộc tính
- Bất kỳ người dùng đã xác minh email đều có thể tạo Workspace mới; người tạo tự động trở thành thành viên với `role = 'reviewer'` và `is_owner = true`.
- `slug` duy nhất toàn cục (chỉ `a-z0-9-`, 3–80 ký tự), không nhận slug trùng các đường dẫn hệ thống (`admin`, `api`, `auth`, `public`, `r`, `verify`, `storage`).
- Thiết lập cấp Workspace:
  - `default_ai_flag_threshold` (mặc định `70`, phạm vi `0..100`).
  - `default_similarity_flag_threshold` (mặc định `40`, phạm vi `0..100`).
  - `allow_cross_workspace_matching` (mặc định `false` — opt-in cho kiểm tra tương đồng liên workspace, xem `13-similarity-spec.md`).
  - `retention_days` cho Trash (mặc định `30`, phạm vi `7..90`).

### 1.2 Quản lý thành viên & Bảo vệ Owner cuối cùng
- Một Workspace **luôn phải có ít nhất 1 Owner** (`is_owner = true` và `role = 'reviewer'`).
- Mọi thao tác xóa thành viên, tự rời workspace hoặc hạ vai trò từ `reviewer` xuống thấp hơn đều kiểm tra trong transaction (`SELECT ... FOR UPDATE` trên danh sách owner của workspace): nếu chỉ còn 1 Owner → trả **`409 Conflict`** (`LAST_OWNER_CANNOT_LEAVE`).
- **Chuyển quyền Owner (`POST /workspaces/{ws_id}/transfer-ownership`)**: chỉ Owner hiện tại thực hiện được; người nhận phải đang là thành viên `role = 'reviewer'` của cùng workspace; ghi `audit_logs`.

### 1.3 Cơ chế Mời thành viên (Email & Mã mời)
1. **Lời mời qua Email (`invite_type='email'`)**:
   - Sinh token ≥ 256-bit ngẫu nhiên, chỉ lưu `SHA-256(token)` trong `workspace_invites`, `max_uses = 1`, `expires_at = NOW() + 7 ngày`.
   - Enqueue email mời qua hàng đợi `default` (`worker-default` → Mailpit/SMTP).
   - Khi chấp nhận, tài khoản đăng nhập phải khớp email đích (`LOWER(user.email) == LOWER(target_email)`).
2. **Mã mời dùng chung (`invite_type='code'`)**:
   - Ví dụ mã lớp/nhóm dạng chuẩn hóa (entropy đủ mạnh ≥ 64-bit, chỉ lưu băm), cho phép cấu hình `role` (mặc định `author`, cấm tạo mã mời quyền `is_owner`), `max_uses` (1..500) và `expires_at`.
   - **Chống race condition khi chấp nhận mã mời**: tăng `use_count` nguyên tử bằng `UPDATE workspace_invites SET use_count = use_count + 1 WHERE token_or_code_hash = :h AND revoked_at IS NULL AND expires_at > NOW() AND use_count < max_uses RETURNING *`. Nếu 0 dòng cập nhật → trả **`409 Conflict`** (`INVITE_EXHAUSTED_OR_EXPIRED`).
   - Áp dụng rate limit chặt cho endpoint `/invites/accept` (10 lần/15 phút/IP+user) chống đoán mã.

---

## 2. Campaign (Đợt nộp bài)

### 2.1 Trạng thái & Máy trạng thái Campaign
```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> open : Reviewer mở đợt nộp
    open --> closed : Hết end_at hoặc Reviewer đóng thủ công
    closed --> open : Reviewer mở lại (kèm gia hạn end_at)
    closed --> archived : Lưu trữ (chỉ đọc)
    draft --> archived : Hủy bản nháp
```

### 2.2 Quy tắc Thời gian & Nộp muộn (UTC & Múi giờ)
- Mọi mốc thời gian (`start_at`, `deadline`, `end_at`) lưu **UTC (`TIMESTAMPTZ`)**; hiển thị theo múi giờ người dùng (mặc định `Asia/Ho_Chi_Minh`).
- **Ràng buộc bất biến** (kiểm tra ở cả Pydantic schema và PostgreSQL `CHECK`):
  $$ \text{start\_at} \le \text{deadline} \le \text{end\_at} $$
- **Hành vi khi Author tải tệp lên Campaign**:
  - `status != 'open'` → từ chối **`400 Bad Request`** (`CAMPAIGN_NOT_OPEN`).
  - `now < start_at` → từ chối **`400 Bad Request`** (`CAMPAIGN_NOT_STARTED`).
  - `start_at ≤ now ≤ deadline` → chấp nhận, `is_late = false`.
  - `deadline < now ≤ end_at`:
    - Nếu `allow_late_submission = true` → chấp nhận, tự động gắn **`is_late = true`**.
    - Nếu `allow_late_submission = false` → từ chối **`400 Bad Request`** (`CAMPAIGN_DEADLINE_PASSED`).
  - `now > end_at` → từ chối **`400 Bad Request`** (`CAMPAIGN_ENDED`).

### 2.3 Chính sách Tệp & Ngưỡng gắn cờ của Campaign
- `allowed_mime_types`: bắt buộc là tập con (`⊆`) whitelist hệ thống (`image/jpeg`, `image/png`, `image/webp`, `application/pdf`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document`).
- `max_file_size_mb`: bắt buộc `≤` giá trị `system_settings.max_upload_size_mb` (và không vượt trần `client_max_body_size` của Nginx).
- `ai_flag_threshold` (mặc định kế thừa từ workspace, thường `70%`) và `similarity_flag_threshold` (mặc định `40%`):
  - Sau khi `worker-analysis` hoàn tất cả AI & Similarity, nếu `ai_probability ≥ campaign.ai_flag_threshold` **HOẶC** `similarity_score ≥ campaign.similarity_flag_threshold` → chuyển `documents.submission_status` sang **`flagged`**; ngược lại chuyển sang **`pending_review`**.
- **Xung đột lịch đồng thời**: mỗi lần cập nhật lịch hoặc thông tin campaign tự động tăng `campaigns.version = version + 1` để phục vụ `ETag` / `If-Match` cho Calendar (chi tiết tại `docs/specs/17-calendar.md`).
