# Design Gaps — Google Stitch vs Backend API (AIDetector v2)

Tài liệu này ghi nhận các điểm mà thiết kế Google Stitch (`AI DETECTOR`) yêu cầu UI/luồng dữ liệu nhưng backend hiện còn chờ theo lộ trình Phase 11+ trong `AGENTS.md` (không tự bịa API; giao diện hiển thị trạng thái minh bạch). Các hạng mục thuộc **Phase 3, Phase 4, Phase 5, Phase 6, Phase 7, Phase 8, Phase 9 & Phase 10** đã được nối API thật đầy đủ.

## 1. Nhóm S01 — Authentication

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend | Ghi chú / Phase xử lý |
|---|---|---|---|
| `S01 - Đăng ký` (`RegisterPage`) | Trường `Tên hiển thị` (`display_name`), `locale`, điều khoản | **Đã nối API (Phase 3)**: `POST /api/v1/auth/register` lưu `display_name`, `locale` và kiểm tra `registration_enabled` | Hoàn thành Phase 3. |
| `S01 - Đăng nhập` (`LoginPage`) | Checkbox `Ghi nhớ thiết bị` + nút `Tiếp tục với Google` / `Facebook` | **Đã nối API (Phase 3 & 4)**: `login_events` + OAuth PKCE `/auth/oauth/{google,facebook}/start` | Hoàn thành Phase 4. |
| `S01 - Quên mật khẩu` (`ForgotPasswordPage`) | Gửi email yêu cầu liên kết đặt lại (trả thông báo trung lập chống liệt kê) | **Đã nối API (Phase 3)**: `POST /api/v1/auth/forgot-password` (`202 Accepted` + Mailpit/SMTP) | Hoàn thành Phase 3. |
| `S01 - Đặt lại mật khẩu` (`ResetPasswordPage`) | Nhập mật khẩu mới theo token + trạng thái hết hạn | **Đã nối API (Phase 3)**: `POST /api/v1/auth/reset-password` (token SHA-256 15 phút, single-use, thu hồi mọi phiên) | Hoàn thành Phase 3. |
| `S01 - Xác minh email` (`VerifyEmailPage`) | Đếm ngược 45s gửi lại email + xác nhận token | **Đã nối API (Phase 3)**: `POST /api/v1/auth/verify-email/{request,confirm}` | Hoàn thành Phase 3. |
| `S01 - OAuth Callback` (`OAuthCallbackPage`) | Hoàn tất callback Google / Facebook PKCE | **Đã nối API (Phase 4)**: `GET /api/v1/auth/oauth/{provider}/callback` (PKCE `S256`, `state`, `nonce`, `appsecret_proof`, đổi refresh cookie sang JWT trong bộ nhớ) | Hoàn thành Phase 4. |

