# Kết quả đọc repo hiện tại (nghiab413/AI-Detector @ 11d44b8)

## Đã có, tái sử dụng
- **Hạ tầng**: Docker Compose (nginx, frontend, backend, worker, postgres, redis, rustfs, rustfs-init), mạng `edge/internal/egress`, container non-root/read_only/cap_drop, Docker secrets, TLS dev.
- **Backend** (`backend/app/`): `api/` (auth, files, analyses, chat, health), `core/` (config, security, middleware, rate_limit, logging, exceptions), `services/` (auth, files, storage, storage_cleanup, analyses, analysis_cache, queue, audit, deepseek, deepseek_judge, report_explainer, chat, prompt_guard, scoring, document_scoring, text_signals, doc_signals), `workers/` (arq tasks, validator, extractors, analysis_task), `forensics/` (ELA, metadata, c2pa, frequency, noise, copy_move, double_jpeg, aggregator, pipeline, artifacts), `models/` (user, file, analysis, chat, refresh_token, audit_log), 1 migration `0001_initial_schema`.
- **Auth**: Argon2id, JWT HS256 + `kid` rotation, refresh xoay vòng + reuse detection, cookie HttpOnly/Secure/SameSite=Strict, CSRF double-submit, lockout bằng Redis.
- **Storage**: RustFS private, presigned PUT/GET, key `users/{id}/{uuid}`, cleanup pending/TTL/orphan.
- **Phân tích**: validator (magic bytes, zip bomb, XXE, macro, PDF active content), extractors, DeepSeek client (retry, breaker, ngân sách token, Fake client), prompt guard, report explainer có fallback, chatbot SSE.
- **Frontend** (`frontend/src/`): React 19, Vite 6, Tailwind v4, TanStack Query, Zod 4, react-router 7; trang Login/Register/Dashboard/Upload/AnalysisDetail/Settings; `ProbabilityGauge`, `SignalList`, `ImageHeatmapViewer`, `DocumentSpansViewer`, `ChatPanel`, `SafeMarkdown`; Vitest + Playwright + axe.
- **Test/CI**: pytest (unit/integration/security matrix), hypothesis, coverage ≥ 85%, `make release-check`, gitleaks, bandit.

## Khoảng trống so với yêu cầu v2
| Yêu cầu | Hiện trạng |
|---|---|
| RBAC admin/reviewer/author/member/guest | `users.role` là chuỗi `"user"`, chưa có policy |
| Quên mật khẩu, xác minh email, OAuth, hồ sơ, avatar, thống kê đăng nhập | Chưa có (chỉ register/login/refresh/logout/logout-all/me/delete account) |
| Workspace, invite, chiến dịch, lịch | Chưa có |
| Đa tệp, phiên bản, tag/thư mục, thùng rác, dedupe SHA-256 theo nghiệp vụ | Có `files.sha256` nhưng chưa dùng để chặn trùng; không có version/folder/trash |
| Job queue có trạng thái + realtime | Có `analyses.status/progress` + arq; chưa có bảng `jobs`, chưa có SSE tiến độ/thông báo |
| Duyệt, ghi chú, khiếu nại | Chưa có |
| Chia sẻ link, xuất PDF+QR, CSV/XLSX, API key, webhook | Chưa có |
| Thông báo, dashboard, audit before/after, system settings | Có `audit_logs` cơ bản; còn lại chưa có |
| Kiến trúc 4 tầng | Có `api → services` (không có controllers/repositories); service đang truy vấn SQL trực tiếp |
| Gỡ phát hiện chỉnh sửa | Đang có trục `manipulation_*`, 4 tín hiệu thuộc nhóm chỉnh sửa, gauge "% Chỉnh sửa" ở FE, trường API/DB tương ứng |
| Đối chiếu đạo văn / tài liệu tương tự | Chưa có |

## Ghi chú kỹ thuật cần lưu ý
- Backend viết bằng **Python/FastAPI**, không phải Node/Express → giữ nguyên, ánh xạ 4 tầng sang Python (xem `_context-v2.md`).
- Các `analyses` cũ có cột `manipulation_probability` → cần migration an toàn (drop cột, xoá signal trục `manipulation`, tăng `algorithm_version` lên `2.0`).
- CSP hiện cấm `'unsafe-inline'` → HTML xuất từ Stitch (Tailwind CDN, inline script, Google Fonts) **phải** được chuyển sang build-time Tailwind và font tự host.
