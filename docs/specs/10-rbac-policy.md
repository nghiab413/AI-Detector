# Đặc tả Phân quyền & Policy Engine — AIDetector v2 (`docs/specs/10-rbac-policy.md`)

## 1. Nguyên tắc cốt lõi (Deny-by-Default)

1. **Một điểm kiểm soát duy nhất (`app/core/policy.py`)**: Không rải rác điều kiện `if user.role == ...` trong router hay service. Mọi quyết định quyền đều đi qua `authorize(actor, permission, resource_context)` và dependency FastAPI `require(Permission.X)`.
2. **Mặc định từ chối (Deny-by-Default)**: Bất kỳ cặp `(role, permission)` nào không được liệt kê tường minh trong bảng cấp quyền đều bị từ chối.
3. **100% Endpoint phải khai báo**: Mọi route FastAPI bắt buộc sử dụng `Depends(require(Permission.X))` hoặc decorator `@public_endpoint` (cho `/health`, `/auth/*` công khai, `/public/reports/{token}`, `/public/verify/{code}`). **Route-permission scanner** chạy tự động trong `make lint` và `pytest` sẽ thất bại ngay nếu tồn tại route bị bỏ sót.
4. **Quy tắc mã lỗi chống IDOR (`404` vs `403`)**:
   - Người dùng **không thuộc workspace** (hoặc tài nguyên không tồn tại / thuộc workspace khác) → trả **`404 Not Found`** để không tiết lộ sự tồn tại của tài nguyên.
   - Người dùng **đã là thành viên workspace** nhưng vai trò không đủ cho hành động yêu cầu (vd `author` gọi duyệt bài, `member` gọi xóa campaign) → trả **`403 Forbidden`**.
   - `author` truy cập bài nộp của `author` khác trong cùng workspace → trả **`404 Not Found`**.

---

## 2. Phân cấp Vai trò (System Role vs Workspace Role)

| Tầng | Trường DB | Giá trị | Ý nghĩa |
|---|---|---|---|
| **Toàn hệ thống** | `users.system_role` | `admin` \| `user` | `admin` quản trị hạ tầng/người dùng/cấu hình/audit toàn hệ thống. **Mặc định `admin` không tự ý đọc nội dung bài nộp**; khi cần hỗ trợ sự cố và truy cập nội dung bài nộp của người dùng, bắt buộc gọi qua đường dẫn có ghi `audit_logs` (`action="admin.read_submission_content"`). |
| **Theo Workspace** | `workspace_members.role` + `is_owner` | `reviewer` (`is_owner=true` cho chủ workspace), `author`, `member`, `guest` | Phân quyền chi tiết trên từng Workspace độc lập. Một người dùng có thể là `reviewer` ở Workspace A và là `author` ở Workspace B. |
| **Ẩn danh** | Không đăng nhập | `anonymous` | Chỉ truy cập `/public/reports/{token}` (Secure Public Link) và `/public/verify/{code}` (xác thực QR PDF). |

---

## 3. Ma trận Quyền (`Permission` Enum × Vai trò Workspace)

Ký hiệu: `✓` = Được phép toàn workspace | `Own` = Chỉ trên tài nguyên do chính mình sở hữu (`owner_id == actor.id`) | `Pub` = Chỉ phần công khai/được chia sẻ | `—` = Từ chối (`403`/`404`).

