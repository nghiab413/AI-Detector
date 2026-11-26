# 09 — Ma trận Truy vết Yêu cầu (`docs/specs/09-traceability.md`)

Tài liệu này ánh xạ toàn bộ yêu cầu chức năng (`FR-*`) và phi chức năng (`NFR-*`) sang tài liệu đặc tả gốc, phase triển khai, mã kịch bản kiểm thử (`TC-*`) và tệp test tự động đã chạy xanh tính đến bản phát hành **v1.0.0 (Phase 11)**.

---

## 1. Bảng Truy vết Yêu cầu → Phase → Test (Đã kiểm chứng v1.0.0)

| Mã Yêu cầu | Tóm tắt yêu cầu | Spec nguồn | Phase triển khai | Test Case & Tệp Test đã chạy xanh | Trạng thái (v1.0.0) |
|---|---|---|---|---|---|
| `FR-AUTH-01` | Đăng ký (chuẩn hóa email, mật khẩu 12–128, Argon2id, chống enumeration) | `01`, `03`, `04`, `06` | Phase 2, 3 | `TC-AUTH-01..03` (`backend/tests/integration/test_auth_and_jwt.py`) | **Đạt (Verified)** |
| `FR-AUTH-02` | Đăng nhập (dummy hash, JWT 10–15m, cookie refresh, rate limit + lockout) | `01`, `04`, `06` | Phase 3 | `TC-AUTH-03`, `TC-AUTH-04`, `TC-AUTH-07` (`test_auth_and_jwt.py`, `test_security_pentest_matrix.py`) | **Đạt (Verified)** |
| `FR-AUTH-03` | Xoay vòng refresh token + reuse detection thu hồi cả `family_id` | `02`, `03`, `04`, `06` | Phase 3 | `TC-AUTH-06`, `TC-AUTH-07`, `TC-RACE-01` (`test_auth_and_jwt.py`, `test_security_pentest_matrix.py`) | **Đạt (Verified)** |
| `FR-AUTH-04` | Đăng xuất phiên hiện tại & đăng xuất mọi thiết bị | `01`, `04`, `06` | Phase 3 | `TC-AUTH-08` (`test_auth_and_jwt.py`) | **Đạt (Verified)** |
| `FR-AUTH-05` | Lấy thông tin tài khoản hiện tại (`GET /auth/me`) | `04` | Phase 3 | `TC-AUTH-01`, `TC-AUTH-05` (`test_auth_and_jwt.py`, `test_security_pentest_matrix.py`) | **Đạt (Verified)** |
| `FR-AUTH-06` | Xóa tài khoản & toàn bộ dữ liệu liên quan (yêu cầu mật khẩu) | `01`, `03`, `04`, `06` | Phase 3, 4, 11 | `TC-AUTH-08`, `TC-E2E-01` (`test_auth_and_jwt.py`, `frontend/e2e/app.spec.ts`) | **Đạt (Verified)** |
| `FR-FILE-01` | Xin presigned upload (whitelist, quota, server key `users/{uid}/{uuid4}`) | `01`, `02`, `04`, `06` | Phase 4 | `TC-PRESIGN-01`, `TC-PRESIGN-02` (`backend/tests/integration/test_rustfs_files.py`) | **Đạt (Verified)** |
| `FR-FILE-02` | Xác nhận hoàn tất upload (`complete`, HEAD verify, idempotent, đẩy job) | `02`, `04` | Phase 4, 5 | `TC-PRESIGN-01`, `TC-PRESIGN-04` (`test_rustfs_files.py`, `test_upload_validation_and_extraction.py`) | **Đạt (Verified)** |
| `FR-FILE-03` | Kiểm tra an toàn & trích xuất tệp trong worker cô lập (magic bytes, bomb, XML/PDF) | `01`, `02`, `05`, `06` | Phase 5 | `TC-UPLOAD-01..06` (`tests/unit/test_file_validator.py`, `test_upload_validation_and_extraction.py`) | **Đạt (Verified)** |
| `FR-FILE-04` | Liệt kê, xem chi tiết & xin presigned download URL của chính user | `04`, `06` | Phase 4 | `TC-PRESIGN-01`, `TC-IDOR-01` (`test_rustfs_files.py`, `test_security_pentest_matrix.py`) | **Đạt (Verified)** |
| `FR-FILE-05` | Xóa tệp (DB cascade + RustFS object/derived) & dọn rác `pending`/TTL | `03`, `04`, `06` | Phase 4, 8, 11 | `TC-PRESIGN-02`, `TC-IDOR-01` (`test_rustfs_files.py`, `test_analysis_pipeline_e2e.py`) | **Đạt (Verified)** |
| `FR-DET-01` | Pháp y ảnh cục bộ đa tín hiệu + sinh heatmap overlay lưu RustFS | `02`, `05` | Phase 6 | `TC-FORENSIC-01`, `TC-FORENSIC-02` (`tests/unit/test_forensics_signals.py`, `tests/integration/test_forensics_artifacts.py`) | **Đạt (Verified)** |
| `FR-DET-02` | Tín hiệu văn bản cục bộ (vi/en) + metadata tài liệu + ảnh nhúng | `05` | Phase 5, 6, 7 | `TC-TEXT-01` (`tests/unit/test_deepseek_and_scoring.py`, `test_upload_validation_and_extraction.py`) | **Đạt (Verified)** |
| `FR-DET-03` | DeepSeek-judge (tín hiệu phụ có trọng số giới hạn, JSON + `suspicious_spans`) | `05` | Phase 7 | `TC-TEXT-03`, `TC-PROMPT-01` (`tests/unit/test_deepseek_and_scoring.py`) | **Đạt (Verified)** |
| `FR-DET-04` | Aggregator tất định (`ai_probability`, `manipulation_probability`, `confidence`, `verdict_level`, chuẩn hóa trọng số) | `01`, `04`, `05` | Phase 7 | `TC-TEXT-02` (`tests/unit/test_deepseek_and_scoring.py`) | **Đạt (Verified)** |
| `FR-DET-05` | Cache theo `(sha256, algorithm_version)` + báo cáo giải thích & hướng khắc phục (kèm fallback) | `04`, `05` | Phase 7, 8 | `TC-TEXT-03`, `TC-E2E-01` (`tests/unit/test_report_explainer.py`, `test_analysis_pipeline_e2e.py`) | **Đạt (Verified)** |
| `FR-ANA-01` | Tạo phiên phân tích bất đồng bộ (`POST /analyses`, idempotent, file `ready`) | `02`, `04` | Phase 8 | `TC-IDOR-02`, `TC-RACE-01` (`tests/integration/test_analysis_pipeline_e2e.py`) | **Đạt (Verified)** |
| `FR-ANA-02` | Theo dõi tiến trình & xem danh sách/chi tiết `AnalysisResult` (sort/filter whitelist) | `01`, `04` | Phase 8 | `TC-VAL-01`, `TC-IDOR-02`, `TC-E2E-01` (`test_analysis_pipeline_e2e.py`, `frontend/e2e/app.spec.ts`) | **Đạt (Verified)** |
| `FR-ANA-03` | Xóa kết quả phân tích & đối tượng dẫn xuất liên quan | `03`, `04` | Phase 8 | `TC-IDOR-02` (`test_analysis_pipeline_e2e.py`, `test_security_pentest_matrix.py`) | **Đạt (Verified)** |
| `FR-CHAT-01` | Quản lý phiên chat gắn `analysis_id` thuộc sở hữu user | `03`, `04` | Phase 9 | `TC-IDOR-03` (`tests/integration/test_chat_sse.py`, `test_security_pentest_matrix.py`) | **Đạt (Verified)** |
| `FR-CHAT-02` | Hỏi đáp chatbot qua SSE (`token`, `done`, `error`, heartbeat, đúng phạm vi) | `02`, `04`, `05` | Phase 9 | `TC-SSE-01`, `TC-PROMPT-02` (`tests/unit/test_chat_prompt_and_sse.py`, `test_chat_sse.py`) | **Đạt (Verified)** |
| `FR-CHAT-03` | Xử lý client ngắt kết nối (`truncated`), lỗi upstream, giới hạn rate/stream/token | `02`, `04`, `06` | Phase 9 | `TC-SSE-02`, `TC-SSE-03` (`tests/integration/test_chat_sse.py`) | **Đạt (Verified)** |
| `FR-UI-01` | Giao diện Auth (in-memory token, silent refresh, route guard) | `01`, `06` | Phase 10 | `TC-FE-01`, `TC-FE-02`, `TC-E2E-01` (`frontend/src/__tests__/auth.test.tsx`, `frontend/e2e/app.spec.ts`) | **Đạt (Verified)** |
| `FR-UI-02` | Giao diện Dashboard (lọc, phân trang, xóa tệp/phân tích/tài khoản) | `01` | Phase 10 | `TC-E2E-01` (`frontend/e2e/app.spec.ts`) | **Đạt (Verified)** |
| `FR-UI-03` | Giao diện Upload kéo-thả trực tiếp lên presigned URL có tiến trình & hủy | `01`, `02` | Phase 10 | `TC-E2E-01` (`frontend/e2e/app.spec.ts`) | **Đạt (Verified)** |
| `FR-UI-04` | Trang Kết quả (gauge màu+chữ+icon, cảnh báo bắt buộc, heatmap ảnh, highlight tài liệu, giải thích & checklist) | `01`, `04` | Phase 10 | `TC-FE-01`, `TC-E2E-01` (`frontend/src/__tests__/gauge-and-signals.test.tsx`, `frontend/e2e/app.spec.ts`) | **Đạt (Verified)** |
| `FR-UI-05` | Khung Chatbot SSE (`fetch` + `eventsource-parser`, nút dừng, Markdown sanitize) | `01`, `04`, `06` | Phase 10 | `TC-FE-01`, `TC-FE-02`, `TC-E2E-01` (`sse-parser.test.ts`, `markdown-xss.test.tsx`, `frontend/e2e/app.spec.ts`) | **Đạt (Verified)** |
| `NFR-SEC-01` | Quản lý bí mật (`SecretStr`, Docker secrets, redaction log, cấm rò bundle/image/git) | `06`, `tech-stack` | Phase 1, 2, 7, 10, 11 | `TC-LEAK-01`, `TC-FE-02` (`test_logging_and_errors.py`, `test_security_pentest_matrix.py`, `check-bundle.mjs`, `security-audit.ps1`, `gitleaks`) | **Đạt (Verified)** |
| `NFR-SEC-02` | Bảo mật JWT (`kid` rotation), cookie `HttpOnly; Secure; SameSite=Strict` & CSRF | `06` | Phase 3, 11 | `TC-AUTH-05..07` (`test_auth_and_jwt.py`, `test_security_pentest_matrix.py`) | **Đạt (Verified)** |
| `NFR-SEC-03` | Cô lập sở hữu theo `owner_id` & chống IDOR (trả 404 đồng nhất) | `03`, `04`, `06` | Phase 2, 3, 4, 8, 9, 11 | `TC-IDOR-01..04` (`test_security_pentest_matrix.py`, `frontend/e2e/app.spec.ts`) | **Đạt (Verified)** |
| `NFR-SEC-04` | Bảo mật RustFS (bucket private, IAM tối thiểu, presigned ngắn hạn, không lộ host nội bộ) | `02`, `06` | Phase 1, 4, 11 | `TC-PRESIGN-01..04` (`test_rustfs_files.py`, `scripts/security-audit.ps1`) | **Đạt (Verified)** |
| `NFR-SEC-05` | Bảo mật mạng, Docker non-root & Nginx TLS/headers/rate-limit/SSE no-buffering | `02`, `06` | Phase 1, 9, 11 | `TC-LEAK-02`, `TC-SSE-01` (`test_nginx_edge.py`, `check-nginx.ps1`, `security-audit.ps1`, `trivy config`) | **Đạt (Verified)** |
| `NFR-SEC-06` | Chống upload độc hại & sandbox worker (magic bytes, zip/pixel/XML bomb, macro, PDF JS) | `02`, `06`, `tech-stack` | Phase 5, 11 | `TC-UPLOAD-02..06` (`test_file_validator.py`, `test_upload_validation_and_extraction.py`) | **Đạt (Verified)** |
| `NFR-SEC-07` | Chống Prompt Injection (nonce delimiter, Pydantic validate, phạm vi chat, output guardrail) | `05`, `06` | Phase 7, 9, 11 | `TC-PROMPT-01`, `TC-PROMPT-02` (`test_chat_prompt_and_sse.py`, `test_chat_sse.py`, `test_deepseek_and_scoring.py`) | **Đạt (Verified)** |
| `NFR-SEC-08` | Rate limit, khóa tạm lũy tiến, chống giả IP (`X-Forwarded-For`) & quota tài nguyên/token | `04`, `06` | Phase 1, 3, 4, 7, 8, 9, 11 | `TC-AUTH-04`, `TC-TEXT-03`, `TC-SSE-03` (`test_security_pentest_matrix.py`, `test_chat_sse.py`) | **Đạt (Verified)** |
| `NFR-SEC-09` | Audit logging phi-PII & exception handler thống nhất không lộ stacktrace | `03`, `04`, `06` | Phase 2, 3, 11 | `TC-LEAK-01`, `TC-VAL-01` (`test_logging_and_errors.py`, `test_security_pentest_matrix.py`) | **Đạt (Verified)** |
| `NFR-SEC-10` | Quét bảo mật tự động (`bandit`, `npm audit`, `trivy`, `gitleaks`, pentest) | `06`, `07`, `tech-stack` | Phase 1, 3, 10, 11 | `make release-check`, `scripts/security-audit.ps1`, `docs/security-review.md` | **Đạt (Verified)** |
| `NFR-PRIV-01` | Quyền riêng tư, không log PII/nội dung tệp, xóa sạch tài khoản/tệp & TTL tự động | `03`, `06` | Phase 2, 3, 4, 8, 11 | `TC-AUTH-08`, `TC-LEAK-01` (`test_auth_and_jwt.py`, `test_analysis_pipeline_e2e.py`, `frontend/e2e/app.spec.ts`) | **Đạt (Verified)** |
| `NFR-PERF-01` | Bất đồng bộ worker, timeout từng tín hiệu, SSE không đệm, cache theo nội dung, tải nhẹ | `02`, `05` | Phase 5–11 | `TC-FORENSIC-01`, `TC-SSE-01`, `scripts/load-smoke.py` | **Đạt (Verified)** |
| `NFR-REL-01` | Healthcheck, idempotency, retry backoff + circuit breaker DeepSeek, fallback, backup/restore | `02`, `05`, `tech-stack` | Phase 1, 4, 7–11 | `TC-TEXT-03`, `TC-RACE-01`, `test_security_pentest_matrix.py`, `scripts/backup-restore.ps1` | **Đạt (Verified)** |
| `NFR-A11Y-01` | Chuẩn WCAG AA (màu+chữ+icon, tương phản, bàn phím/focus, aria, responsive, dark/light) | `01`, `07` | Phase 10 | `TC-FE-01`, `TC-E2E-01` (`frontend/src/__tests__/a11y.test.tsx`, `frontend/e2e/app.spec.ts` + `@axe-core/playwright`) | **Đạt (Verified)** |

---

## 2. Mâu thuẫn nhỏ đã phát hiện & Quyết định đã Chốt (Phase 0–11)

1. **Đường dẫn cookie refresh**: chuẩn hóa thống nhất `Path=/api/v1/auth` khớp prefix API `/api/v1/auth/*`.
2. **Đường dẫn tài liệu prompt**: sử dụng cấu trúc thực tế `docs/_context.md` và `docs/phase-*.md`.
3. **Mạng Docker `egress`**: giữ 3 mạng tường minh `edge` (chỉ `nginx`), `internal: true` (toàn bộ dịch vụ nội bộ), `egress` (không publish port, chỉ `backend` và `worker` để gọi `api.deepseek.com`).
4. **Chống account enumeration khi đăng ký**: trả đồng nhất `202 Accepted` kèm dummy Argon2id cho email trùng.
5. **OCR & ClamAV**: giữ chế độ tùy chọn (tắt mặc định ở dev) để giữ image nhẹ và RAM hợp lý.
6. **DeepSeek client**: sử dụng `httpx` trực tiếp (kiểm soát tuyệt đối timeout/retry/circuit breaker/stream cancel/redaction).
