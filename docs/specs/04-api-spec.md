# 04 — Đặc tả API (`docs/specs/04-api-spec.md`)

Tất cả endpoint nghiệp vụ đặt dưới tiền tố **`/api/v1`**, chỉ truy cập qua Nginx HTTPS cùng origin. Mọi payload JSON được validate nghiêm ngặt bằng Pydantic v2 (`extra="forbid"`).

---

## 1. Quy ước chung

- **Header xác thực**: `Authorization: Bearer <access_token>` cho mọi endpoint yêu cầu đăng nhập.
- **Header CSRF** (chỉ cho các endpoint dùng cookie refresh `/api/v1/auth/refresh` và `/api/v1/auth/logout`): `X-CSRF-Token: <csrf_token>` khớp cookie CSRF double-submit + xác thực `Origin`/`Sec-Fetch-Site`.
- **Header tương quan**: Mọi response trả `X-Request-ID` để đối chiếu log mà không lộ chi tiết nội bộ.
- **Quy tắc chống IDOR (`NFR-SEC-03`)**: Mọi tài nguyên theo `{id}` không tồn tại **hoặc thuộc sở hữu người khác** đều trả thống nhất **`404 Not Found`** với cùng mã lỗi `RESOURCE_NOT_FOUND`.

---

## 2. Định dạng Lỗi Thống nhất

