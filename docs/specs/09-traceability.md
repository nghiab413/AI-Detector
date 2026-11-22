# 09 — Ma trận Truy vết Yêu cầu (`docs/specs/09-traceability.md`)

Tài liệu này ánh xạ toàn bộ yêu cầu chức năng (`FR-*`) và phi chức năng (`NFR-*`) sang tài liệu đặc tả gốc, phase triển khai và mã kịch bản kiểm thử (`TC-*`), đồng thời ghi nhận các điểm đã hài hòa hoặc câu hỏi mở trước khi bước vào Phase 1.

---

## 1. Bảng Truy vết Yêu cầu → Phase → Test

| Mã Yêu cầu | Tóm tắt yêu cầu | Spec nguồn | Phase triển khai | Test Case kiểm chứng | Trạng thái (Phase 0) |
|---|---|---|---|---|---|
| `FR-AUTH-01` | Đăng ký (chuẩn hóa email, mật khẩu 12–128, Argon2id, chống enumeration) | `01`, `03`, `04`, `06` | Phase 2, 3 | `TC-AUTH-01`, `TC-AUTH-02`, `TC-AUTH-03` | Chờ triển khai |
| `FR-AUTH-02` | Đăng nhập (dummy hash, JWT 10–15m, cookie refresh, rate limit + lockout) | `01`, `04`, `06` | Phase 3 | `TC-AUTH-03`, `TC-AUTH-04`, `TC-AUTH-07` | Chờ triển khai |
| `FR-AUTH-03` | Xoay vòng refresh token + reuse detection thu hồi cả `family_id` | `02`, `03`, `04`, `06` | Phase 3 | `TC-AUTH-06`, `TC-AUTH-07`, `TC-RACE-01` | Chờ triển khai |
| `FR-AUTH-04` | Đăng xuất phiên hiện tại & đăng xuất mọi thiết bị | `01`, `04`, `06` | Phase 3 | `TC-AUTH-08` | Chờ triển khai |
| `FR-AUTH-05` | Lấy thông tin tài khoản hiện tại (`GET /auth/me`) | `04` | Phase 3 | `TC-AUTH-01`, `TC-AUTH-05` | Chờ triển khai |
| `FR-AUTH-06` | Xóa tài khoản & toàn bộ dữ liệu liên quan (yêu cầu mật khẩu) | `01`, `03`, `04`, `06` | Phase 3, 4, 11 | `TC-AUTH-08`, `TC-E2E-01` | Chờ triển khai |
| `FR-FILE-01` | Xin presigned upload (whitelist, quota, server key `users/{uid}/{uuid4}`) | `01`, `02`, `04`, `06` | Phase 4 | `TC-PRESIGN-01`, `TC-PRESIGN-02`, `TC-UPLOAD-02` | Chờ triển khai |
| `FR-FILE-02` | Xác nhận hoàn tất upload (`complete`, HEAD verify, idempotent, đẩy job) | `02`, `04` | Phase 4, 5 | `TC-PRESIGN-01`, `TC-PRESIGN-04`, `TC-RACE-01` | Chờ triển khai |
| `FR-FILE-03` | Kiểm tra an toàn & trích xuất tệp trong worker cô lập (magic bytes, bomb, XML/PDF) | `01`, `02`, `05`, `06` | Phase 5 | `TC-UPLOAD-01`..`TC-UPLOAD-06` | Chờ triển khai |
| `FR-FILE-04` | Liệt kê, xem chi tiết & xin presigned download URL của chính user | `04`, `06` | Phase 4 | `TC-PRESIGN-01`, `TC-IDOR-01` | Chờ triển khai |
| `FR-FILE-05` | Xóa tệp (DB cascade + RustFS object/derived) & dọn rác `pending`/TTL | `03`, `04`, `06` | Phase 4, 8, 11 | `TC-PRESIGN-02`, `TC-IDOR-01` | Chờ triển khai |
| `FR-DET-01` | Pháp y ảnh cục bộ đa tín hiệu + sinh heatmap overlay lưu RustFS | `02`, `05` | Phase 6 | `TC-FORENSIC-01`, `TC-FORENSIC-02` | Chờ triển khai |
| `FR-DET-02` | Tín hiệu văn bản cục bộ (vi/en) + metadata tài liệu + ảnh nhúng | `05` | Phase 5, 6, 7 | `TC-TEXT-01`, `TC-UPLOAD-01` | Chờ triển khai |
| `FR-DET-03` | DeepSeek-judge (tín hiệu phụ có trọng số giới hạn, JSON + `suspicious_spans`) | `05` | Phase 7 | `TC-TEXT-03`, `TC-PROMPT-01` | Chờ triển khai |
| `FR-DET-04` | Aggregator tất định (`ai_probability`, `manipulation_probability`, `confidence`, `verdict_level`, chuẩn hóa trọng số) | `01`, `04`, `05` | Phase 7 | `TC-TEXT-02` | Chờ triển khai |
| `FR-DET-05` | Cache theo `(sha256, algorithm_version)` + báo cáo giải thích & hướng khắc phục (kèm fallback) | `04`, `05` | Phase 7, 8 | `TC-TEXT-03`, `TC-E2E-01` | Chờ triển khai |
| `FR-ANA-01` | Tạo phiên phân tích bất đồng bộ (`POST /analyses`, idempotent, file `ready`) | `02`, `04` | Phase 8 | `TC-IDOR-02`, `TC-RACE-01` | Chờ triển khai |
| `FR-ANA-02` | Theo dõi tiến trình & xem danh sách/chi tiết `AnalysisResult` (sort/filter whitelist) | `01`, `04` | Phase 8 | `TC-VAL-01`, `TC-IDOR-02`, `TC-E2E-01` | Chờ triển khai |
| `FR-ANA-03` | Xóa kết quả phân tích & đối tượng dẫn xuất liên quan | `03`, `04` | Phase 8 | `TC-IDOR-02` | Chờ triển khai |
| `FR-CHAT-01` | Quản lý phiên chat gắn `analysis_id` thuộc sở hữu user | `03`, `04` | Phase 9 | `TC-IDOR-03` | Chờ triển khai |
| `FR-CHAT-02` | Hỏi đáp chatbot qua SSE (`token`, `done`, `error`, heartbeat, đúng phạm vi) | `02`, `04`, `05` | Phase 9 | `TC-SSE-01`, `TC-PROMPT-02` | Chờ triển khai |
| `FR-CHAT-03` | Xử lý client ngắt kết nối (`truncated`), lỗi upstream, giới hạn rate/stream/token | `02`, `04`, `06` | Phase 9 | `TC-SSE-02`, `TC-SSE-03` | Chờ triển khai |
| `FR-UI-01` | Giao diện Auth (in-memory token, silent refresh, route guard) | `01`, `06` | Phase 10 | `TC-FE-01`, `TC-FE-02`, `TC-E2E-01` | Chờ triển khai |
| `FR-UI-02` | Giao diện Dashboard (lọc, phân trang, xóa tệp/phân tích/tài khoản) | `01` | Phase 10 | `TC-E2E-01` | Chờ triển khai |
| `FR-UI-03` | Giao diện Upload kéo-thả trực tiếp lên presigned URL có tiến trình & hủy | `01`, `02` | Phase 10 | `TC-E2E-01` | Chờ triển khai |
| `FR-UI-04` | Trang Kết quả (gauge màu+chữ+icon, cảnh báo bắt buộc, heatmap ảnh, highlight tài liệu, giải thích & checklist) | `01`, `04` | Phase 10 | `TC-FE-01`, `TC-E2E-01` | Chờ triển khai |
| `FR-UI-05` | Khung Chatbot SSE (`fetch` + `eventsource-parser`, nút dừng, Markdown sanitize) | `01`, `04`, `06` | Phase 10 | `TC-FE-01`, `TC-FE-02`, `TC-E2E-01` | Chờ triển khai |
| `NFR-SEC-01` | Quản lý bí mật (`SecretStr`, Docker secrets, redaction log, cấm rò bundle/image/git) | `06`, `tech-stack` | Phase 1, 2, 7, 10, 11 | `TC-LEAK-01`, `TC-FE-02` | Chờ triển khai |
| `NFR-SEC-02` | Bảo mật JWT, cookie `HttpOnly; Secure; SameSite=Strict` & bảo vệ CSRF | `06` | Phase 3, 11 | `TC-AUTH-05`, `TC-AUTH-06`, `TC-AUTH-07` | Chờ triển khai |
| `NFR-SEC-03` | Cô lập sở hữu theo `owner_id` & chống IDOR (trả 404 đồng nhất) | `03`, `04`, `06` | Phase 2, 3, 4, 8, 9, 11 | `TC-IDOR-01`..`TC-IDOR-04` | Chờ triển khai |
| `NFR-SEC-04` | Bảo mật RustFS (bucket private, IAM tối thiểu, presigned ngắn hạn, không lộ host nội bộ) | `02`, `06` | Phase 1, 4, 11 | `TC-PRESIGN-01`..`TC-PRESIGN-04` | Chờ triển khai |
| `NFR-SEC-05` | Bảo mật mạng, Docker non-root & Nginx TLS/headers/rate-limit/SSE no-buffering | `02`, `06` | Phase 1, 9, 11 | `TC-LEAK-02`, `TC-SSE-01` | Chờ triển khai |
| `NFR-SEC-06` | Chống upload độc hại & sandbox worker (magic bytes, zip/pixel/XML bomb, macro, PDF JS) | `02`, `06`, `tech-stack` | Phase 5, 11 | `TC-UPLOAD-02`..`TC-UPLOAD-06` | Chờ triển khai |
| `NFR-SEC-07` | Chống Prompt Injection (nonce delimiter, Pydantic validate, phạm vi chat, output guardrail) | `05`, `06` | Phase 7, 9, 11 | `TC-PROMPT-01`, `TC-PROMPT-02` | Chờ triển khai |
| `NFR-SEC-08` | Rate limit, khóa tạm lũy tiến, chống giả IP & quota tài nguyên/token | `04`, `06` | Phase 1, 3, 4, 7, 8, 9, 11 | `TC-AUTH-04`, `TC-TEXT-03`, `TC-SSE-03` | Chờ triển khai |
| `NFR-SEC-09` | Audit logging phi-PII & exception handler thống nhất không lộ stacktrace | `03`, `04`, `06` | Phase 2, 3, 11 | `TC-LEAK-01`, `TC-VAL-01` | Chờ triển khai |
| `NFR-SEC-10` | Quét bảo mật tự động (`bandit`, `pip-audit`, `npm audit`, `trivy`, `gitleaks`, pentest) | `06`, `07`, `tech-stack` | Phase 1, 3, 10, 11 | `make release-check` | Chờ triển khai |
| `NFR-PRIV-01` | Quyền riêng tư, không log PII/nội dung tệp, xóa sạch tài khoản/tệp & TTL tự động | `03`, `06` | Phase 2, 3, 4, 8, 11 | `TC-AUTH-08`, `TC-LEAK-01` | Chờ triển khai |
| `NFR-PERF-01` | Bất đồng bộ worker, timeout từng tín hiệu, SSE không đệm, cache theo nội dung | `02`, `05` | Phase 5, 6, 7, 8, 9, 11 | `TC-FORENSIC-01`, `TC-SSE-01` | Chờ triển khai |
| `NFR-REL-01` | Healthcheck, idempotency, retry backoff + circuit breaker DeepSeek, báo cáo dự phòng | `02`, `05`, `tech-stack` | Phase 1, 4, 7, 8, 9, 11 | `TC-TEXT-03`, `TC-RACE-01`, `TC-SSE-03` | Chờ triển khai |
| `NFR-A11Y-01` | Chuẩn WCAG AA (màu+chữ+icon, tương phản, bàn phím/focus, aria, responsive, dark/light) | `01`, `07` | Phase 10 | `TC-FE-01`, `TC-E2E-01` | Chờ triển khai |