## 2. Nhóm S02 — Hồ sơ, Bảo mật & Ngôn ngữ

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend | Ghi chú / Phase xử lý |
|---|---|---|---|
| `S02 - Hồ sơ cá nhân` (`ProfileTab`) | Chỉnh sửa `display_name`, `timezone`, `locale`, `bio`, `week_start` | **Đã nối API (Phase 3)**: `GET/PATCH /api/v1/me/profile` | Hoàn thành Phase 3. |
| `S02 - Đổi ảnh đại diện` (`AvatarCropModal`) | Upload/crop JPG/PNG/WebP ≤ 2MB & xóa EXIF | **Đã nối API (Phase 3)**: `POST /me/avatar/init`, `POST /me/avatar/complete`, `DELETE /me/avatar` + worker strip EXIF/XMP/GPS & xuất WebP | Hoàn thành Phase 3. |
| `S02 - Đổi mật khẩu` (`SecurityTab`) | Form đổi mật khẩu hiện tại → mới | **Đã nối API (Phase 3)**: `POST /api/v1/me/password` (giữ phiên hiện tại, thu hồi phiên khác + gửi email cảnh báo) | Hoàn thành Phase 3. |
| `S02 - Thống kê đăng nhập & Phiên` (`SecurityTab`) | KPI 30 ngày, biểu đồ SVG 30 ngày, bảng lịch sử đăng nhập có lọc, thu hồi từng phiên | **Đã nối API (Phase 3)**: `/me/security/stats`, `/me/security/login-activity`, `/me/sessions`, `DELETE /me/sessions/{family_id}` | Hoàn thành Phase 3. |
| `S02 - Tài khoản liên kết` (`LinkedAccountsTab`) | Liên kết / hủy liên kết Google & Facebook (chặn hủy phương thức cuối) | **Đã nối API (Phase 4)**: `GET /me/oauth`, `POST /me/oauth/{provider}/link-start`, `DELETE /me/oauth/{provider}` (`409 LAST_AUTH_METHOD`), cùng tạo mật khẩu ban đầu & xóa tài khoản xác nhận email cho user OAuth | Hoàn thành Phase 4. |
| `S02 - Thông báo` (`NotificationsTab`) | Bật/tắt tùy chọn thông báo email & in-app | **Đã nối API (Phase 8)**: `GET/PATCH /api/v1/me/notifications/prefs` (`email_mode`: `immediate`/`daily_digest`/`off`, `security_alerts` luôn khóa bật) | Hoàn thành Phase 8 (chia sẻ `NotificationPrefsPanel` với `/notifications`). |
| `Language Switcher` (`LanguageSwitcher`) | Đồng bộ lựa chọn `vi` ↔ `en` lên server khi đã đăng nhập | **Đã nối API (Phase 3)**: gọi `PATCH /me/profile { locale }` khi người dùng đã đăng nhập | Hoàn thành Phase 3. |

## 3. Nhóm S03 — Workspaces, Thành viên & Lời mời (Phase 5)

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend | Ghi chú / Phase xử lý |
|---|---|---|---|
| `S03 - Danh sách Workspace` (`WorkspacesPage`) | Danh sách Workspace, tạo Workspace (chỉ verified email), tham gia bằng mã mời 10 ký tự | **Đã nối API (Phase 5)**: `GET/POST /api/v1/workspaces`, `POST /api/v1/invites/accept` | Hoàn thành Phase 5. |
| `S03 - Chi tiết Workspace & Ảnh bìa` (`WorkspaceDetailPage`) | Tabs Tổng quan / Thành viên & Lời mời / Cài đặt, đổi ảnh bìa ≤ 2 MB, lưu trữ (archive) Workspace | **Đã nối API (Phase 5)**: `GET/PATCH/DELETE /workspaces/{ws_id}`, `/cover/{init,complete}`, `DELETE /cover` (worker WebP + strip EXIF/GPS) | Hoàn thành Phase 5. |
| `S03 - Thành viên, Sole-Owner & Chuyển Owner` (`WorkspaceDetailPage`) | Lọc vai trò/email, đổi vai trò, xóa thành viên, chuyển Owner cho Reviewer, tự rời Workspace | **Đã nối API (Phase 5)**: `/members`, `/transfer-ownership`, `POST /leave` (`409 LAST_OWNER_CANNOT_LEAVE`) | Hoàn thành Phase 5. |
| `S03 - Lời mời Email & Mã dùng chung` (`WorkspaceDetailPage`, `AcceptInvitePage`) | Gửi mời Email (7 ngày, 1 lần), sinh mã dùng chung (1–500 lượt, rotate, revoke), trang `/workspaces/accept-invite` | **Đã nối API (Phase 5)**: `/workspaces/{ws_id}/invites*`, `POST /invites/accept` (atomic SQL claim + rate limit 10/15m) | Hoàn thành Phase 5. |
| `S03 - Đợt nộp (Campaign) & Lịch nộp` (`WorkspaceDetailPage`) | Tab Đợt thu nhận trong Workspace & điều hướng sang `/campaigns`, `/calendar` | **Đã nối API (Phase 6)**: Tab Đợt thu nhận + `CampaignWizardModal` | Hoàn thành Phase 6. |