Mọi lỗi (`4xx`, `5xx`) trả JSON theo cấu trúc duy nhất:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Dữ liệu đầu vào không hợp lệ.",
    "request_id": "req_01JXYZ9A2B3C4D",
    "details": [
      {
        "field": "size_bytes",
        "message": "Kích thước tệp vượt quá giới hạn cho phép."
      }
    ]
  }
}
```

| HTTP Status | Mã `error.code` chuẩn | Khi nào trả |
|---|---|---|
| `400` | `BAD_REQUEST`, `FILE_NOT_READY`, `UPLOAD_INCOMPLETE` | Trạng thái nghiệp vụ không hợp lệ |
| `401` | `AUTH_INVALID_CREDENTIALS`, `AUTH_TOKEN_INVALID`, `AUTH_TOKEN_EXPIRED`, `AUTH_REFRESH_REUSED` | Chưa xác thực hoặc token/phiên không hợp lệ |
| `403` | `CSRF_FAILED`, `ACCOUNT_DISABLED`, `QUOTA_EXCEEDED`, `TOKEN_BUDGET_EXCEEDED` | Vi phạm CSRF hoặc vượt hạn mức sử dụng |
| `404` | `RESOURCE_NOT_FOUND` | Không tìm thấy tài nguyên hoặc thuộc user khác |
| `409` | `CONFLICT` | Xung đột trạng thái / race condition không thể tự gộp |
| `413` | `PAYLOAD_TOO_LARGE` | Request body vượt giới hạn |
| `422` | `VALIDATION_ERROR` | Lỗi schema Pydantic (kiểu sai, thiếu trường, trường thừa) |
| `429` | `RATE_LIMITED` | Vượt tần suất hoặc tài khoản bị khóa tạm (kèm header `Retry-After`) |
| `500` | `INTERNAL_ERROR` | Lỗi hệ thống nội bộ (**không bao giờ** trả stacktrace/SQL/path) |
| `503` | `UPSTREAM_UNAVAILABLE` | Dịch vụ phụ tạm gián đoạn |

---

## 3. Bảng Danh sách Endpoint (`/api/v1`)

### 3.1 Hệ thống & Xác thực
| Method | Path | Auth | Request Schema | Response (Status) | Mã lỗi chính | Rate Limit |
|---|---|---|---|---|---|---|
| `GET` | `/api/v1/health` | Công khai | — | `200 HealthResponse` | `503` | 60 req/phút/IP |
| `POST` | `/api/v1/auth/register` | Công khai | `RegisterRequest` | `202 RegisterResponse` (phản hồi & thời gian đồng nhất cho email mới/trùng để chống account enumeration) | `422`, `429` | 5 req/15 phút/IP |
| `POST` | `/api/v1/auth/login` | Công khai | `LoginRequest` | `200 AuthTokenResponse` + Set-Cookie `refresh_token` | `401`, `422`, `429` | 10 req/15 phút/IP & 5 lần sai/email → khóa lũy tiến |
| `POST` | `/api/v1/auth/refresh` | Cookie `refresh_token` + CSRF | — | `200 AuthTokenResponse` + Set-Cookie mới | `401`, `403`, `429` | 30 req/15 phút/IP |
| `POST` | `/api/v1/auth/logout` | Cookie `refresh_token` + CSRF (hoặc Bearer) | — | `204 No Content` + Xóa cookie | `401`, `403` | 30 req/15 phút/IP |
| `POST` | `/api/v1/auth/logout-all` | Bearer JWT | — | `204 No Content` + Xóa cookie | `401` | 10 req/15 phút/user |
| `GET` | `/api/v1/auth/me` | Bearer JWT | — | `200 UserPublic` | `401` | 60 req/phút/user |
| `DELETE` | `/api/v1/account` | Bearer JWT | `DeleteAccountRequest` | `204 No Content` + Xóa cookie | `401`, `422`, `429` | 3 req/giờ/user |

### 3.2 Quản lý Tệp (RustFS Presigned Flow)
| Method | Path | Auth | Request Schema | Response (Status) | Mã lỗi chính | Rate Limit |
|---|---|---|---|---|---|---|
| `POST` | `/api/v1/files/presign-upload` | Bearer JWT | `PresignUploadRequest` | `201 PresignUploadResponse` | `401`, `403` (quota), `422`, `429` | 20 req/10 phút/user |
| `POST` | `/api/v1/files/{id}/complete` | Bearer JWT (owner) | — | `202 FileOut` (idempotent nếu đã `uploaded`/`validating`/`ready`) | `400`, `401`, `404`, `409`, `429` | 30 req/10 phút/user |
| `GET` | `/api/v1/files` | Bearer JWT (owner) | Query: `status?`, `file_category?`, `limit=20(1..100)`, `offset=0` | `200 PaginatedFiles` | `401`, `422` | 60 req/phút/user |
| `GET` | `/api/v1/files/{id}` | Bearer JWT (owner) | — | `200 FileOut` | `401`, `404` | 60 req/phút/user |
| `GET` | `/api/v1/files/{id}/download-url` | Bearer JWT (owner) | — | `200 FileDownloadUrlResponse` (TTL ≤ 120s) | `400` (chưa sẵn sàng), `401`, `404`, `429` | 30 req/10 phút/user |
| `DELETE` | `/api/v1/files/{id}` | Bearer JWT (owner) | — | `204 No Content` | `401`, `404` | 30 req/10 phút/user |

### 3.3 Phân tích & Báo cáo
| Method | Path | Auth | Request Schema | Response (Status) | Mã lỗi chính | Rate Limit |
|---|---|---|---|---|---|---|
| `POST` | `/api/v1/analyses` | Bearer JWT (owner của `file_id`) | `CreateAnalysisRequest` | `202 AnalysisResult` (hoặc `200` nếu idempotent đã `done`) | `400` (`FILE_NOT_READY`), `401`, `403` (quota), `404`, `422`, `429` | 15 req/10 phút/user; tối đa 50/ngày |
| `GET` | `/api/v1/analyses` | Bearer JWT (owner) | Query: `status?`, `file_category?`, `sort_by` (whitelist: `created_at`, `ai_probability`, `manipulation_probability`), `sort_order` (`asc`/`desc`), `limit(1..100)`, `offset(>=0)` | `200 PaginatedAnalyses` | `401`, `422` | 60 req/phút/user |
| `GET` | `/api/v1/analyses/{id}` | Bearer JWT (owner) | — | `200 AnalysisResult` | `401`, `404` | 120 req/phút/user (hỗ trợ polling) |
| `DELETE` | `/api/v1/analyses/{id}` | Bearer JWT (owner) | — | `204 No Content` | `401`, `404` | 30 req/10 phút/user |

### 3.4 Chatbot Giải thích (SSE)
| Method | Path | Auth | Request Schema | Response (Status) | Mã lỗi chính | Rate Limit |
|---|---|---|---|---|---|---|
| `POST` | `/api/v1/chat/sessions` | Bearer JWT (owner của `analysis_id`) | `CreateChatSessionRequest` | `201 ChatSessionOut` | `400` (analysis chưa `done`), `401`, `404`, `422`, `429` | 20 req/10 phút/user |
| `GET` | `/api/v1/chat/sessions/{id}` | Bearer JWT (owner) | — | `200 ChatSessionDetail` | `401`, `404` | 60 req/phút/user |
| `DELETE` | `/api/v1/chat/sessions/{id}` | Bearer JWT (owner) | — | `204 No Content` | `401`, `404` | 30 req/10 phút/user |
| `POST` | `/api/v1/chat/sessions/{id}/messages` | Bearer JWT (owner) | `SendChatMessageRequest` (`content`: 1..2000 ký tự) | `200 text/event-stream` (SSE) | `401`, `403` (token budget), `404`, `422`, `429` (và lỗi trong stream qua `event: error`) | 10 tin/phút/user; tối đa 2 stream đồng thời/user |

---

## 4. Định dạng Sự kiện SSE (`/api/v1/chat/sessions/{id}/messages`)

- **Response Headers bắt buộc**:
  - `Content-Type: text/event-stream; charset=utf-8`
  - `Cache-Control: no-cache, no-transform`
  - `Connection: keep-alive`
  - `X-Accel-Buffering: no`
- **Heartbeat**: Mỗi `15 giây` không có token mới, backend gửi dòng comment SSE `: heartbeat\n\n` để giữ kết nối qua proxy.
- **Các loại sự kiện**:
  1. `event: token` — Gửi từng đoạn văn bản stream từ DeepSeek:
     ```text
     event: token
     data: {"delta":"Dựa trên tín hiệu ELA (0.82), "}
     ```
  2. `event: done` — Luôn là sự kiện cuối cùng khi hoàn tất bình thường, chứa ID tin nhắn assistant đã lưu:
     ```text
     event: done
     data: {"message_id":"7e4c...","truncated":false,"token_count":184}
     ```
  3. `event: error` — Gửi khi upstream lỗi 429/5xx/timeout hoặc vượt giới hạn giữa chừng (không lộ chi tiết nội bộ/key):
     ```text
     event: error
     data: {"code":"UPSTREAM_UNAVAILABLE","message":"Trợ lý tạm thời bận, vui lòng thử lại sau ít phút."}
     ```
- **Hành vi khi access token hết hạn giữa chừng stream**: Stream đã xác thực lúc bắt đầu được phép chạy tiếp tối đa trong giới hạn `stream_max_duration_seconds` (mặc định `90 giây`); mọi request mới sau đó phải refresh access token.

---

## 5. Schema `AnalysisResult` (Đầu ra phân tích chuẩn)

```json
{
  "id": "b1f2c3d4-0000-4000-8000-000000000001",
  "file_id": "a1b2c3d4-0000-4000-8000-000000000002",
  "status": "done",
  "progress": 100,
  "algorithm_version": "v1.0.0",
  "ai_probability": 24.5,
  "manipulation_probability": 76.2,
  "confidence": 68.0,
  "verdict_level": "high",
  "disclaimer": "Kết quả trên chỉ là ước lượng xác suất dựa trên các tín hiệu kỹ thuật tự động, KHÔNG phải bằng chứng pháp lý hay khẳng định chắc chắn.",
  "signals": [
    {
      "signal_name": "img_ela",
      "display_name": "Phân tích mức lỗi nén (ELA)",
      "target_axis": "manipulation",
      "value": 0.82,
      "weight": 0.28,
      "effective_weight": 0.31,
      "status": "ok",
      "evidence": "Vùng góc phải có sai lệch mức nén cao hơn rõ rệt so với phần nền xung quanh.",
      "details": {
        "max_block_zscore": 4.1,
        "suspect_area_ratio": 0.14
      }
    }
  ],
  "explanation": "Ảnh ít có dấu hiệu được tạo hoàn toàn bằng AI, nhưng nhiều tín hiệu pháp y ảnh cho thấy khả năng cao có vùng đã được chỉnh sửa hoặc ghép đè.",
  "remediation": [
    {
      "title": "Yêu cầu tệp ảnh gốc chưa qua chỉnh sửa",
      "description": "Đề nghị nguồn cung cấp gửi tệp gốc trực tiếp từ máy ảnh/điện thoại (RAW/HEIC/JPEG gốc) để đối chiếu EXIF và độ phân giải.",
      "priority": "high"
    }
  ],
  "limitations": [
    "Ảnh thiếu thông tin C2PA/Content Credentials nên không thể xác minh chữ ký nguồn gốc mật mã.",
    "Nếu ảnh từng bị nén lại qua mạng xã hội, độ nhạy của tín hiệu ELA và phổ tần số có thể suy giảm."
  ],
  "suspicious_spans": [],
  "artifacts": [
    {
      "kind": "ela_heatmap",
      "label": "Bản đồ nhiệt vùng nghi chỉnh sửa (ELA)",
      "url": "https://localhost/storage/uploads/users/.../derived/.../ela.png?X-Amz-...",
      "expires_at": "2026-11-22T13:35:00Z"
    }
  ],
  "error_code": null,
  "created_at": "2026-11-22T13:30:00Z",
  "completed_at": "2026-11-22T13:30:08Z"
}
```

> *Ghi chú*: Ở Phase 8, ví dụ JSON chạy thực tế từ pipeline hoàn chỉnh sẽ được đối chiếu và cập nhật bổ sung vào mục này theo Definition of Done của Phase 8.