---

## 2. Mâu thuẫn nhỏ đã phát hiện & cách hài hòa

1. **Đường dẫn cookie refresh (`Path=/api/auth` vs `Path=/api/v1/auth`)**:
   - `docs/_context.md` (Mục 4) ghi ngắn gọn `Path=/api/auth`, trong khi `docs/00c-generate-specs.md` và `docs/phase-03-auth-jwt.md` thống nhất tiền tố API là `/api/v1` và cookie `Path=/api/v1/auth`.
   - **Quyết định hài hòa**: Chuẩn hóa toàn bộ spec dùng `Path=/api/v1/auth` để khớp endpoint `/api/v1/auth/refresh` và `/api/v1/auth/logout`.
2. **Đường dẫn file hướng dẫn trong các prompt (`docs/prompts/_context.md` vs `docs/_context.md`)**:
   - Nội dung prompt tham chiếu `docs/prompts/_context.md`, nhưng cấu trúc thực tế trong repo hiện tại đặt trực tiếp tại `docs/_context.md` và `docs/phase-*.md`.
   - **Quyết định hài hòa**: `AGENTS.md` và bộ specs tham chiếu đúng đường dẫn thực tế `docs/_context.md` và `docs/phase-*.md`.
3. **Mạng Docker `internal: true` vs nhu cầu gọi DeepSeek API**:
   - `docs/phase-01-scaffold-docker-nginx.md` yêu cầu hai mạng `edge` và `internal` (`internal: true`), nhưng `backend` và `worker` bắt buộc phải gọi HTTPS ra `https://api.deepseek.com` (mà `internal: true` chặn hoàn toàn kết nối internet).
   - **Quyết định hài hòa**: Đề xuất giữ nguyên `edge` (chỉ `nginx`) và `internal: true` (toàn bộ service nội bộ, cô lập `postgres`, `redis`, `rustfs`, `frontend`), đồng thời bổ sung mạng `egress` (bridge không publish port) chỉ gắn cho `backend` và `worker`.