## 4. Nhóm S04 & S05 — Đợt thu nhận (Campaign) & Lịch nộp bài (Phase 6)

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend | Ghi chú / Phase xử lý |
|---|---|---|---|
| `S04 - Danh sách Đợt thu nhận` (`CampaignsPage`) | Bảng đợt thu nhận lọc theo Workspace/Trạng thái đồng bộ URL (`?workspace=&status=`), ngưỡng AI/Tương đồng, Auto-scan | **Đã nối API (Phase 6)**: `GET/POST /api/v1/workspaces/{ws_id}/campaigns` (lọc hiển thị `draft/archived` theo vai trò RBAC) | Hoàn thành Phase 6. |
| `S04 - Wizard 4 bước & Chi tiết` (`CampaignWizardModal`, `CampaignDetailPage`) | Stepper 4 bước + Tóm tắt cấu hình trực tiếp + Chuyển trạng thái (`draft`→`open`→`closed`→`archived`) | **Đã nối API (Phase 6)**: `GET/PATCH /workspaces/{ws_id}/campaigns/{cid}` + kiểm tra `max_upload_size_mb` hệ thống | Hoàn thành Phase 6. |
| `S04 - Thống kê bài nộp theo Đợt` (`CampaignDetailPage`) | Bảng bài nộp (`38/42`, `% gắn cờ`) trên detail đợt thu nhận | **Đã nối API (Phase 7)**: `GET /calendar/events` & `GET /workspaces/{ws_id}/campaigns/{cid}` thống kê trực tiếp từ `documents`, tab bài nộp xem trước & liên kết `/documents?campaign_id=` (`flagged_count`/`reviewed_count` mở khóa thêm ở Phase 10). | Hoàn thành Phase 7 (cập nhật cột review ở Phase 10). |
| `S05 - Lịch Google Calendar-style` (`CalendarPage`, `MiniCalendar`, `CalendarGridViews`, `CalendarEventDetailPopover`) | 4 chế độ Tháng/Tuần/Ngày/Lịch trình, kéo thả bar/biên/cờ hạn `@dnd-kit/core`, tạo nhanh từ ô trống, xuất `.ics`, banner xung đột đồng thời + Hoàn tác | **Đã nối API (Phase 6)**: `GET /calendar/events`, `PATCH /campaigns/{cid}/schedule` (`If-Match`/`428`/`409 SCHEDULE_CONFLICT`), `GET /calendar/export.ics` + thông báo `notifications` cho Author | Hoàn thành Phase 6. |

## 5. Nhóm S06 — Quản lý Tài liệu, Phiên bản, Thư mục & Thùng rác (Phase 7)

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend | Ghi chú / Phase xử lý |
|---|---|---|---|
| `S06 - Thư viện Tài liệu Lưới & Danh sách` (`DocumentsPage`, `FolderTreeSidebar`, `DocumentContextMenu`) | Cây thư mục ≤ 5 cấp (kiểm tra vòng lặp CTE), nhãn màu, tìm kiếm `pg_trgm`, lọc đa tiêu chí đồng bộ URL, đa chọn (Ctrl/Shift/Clipboard Copy-Cut-Paste) + `HotkeyManager` | **Đã nối API (Phase 7)**: `/workspaces/{ws_id}/{folders,tags,documents,documents/clipboard}` (che hoàn toàn `has_cross_author_duplicate` với Author/Member) | Hoàn thành Phase 7. |
| `S06 - Hàng đợi Tải lên nhiều tệp` (`DocumentUploadQueueModal`) | Kéo thả ≤ 50 tệp (gửi lô ≤ 20, tối đa 4 PUT đồng thời lên RustFS, AbortController hủy từng tệp), kiểm tra định dạng/hạn Campaign & SHA-256 cùng tác giả vs khác tác giả | **Đã nối API (Phase 7 & 8)**: `POST /documents/upload-init`, `POST /documents/{id}/versions/complete`, worker `validate_document_version_job` (`analysis` queue) + cập nhật SSE `/events/stream` | Hoàn thành Phase 8 (polling 5s chỉ chạy dự phòng khi SSE lỗi 3 lần). |

