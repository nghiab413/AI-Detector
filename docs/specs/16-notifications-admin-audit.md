# Đặc tả Realtime Jobs, Thông báo, Admin, Analytics, Audit & Cấu hình Động — AIDetector v2 (`docs/specs/16-notifications-admin-audit.md`)

## 1. Hàng đợi Tác vụ (`jobs`) & Realtime SSE (`/api/v1/events/stream`)

### 1.1 Vòng đời Job (`jobs`)
```mermaid
stateDiagram-v2
    [*] --> queued : JobService.enqueue(queue=analysis|default)
    queued --> running : Worker bắt đầu xử lý
    queued --> cancelled : Người dùng/Reviewer hủy trước khi chạy
    running --> completed : Hoàn tất (progress = 100)
    running --> failed : Lỗi sau khi hết retry (error_message đã sanitize)
```

- Mọi tác vụ nền (`run_analysis`, `run_similarity`, `send_email`, `export_pdf`, `export_tabular`, `deliver_webhook`, `purge_trash`) đều đi qua **`JobService.enqueue()`** ghi bản ghi `jobs` và đẩy vào hàng đợi arq tương ứng (`analysis` hoặc `default`).
- `progress` cập nhật theo mốc (`0 → 20 → 50 → 80 → 100`) và phát sự kiện realtime qua **Redis Pub/Sub**.

### 1.2 Kênh SSE `/api/v1/events/stream`
- **Xác thực**: Chỉ chấp nhận header `Authorization: Bearer <access_token>` qua `fetch` + `eventsource-parser` (**CẤM** truyền token qua query string `?token=`).
- **Phạm vi đăng ký**: Backend tự động đăng ký kênh `events:user:{user_id}` và các kênh `events:workspace:{ws_id}` mà người dùng là `reviewer` (không tin tham số từ client).
- **Khôi phục khi rớt mạng**:
  - Mỗi sự kiện gắn `id: <stream_event_id>` và lưu buffer vòng trong Redis TTL 5 phút.
  - Khi kết nối lại kèm header `Last-Event-ID`, server phát bù các sự kiện bị lỡ trước khi tiếp tục stream live.
  - Frontend tự chuyển sang **fallback polling** (`GET /api/v1/jobs`, `GET /api/v1/notifications`) nếu SSE thất bại liên tiếp 3 lần.
- Heartbeat `: ping` mỗi 15 giây; Nginx tắt buffering (`proxy_buffering off`, `X-Accel-Buffering: no`).

---

## 2. Hệ thống Thông báo (`notifications` & Email)

- **Sự kiện sinh thông báo**: `analysis.completed`, `analysis.failed`, `submission.flagged` (gửi Reviewer), `review.decided` (gửi Author), `note.added` (chỉ `author_visible` gửi Author), `appeal.created` (gửi Reviewer), `appeal.resolved` (gửi Author), `invite.received`, `export.ready`.
- **Tùy chọn người dùng (`users.notification_prefs`)**: cho phép bật/tắt email theo từng nhóm sự kiện hoặc chọn chế độ **tổng hợp hằng ngày (daily digest)** chạy cron trên `worker-default`.
- Các email bảo mật quan trọng (**xác minh email, đặt lại mật khẩu, cảnh báo reuse refresh token, thay đổi quyền Admin**) luôn gửi ngay và không thể tắt.

---

## 3. Analytics Dashboard (Phân tách theo Quyền)

| Phạm vi | Endpoint | Chỉ số cung cấp |
|---|---|---|
| **Workspace** (`reviewer`) | `GET /analytics/workspace/{ws_id}` | Tổng bài nộp theo campaign/tuần, phân bố `ai_probability` & `similarity_score` (2 biểu đồ tách biệt), tỷ lệ `flagged`, tỷ lệ `late`, tỷ lệ `approved`/`rejected`/`appealed`, thời gian duyệt trung bình (SLA). |
| **Toàn hệ thống** (`admin`) | `GET /admin/analytics/overview` | Tổng user hoạt động, tổng workspace/campaign, lưu lượng & độ trễ job 2 hàng đợi (`analysis` vs `default`), tỷ lệ lỗi worker, mức tiêu thụ token/lượt gọi DeepSeek API, dung lượng lưu trữ RustFS. |