| Nhóm | Permission | Owner (`reviewer` + `is_owner`) | Reviewer | Author | Member | Guest |
|---|---|---|---|---|---|---|
| **Workspace** | `WORKSPACE_READ` | ✓ | ✓ | ✓ | ✓ | ✓ |
| | `WORKSPACE_UPDATE` | ✓ | ✓ | — | — | — |
| | `WORKSPACE_DELETE` / `WORKSPACE_OWNER_TRANSFER` | ✓ | — | — | — | — |
| **Thành viên** | `MEMBER_READ` | ✓ | ✓ | ✓ | ✓ | — |
| | `MEMBER_INVITE` / `MEMBER_MANAGE` | ✓ | ✓ *(không sửa Owner)* | — | — | — |
| **Campaign & Calendar** | `CAMPAIGN_READ` / `CALENDAR_READ` | ✓ | ✓ | ✓ | ✓ | ✓ *(open only)* |
| | `CAMPAIGN_MANAGE` (CRUD + kéo thả Calendar) | ✓ | ✓ | — | — | — |
| **Folders & Tags** | `FOLDER_READ` / `TAG_READ` | ✓ | ✓ | ✓ | ✓ | ✓ |
| | `FOLDER_MANAGE` / `TAG_MANAGE` | ✓ | ✓ | Own *(folder cá nhân)* | — | — |
| **Documents & Trash** | `DOCUMENT_CREATE` (upload / version mới) | ✓ | ✓ | ✓ *(campaign open)* | — | — |
| | `DOCUMENT_READ` | ✓ | ✓ | Own | Pub *(được cấp)* | Pub *(hạn chế)* |
| | `DOCUMENT_UPDATE` / `DOCUMENT_DELETE` (Trash) | ✓ | ✓ | Own *(trước khi `is_final`)* | — | — |
| | `DOCUMENT_PURGE` (xóa vĩnh viễn) | ✓ | ✓ | Own *(trong Trash)* | — | — |
| **AI & Similarity** | `ANALYSIS_READ` / `SIMILARITY_READ` | ✓ *(đủ EXIF GPS)* | ✓ *(đủ EXIF GPS)* | Own *(ẩn GPS/serial)* | Pub *(ẩn GPS)* | Pub *(ẩn GPS)* |
| | `ANALYSIS_RERUN` / `SIMILARITY_RERUN` | ✓ | ✓ | Own *(có rate limit)* | — | — |
| | `CHAT_USE` | ✓ | ✓ | Own | — | — |
| | `REFERENCE_READ` / `REFERENCE_MANAGE` | ✓ | ✓ | — | — | — |
| **Review & Appeal** | `REVIEW_READ` / `REVIEW_DECIDE` | ✓ | ✓ | — | — | — |
| | `NOTE_READ` | ✓ *(internal + public)* | ✓ *(internal + public)* | Own *(chỉ `author_visible`)* | — | — |
| | `NOTE_CREATE` | ✓ *(internal + public)* | ✓ *(internal + public)* | Own *(chỉ phản hồi public)* | — | — |
| | `APPEAL_CREATE` | — | — | Own *(khi `rejected`)* | — | — |
| | `APPEAL_RESOLVE` | ✓ | ✓ | — | — | — |
| **Share, Export, Dev** | `SHARE_MANAGE` | ✓ | ✓ | Own *(nếu workspace bật)* | — | — |
| | `EXPORT_CREATE` (PDF / CSV / XLSX) | ✓ | ✓ | Own *(chỉ PDF bài mình)* | — | — |
| | `API_KEY_MANAGE` | ✓ *(key cá nhân)* | ✓ *(key cá nhân)* | ✓ *(key cá nhân)* | — | — |
| | `WEBHOOK_MANAGE` | ✓ | ✓ | — | — | — |
| **Analytics** | `ANALYTICS_WORKSPACE_READ` | ✓ | ✓ | — | — | — |

### Quyền toàn hệ thống (`system_role = admin`)
- `ADMIN_ANALYTICS_READ`, `ADMIN_USER_MANAGE`, `ADMIN_AUDIT_READ`, `ADMIN_SETTINGS_MANAGE`, `ADMIN_SUBMISSION_OVERRIDE` (chỉ được phép với lý do tường minh + bắt buộc ghi `audit_logs`).
- Mọi người dùng `system_role = user` gọi `/api/v1/admin/*` nhận **`403 Forbidden`**.

---

## 4. Hợp đồng `AccessScope` tại tầng Repository

```python
@dataclass(frozen=True)
class AccessScope:
    actor_id: UUID
    system_role: SystemRole
    workspace_id: UUID | None = None
    workspace_role: WorkspaceRole | None = None
    is_workspace_owner: bool = False
    owner_only: bool = False  # True khi role=author truy vấn documents
```

- Mọi hàm truy vấn trong `app/repositories/` (ví dụ `DocumentRepository.get_by_id(doc_id, scope)`) **bắt buộc** gắn mệnh đề `WHERE workspace_id = scope.workspace_id` và nếu `scope.owner_only` thì gắn thêm `AND owner_id = scope.actor_id`.
- **Giao quyền API Key**: Khi xác thực bằng `Bearer ak_...`, tập quyền hiệu lực luôn được tính là `effective_permissions = api_key.scopes ∩ policy.permissions_for(owner, workspace_context)`. Nếu chủ key bị hạ vai trò hoặc xóa khỏi workspace, API Key lập tức mất quyền tương ứng.

---

## 5. Yêu cầu kiểm toán (Audit) gắn với Policy

| Hành động | Bắt buộc ghi `audit_logs` | Ghi chú |
|---|---|---|
| Admin truy cập nội dung/file/báo cáo bài nộp người dùng | **Có** | `action="admin.read_submission_content"`, lưu `resource_id`, `workspace_id`, `request_id` |
| Thay đổi vai trò thành viên / chuyển quyền Owner | **Có** | Lưu `before_json` / `after_json` vai trò cũ và mới |
| Admin khóa/mở tài khoản hoặc đổi `system_role` | **Có** | Chặn Admin tự hạ cấp nếu là Admin duy nhất còn hoạt động |
| Admin override quyết định `is_final` | **Có** | Bắt buộc nhập lý do (`reason`) |
