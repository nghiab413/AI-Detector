# Đặc tả Calendar Quản lý Đợt nộp — AIDetector v2 (`docs/specs/17-calendar.md`)

## 1. Mục tiêu & Chế độ hiển thị (Google Calendar-like)

Màn hình Calendar (`S06`) giúp Reviewer lập lịch, theo dõi chồng chéo giữa các đợt nộp (Campaigns) và giúp Author/Member nắm rõ hạn chót nộp bài trực quan.

- **4 chế độ xem chính**:
  1. **Tháng (Month View)**: lưới 7 cột (Thứ 2 → Chủ nhật), thanh sự kiện trải dài từ `start_at` đến `end_at`, ghim dấu mốc nổi bật cho **`deadline`** (khác biệt trực quan với vùng nộp muộn `deadline..end_at`).
  2. **Tuần (Week View)**: trục giờ theo ngày, phù hợp chỉnh chính xác giờ `deadline`/`end_at`.
  3. **Ngày (Day View)**: chi tiết toàn bộ mốc mở nộp, hạn chót và đóng nộp trong ngày.
  4. **Danh sách (Agenda View)**: danh sách sự kiện sắp tới theo trình tự thời gian (tối ưu cho thiết bị di động và trình đọc màn hình).
- **Thành phần bổ trợ**:
  - **Mini-calendar** ở sidebar để nhảy nhanh tới ngày/tháng.
  - **Bộ lọc**: lọc theo Workspace (nếu user thuộc nhiều workspace), trạng thái Campaign (`draft`, `open`, `closed`), và bật/tắt hiển thị các mốc phụ (`start_at`, `deadline`, `end_at`).
  - **Bấm vào sự kiện**: mở Drawer xem nhanh tiến độ nộp (số bài đã nộp, số bài `flagged`, số bài `late`, nút nhảy nhanh sang Campaign/Review Queue).

---

## 2. API & Hợp đồng Dữ liệu

### 2.1 `GET /api/v1/calendar/events`
- Query params: `from` (ISO-8601 UTC bắt buộc), `to` (ISO-8601 UTC bắt buộc, tối đa khoảng 93 ngày mỗi request), `workspace_id?`, `status?`, `tz?` (IANA timezone, mặc định lấy từ `users.timezone` = `Asia/Ho_Chi_Minh`).
- Chỉ trả các campaign thuộc những workspace mà người dùng hiện tại là thành viên (`scope` bắt buộc trong `repositories/`).
- Mỗi phần tử trả về gồm: `campaign_id`, `workspace_id`, `workspace_name`, `title`, `status`, `start_at`, `deadline`, `end_at`, `allow_late_submission`, `color`, `version`, `etag` (ví dụ `W/"campaign-<id>-v<version>"`), `can_edit` (`true` nếu `reviewer`, `false` nếu `author`/`member`/`guest`), `stats_summary` (số bài nộp/gắn cờ nếu là `reviewer`).

### 2.2 `PATCH /api/v1/campaigns/{cid}/schedule` (Optimistic Concurrency)
- **Phân quyền**: yêu cầu `CAMPAIGN_MANAGE` (`reviewer` của workspace). `author`/`member`/`guest` gọi nhận **`403 Forbidden`**; người ngoài workspace nhận **`404 Not Found`**.
- **Bắt buộc header `If-Match`** chứa giá trị `etag` hiện tại của campaign (hoặc trường `expected_version` khi cần tương thích):
  - Nếu thiếu `If-Match` → **`428 Precondition Required`**.
  - Thực hiện cập nhật nguyên tử: `UPDATE campaigns SET start_at = ..., deadline = ..., end_at = ..., version = version + 1, updated_at = NOW() WHERE id = :cid AND workspace_id = :ws_id AND version = :expected_version RETURNING *`.
  - Nếu 0 dòng khớp version (người khác vừa chỉnh trước đó) → trả **`409 Conflict`** (`SCHEDULE_CONFLICT`) kèm phiên bản mới nhất để Frontend rollback vị trí kéo thả, hiển thị thông báo xung đột và cập nhật lịch mới.
- **Kiểm tra bất biến thời gian**:
  - Bắt buộc `start_at ≤ deadline ≤ end_at` (vi phạm trả **`422 Unprocessable Entity`**).
  - Không cho phép sửa lịch của campaign đang ở trạng thái `archived` (**`409 Conflict`**).
  - Ghi `audit_logs` (`before_json` / `after_json` các mốc thời gian cũ & mới).

### 2.3 Xuất lịch `.ics` (`GET /api/v1/calendar/export.ics`)
- Tùy chọn tải tệp iCalendar (RFC 5545) chỉ chứa các campaign trong phạm vi quyền đọc của user (escape ký tự đặc biệt RFC 5545, không chèn dữ liệu nhạy cảm của bài nộp).

---

## 3. Xử lý Múi giờ & DST

- **Lưu trữ**: 100% lưu **UTC (`TIMESTAMPTZ`)** trong PostgreSQL.
- **Hiển thị & Kéo thả**: Frontend chuyển đổi sang múi giờ hồ sơ người dùng (`Intl.DateTimeFormat`, mặc định `Asia/Ho_Chi_Minh` — UTC+7), tính toán khoảng ngày/giờ trên múi giờ địa phương (kể cả khi người dùng đặt múi giờ có chuyển giờ mùa hè DST như `America/New_York` hay `Europe/London`) rồi quy đổi lại ISO-8601 UTC trước khi gửi `PATCH`.
- Khi kéo thả sự kiện sang ngày mới ở Month View, giữ nguyên giờ-phút địa phương của `start_at`, `deadline`, `end_at` và dịch chuyển đồng đều khoảng lệch ngày để tránh bị lệch ±1 giờ qua ngày đổi DST.

---

## 4. Tương tác Kéo thả, Bàn phím & Accessibility (WCAG AA)

- Sử dụng **`@dnd-kit/core`** (hoặc thư viện đã chốt ở `docs/tech-stack.md`):
  - **Reviewer**: kéo cả thanh sự kiện để dời ngày; kéo mép đầu/cuối (resize) để đổi `start_at` hoặc `end_at`; kéo chốt `deadline` riêng trong phạm vi `[start_at, end_at]`; bấm vào ô trống để mở modal tạo nhanh Campaign.
  - **Author / Member / Guest**: chế độ chỉ đọc (`can_edit = false`), ẩn các tay nắm resize và vô hiệu hóa drag sensor.
- **Truy cập bàn phím (Keyboard Accessibility)**:
  - Hỗ trợ `KeyboardSensor` di chuyển sự kiện bằng phím mũi tên + `Space`/`Enter`, hoặc mở hộp thoại chỉnh ngày giờ chuẩn (`<input type="datetime-local">`) để người dùng không dùng chuột vẫn chỉnh lịch trọn vẹn.
  - Đầy đủ thuộc tính `role="grid"`, `aria-label` tiếng Việt cho ngày/sự kiện, trạng thái thông báo `aria-live="polite"` khi đổi tháng hoặc khi xảy ra xung đột `409`.
