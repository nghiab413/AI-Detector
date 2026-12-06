# PHASE 2 — Schema v2, RBAC/Policy, Mailer, khung Frontend

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/10-rbac-policy.md`. Lập kế hoạch và chờ duyệt.

## Mục tiêu
Đặt nền dữ liệu và phân quyền cho mọi phase sau.

## Việc phải làm
1. **Models + migration `0003`** (bảng, ràng buộc, index; mọi bảng có khoá workspace/owner để lọc):
   `users` (+`system_role`, `display_name`, `avatar_object_key`, `email_verified_at`, `timezone`, `locale`, `status`), `oauth_identities`, `password_reset_tokens`, `email_verification_tokens`, `login_events`, `workspaces`, `workspace_members`, `workspace_invites`, `campaigns`, `folders`, `tags`, `documents`, `document_versions`, `document_tags`, `jobs`, `notifications`, `reviews`, `review_notes`, `appeals`, `appeal_attachments`, `share_links`, `api_keys`, `webhooks`, `webhook_deliveries`, `similarity_*`, `system_settings`. Chỉ tạo bảng **ngay trong phase này nếu cần cho khoá ngoại**; các bảng còn lại có thể tạo ở phase dùng nó — nhưng thiết kế toàn bộ ERD trong `docs/specs/03-data-model.md` ngay bây giờ.
2. **Policy** `core/policy.py`: `Permission` enum, bảng role→permission theo ma trận `_context-v2.md`, hàm `authorize(actor, permission, resource_ctx)`; dependency `require(permission)`; ngữ cảnh workspace tải qua repository (`WorkspaceAccessRepository`).
3. **Mailer** `services/mailer.py`: `aiosmtplib`, template Jinja (autoescape), hàng đợi gửi qua arq `default`, Mailpit ở dev, che địa chỉ trong log.
4. **Repository base** có `scope` bắt buộc (user/workspace) — truy vấn thiếu scope là lỗi lập trình (test).
5. **Frontend foundation**: import design system Stitch (`S00`) → tokens Tailwind v4, font tự host, `AppShell` (sidebar, topbar, chuông thông báo placeholder, workspace switcher), router lazy, `RoleGate`/`can()` hook dựa trên `/auth/me` (trả `system_role`, memberships), trang 403/404/lỗi, toast, dark/light.

## Test bắt buộc
- **Ma trận policy**: parametrize mọi (role × permission × có/không là chủ tài nguyên) khớp bảng; thiếu khai báo permission cho endpoint → test fail (quét toàn bộ routes).
- IDOR: user ngoài workspace → 404; guest ghi → 403.
- Migration lên/xuống; ràng buộc unique/FK; `repository` thiếu scope → lỗi.
- Mailer: render template có dữ liệu độc hại (`<script>`, header injection `\r\n` trong subject/email) → bị làm sạch; log không chứa token.
- FE: `can()` ẩn/hiện đúng; RoleGate chặn route; axe cơ bản cho AppShell.

## DoD
Test xanh; `docs/specs/10-rbac-policy.md` và ERD hoàn chỉnh; Mailpit nhận được email thử.