## 6. Nhóm S07 — Tiến trình xử lý nền, SSE Realtime & Thông báo (Phase 8)

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend | Ghi chú / Phase xử lý |
|---|---|---|---|
| `S07 - Ngăn kéo Tiến trình xử lý` (`JobsDrawer`, `RealtimeContext`) | Nút Activity trên Topbar, ngăn kéo tiến độ 0–100%, lọc trạng thái, Hủy / Thử lại, chỉ báo SSE / Polling | **Đã nối API (Phase 8)**: `GET /jobs`, `POST /jobs/{id}/cancel`, `POST /jobs/{id}/retry`, `GET /api/v1/events/stream` (`Authorization: Bearer` + `Last-Event-ID`, giới hạn 3 kết nối/user) | Hoàn thành Phase 8 (worker checkpoint + backoff retry + stale job recovery cron). |
| `S07 - Dropdown Thông báo & Toast` (`NotificationBellPopover`, `ToastProvider`) | Chuông thông báo + huy hiệu chưa đọc, đánh dấu đã đọc khi nhấp, đọc tất cả, Toast hoàn tất/lỗi/cảnh báo | **Đã nối API (Phase 8)**: `GET /notifications`, `PATCH /notifications/{id}/read`, `POST /notifications/read-all` + SSE `notification.created` / `job.updated` | Hoàn thành Phase 8. |
| `S07 - Trang Thông báo & Cài đặt Email` (`NotificationsPage`, `NotificationPrefsPanel`) | Hộp thư thông báo phân trang (Tất cả / Chưa đọc), cấu hình `immediate` / `daily_digest` / `off` & theo loại sự kiện | **Đã nối API (Phase 8)**: `/notifications*`, `/me/notifications/prefs`, cron `run_daily_notification_digest` gửi `notification_digest.html` song ngữ `vi/en` | Hoàn thành Phase 8. |
| `S06/S07 - Kích hoạt quét thủ công & Cảnh báo tệp lớn` (`DocumentContextMenu`, `validate_document_version_job`) | Nút "Quét ngay" trên menu tài liệu `pending_review` khi Campaign tắt `auto_scan`; tự động quét khi `auto_scan=true`; cảnh báo tệp vượt ngưỡng lớn | **Đã nối API (Phase 8 & 9)**: `POST /workspaces/{ws_id}/documents/{doc_id}/scan`, worker `scan_document_version_job` chạy trọn vẹn AI forensics/scoring, gắn cờ ngưỡng Campaign & sinh Revision Advisor | Hoàn thành Phase 9 (Similarity ở Phase 10). |
| `S06 - Lịch sử Phiên bản` (`DocumentVersionsDrawer`) | Lịch sử v1..vN, SHA-256 (nút sao chép), pHash/dHash, word_count, tải xuống presigned ≤ 2 phút, nộp phiên bản mới (chặn khi `is_final=true`) | **Đã nối API (Phase 7)**: `GET/POST /documents/{id}/versions`, `GET .../download` (khóa `FOR UPDATE` monotonic `version_no`) | Hoàn thành Phase 7. |
| `S06 - Thùng rác & Xóa vĩnh viễn` (`TrashPanel`) | Đếm ngược 30 ngày (`purge_after`), Khôi phục (kể cả khi thư mục gốc đã xóa), Xác nhận `alertdialog` xóa vĩnh viễn + Cron dọn rác S3 | **Đã nối API (Phase 7)**: `/workspaces/{ws_id}/trash*` + `run_trash_purge_job` | Hoàn thành Phase 7. |