---

## 4. Audit Log Bất biến (`audit_logs`)

### 4.1 Cơ chế Bất biến nhiều lớp
1. **Trigger PostgreSQL**: `BEFORE UPDATE OR DELETE ON audit_logs FOR EACH ROW EXECUTE FUNCTION forbid_audit_log_mutation();` ném lỗi `insufficient_privilege`.
2. **Phân quyền DB Role**: tài khoản DB của ứng dụng chỉ có `SELECT, INSERT` trên `audit_logs` (không có `UPDATE`, `DELETE`, `TRUNCATE`).
3. **Hash-chain toàn vẹn**: mỗi bản ghi tính `entry_hash = SHA256(prev_hash || created_at || actor_id || action || resource_type || resource_id || after_json)` giúp phát hiện bất kỳ sửa đổi trái phép nào ở tầng hạ tầng DB.
4. **Redaction tự động**: Decorator `@audited` và `AuditService` tự động thay thế bằng `"[REDACTED]"` cho mọi trường nhạy cảm (`password`, `token`, `secret`, `api_key`, `authorization`, `cookie`, `signing_secret`) trước khi ghi `before_json` / `after_json`.

### 4.2 Danh mục hành động bắt buộc ghi Audit
- Auth & Bảo mật: đổi mật khẩu, reset mật khẩu, phát hiện refresh token reuse, liên kết/gỡ OAuth.
- RBAC & Workspace: đổi vai trò thành viên, chuyển quyền Owner, Admin đổi `system_role` hoặc khóa/mở tài khoản, **Admin truy cập nội dung bài nộp người dùng**.
- Review & Appeal: duyệt/từ chối bài nộp, giải quyết kháng cáo, Admin override quyết định `is_final`.
- Dữ liệu & Tích hợp: purge Trash vĩnh viễn, tạo/thu hồi Share Link, xuất PDF/CSV/XLSX, tạo/thu hồi API Key, CRUD Webhook, thay đổi `system_settings`.

---

## 5. Cấu hình Động (`system_settings`) & Admin Console

Cho phép Admin tinh chỉnh một số tham số vận hành mà không cần build lại code, được validate chặt bằng **schema Pydantic riêng cho từng khóa**:

| Khóa (`key`) | Kiểu & Ràng buộc | Ghi chú bảo mật / Vận hành |
|---|---|---|
| `default_ai_flag_threshold` | `int` (`10..95`), mặc định `70` | Ngưỡng gắn cờ AI mặc định cho workspace/campaign mới |
| `default_similarity_flag_threshold` | `int` (`10..95`), mặc định `40` | Ngưỡng gắn cờ tương đồng mặc định |
| `max_upload_size_mb` | `int` (`1..MAX_NGINX_BODY_MB`), mặc định `20` | **Bắt buộc `≤` trần `client_max_body_size` của Nginx** (khai báo qua env tĩnh `NGINX_MAX_BODY_MB`); vượt trần trả `422` |
| `deepseek_daily_token_budget_per_user` | `int` (`10000..5000000`) | Kiểm soát chi phí DeepSeek API |
| `api_key_rate_limit_per_minute` | `int` (`10..1000`), mặc định `120` | Giới hạn tốc độ cho API Key |
| `trash_default_retention_days` | `int` (`7..90`), mặc định `30` | Thời hạn tự hủy thùng rác |
| `enable_cross_workspace_matching_feature` | `bool`, mặc định `true` | Công tắc tổng cho phép workspace bật opt-in liên workspace |

- **Đồng bộ tức thì**: Khi Admin cập nhật `system_settings`, Backend ghi DB + `audit_logs` (`before`/`after`) và `PUBLISH` lên kênh Redis `settings:updated` để mọi worker và backend instance xóa cache cục bộ ngay lập tức.
- **Admin User Management**: hỗ trợ tìm kiếm user, khóa/mở khóa (`is_active`), thu hồi toàn bộ phiên đang hoạt động, đổi `system_role` (chặn tự khóa hoặc hạ cấp Admin duy nhất còn hoạt động).