---

## 3. Câu hỏi mở cần người dùng xác nhận (trước khi chạy Phase 1)

1. **Mạng `egress` cho `backend`/`worker`**: Bạn xác nhận bổ sung mạng `egress` (không publish port) để `backend`/`worker` gọi được `https://api.deepseek.com` trong khi giữ `postgres`/`redis`/`rustfs`/`frontend` hoàn toàn trong `internal: true`?
2. **Hành vi phản hồi trùng email ở `POST /api/v1/auth/register`**: Để chống liệt kê tài khoản tuyệt đối mà vẫn thân thiện với người dùng cuối khi không có dịch vụ gửi email xác nhận ở phạm vi đồ án, bạn muốn:
   - *(Mặc định khuyến nghị)*: Trả cùng thông điệp chung (ví dụ `202` hoặc `400` đồng nhất không tiết lộ lý do chi tiết email đã tồn tại), **hay**
   - Chấp nhận trả `409` chỉ trong môi trường dev và bật chống enumeration bằng email xác nhận ở production?
3. **Tùy chọn OCR (`pytesseract`) và ClamAV**: Bạn đồng ý giữ cả hai ở chế độ tùy chọn (tắt mặc định ở dev để image nhẹ & RAM thấp, bật qua cờ cấu hình/profile Docker Compose khi cần)?
4. **Client DeepSeek**: Xác nhận dùng `httpx` trực tiếp (kiểm soát chặt stream/redaction) thay vì `openai` Python SDK?