## 7. Nhóm S08 & S09 — Lõi AI v2: EXIF/XMP, ELA, Revision Advisor, Re-run & Compare (Phase 9)

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend | Ghi chú / Phase xử lý |
|---|---|---|---|
| `S08 - Kết quả AI ảnh, ELA & Cây EXIF/XMP` (`AnalysisDetailPage`, `ImageHeatmapViewer`, `ExifXmpTreeViewer`) | Gauge `ai_probability` + `confidence` + ngưỡng Campaign, chế độ Overlay & So sánh song song (Side-by-Side) + Zoom (100%–300%), cây EXIF/XMP 6 nhánh (`camera`, `lens`, `timestamps`, `software_and_ai`, `color_and_image`, `sensitive`) | **Đã nối API (Phase 9)**: `GET /analyses/{id}`, `GET /documents/{doc_id}/versions/{vid}/analyses`, ELA presigned URL theo `analysis.owner_id`, `redact_exif_tree` che tuyệt đối GPS/Serial cho Author & giữ nguyên cho Reviewer/Admin | Hoàn thành Phase 9 (`admin` đọc bài nộp tự động ghi `audit_logs`). |
| `S09 - Đoạn nghi ngờ, Revision Advisor & Lịch sử Re-run` (`DocumentSpansViewer`, `RevisionAdvisorTab`, `AnalysisDetailPage`) | Trích đoạn văn bản nghi ngờ (`quote`, `score`, `reason`), tab Gợi ý cải thiện nguyên bản & câu hỏi tự phản biện (kèm rào chắn cấm lách AI detector), bộ chuyển `run_no` & nút Phân tích lại | **Đã nối API (Phase 9)**: `GET /analyses/{id}/revision-suggestions`, `POST /documents/{doc_id}/versions/{vid}/analyses/rerun`, `POST /workspaces/{ws_id}/campaigns/{cid}/analyses/rerun` | Hoàn thành Phase 9 (`run_no` không ghi đè, DeepSeek hoặc fallback tự động). |
| `S09 - So sánh Phiên bản v1 ↔ v2` (`VersionCompareTab`) | Chọn 2 phiên bản đã phân tích, xem chênh lệch AI (`delta_ai`), biến động tương đồng (`delta_similarity`), đoạn nghi ngờ đã xử lý/mới phát sinh, bảng chênh lệch tín hiệu và diff theo dòng | **Đã nối API (Phase 9 & 10)**: `GET /documents/{doc_id}/compare?v1=&v2=` | Hoàn thành Phase 10 (nối đầy đủ `similarity_v1`, `similarity_v2`, `delta_similarity`). |

## 8. Nhóm S10 — Kiểm tra Tương đồng tách trục & Thư viện Tham chiếu (Phase 10)

| Màn hình / Thành phần | Thiết kế Stitch | Trạng thái Backend | Ghi chú / Phase xử lý |
|---|---|---|---|
| `S10 - Tab Đối chiếu Tương đồng & Song song` (`SimilarityTab`, `SimilaritySideBySideViewer`, `AnalysisDetailPage`) | Điểm tương đồng tách trục (`similarity_score` & `effective_similarity_score`), banner *"Trùng khớp ≠ đạo văn"*, bộ lọc ngưỡng & nguồn (`submission` / `reference` / `cross_workspace`), xem song song 2 khung có cuộn đồng bộ và nhảy đoạn khớp, Reviewer chấp nhận/hủy trích dẫn hợp lệ | **Đã nối API (Phase 10)**: `GET/POST .../similarity`, `PATCH .../similarity/matches/{id}`, `GET .../similarity/source-preview` | Hoàn thành Phase 10 (`author` tự động che nguồn khác & `cross_workspace` giữ `is_masked=true`). |
| `S10 - Thư viện Tham chiếu Workspace` (`ReferenceLibraryTab`, `WorkspaceDetailPage`) | Upload tài liệu mẫu (PDF/DOCX/Ảnh) qua RustFS presigned PUT, theo dõi trạng thái index SSE/polling, tìm kiếm & xóa khỏi kho đối chiếu | **Đã nối API (Phase 10)**: `POST /workspaces/{ws_id}/references/{init,complete}`, `GET/DELETE /workspaces/{ws_id}/references*` | Hoàn thành Phase 10 (chỉ Reviewer / Owner / Admin). |
| `S10 - Chính sách Tương đồng Campaign` (`CampaignWizardModal`, `CampaignDetailPage`) | Công tắc loại trừ ngoặc kép, loại trừ Tài liệu tham khảo và ẩn/hiện tương đồng cho Author | **Đã nối API (Phase 10)**: `similarity_exclude_quotes`, `similarity_exclude_references`, `similarity_author_visible` trên `Campaign` | Hoàn thành Phase 10. |
