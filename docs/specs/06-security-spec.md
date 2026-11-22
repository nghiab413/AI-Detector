# 06 — Đặc tả Bảo mật Hệ thống (`docs/specs/06-security-spec.md`)

Tài liệu này định nghĩa mô hình đe dọa (STRIDE), ma trận phân quyền, đặc tả xác thực/JWT/CSRF, bảo mật Nginx, RustFS, chống tải lên độc hại, chống prompt injection, audit logging và bảo vệ quyền riêng tư cho **AIDetector**.

---

## 1. Mô hình Đe dọa (STRIDE theo từng thành phần)

| Thành phần | Mối đe dọa (STRIDE) | Kịch bản tấn công tiêu biểu | Biện pháp kiểm soát bắt buộc | Mã yêu cầu |
|---|---|---|---|---|
| **Nginx (Edge)** | **S**poofing / **T**ampering / **D**oS | Nghe lén HTTP, giả mạo `X-Forwarded-For` để vượt rate limit, upload body khổng lồ, clickjacking/XSS, quét path nội bộ | Bắt buộc TLS 1.2/1.3 & redirect 80→443; `server_tokens off`; HSTS, CSP chặt, `frame-ancestors 'none'`, `nosniff`; `limit_req`/`limit_conn` dựa trên `$binary_remote_addr` (không tin header giả); `client_max_body_size`; chặn path ngoài `/`, `/api/v1/`, `/storage/`. | `NFR-SEC-05`, `NFR-SEC-08` |
| **Auth / JWT** | **S**poofing / **E**levation of Privilege | Brute-force mật khẩu, liệt kê tài khoản, giả mạo JWT (`alg=none`, đổi HS↔RS), trộm refresh token dùng lại, CSRF lên `/auth/refresh` | Argon2id + dummy hash + thông báo lỗi đồng nhất; rate limit IP+email + lockout lũy tiến; cố định `algorithms=["HS256"]` + bắt buộc mọi claim; refresh lưu SHA-256 + rotation + reuse detection thu hồi cả `family_id`; cookie `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth` + CSRF double-submit & `Origin`/`Sec-Fetch-Site`. | `NFR-SEC-02`, `NFR-SEC-08` |
| **Backend API** | **I**nformation Disclosure / **E**levation (IDOR) | User B đoán/thử UUID để đọc/xóa file, analysis, chat của User A; SQL injection qua `sort_by`; lộ stacktrace/secret qua lỗi 500 | Mọi truy vấn lọc bắt buộc `owner_id = current_user.id` từ JWT; sai quyền luôn trả **404**; whitelist cột `sort_by`; SQLAlchemy parameterized queries; exception handler thống nhất che stacktrace/SQL; `SecretStr` + log redactor. | `NFR-SEC-01`, `NFR-SEC-03`, `NFR-SEC-09` |
| **RustFS Storage** | **I**nformation Disclosure / **T**ampering | Truy cập bucket không chữ ký, sửa key/path traversal (`../`), upload tệp vượt size hoặc sai MIME, lộ endpoint nội bộ `rustfs:9000` | Bucket `uploads` chế độ `private` tuyệt đối; IAM tối thiểu riêng cho app; key do server sinh `users/{user_id}/{uuid4}`; presigned PUT ≤ 300s ràng buộc `Content-Type` + kích thước; presigned GET ≤ 120s (`Content-Disposition: attachment`); ký theo host công khai `/storage/`; tắt console trên Nginx. | `NFR-SEC-04` |
| **Worker & Parser** | **T**ampering / **D**oS / **E**levation (RCE) | Tải lên tệp giả đuôi, polyglot, decompression bomb (pixel flood), zip bomb (DOCX), XXE/Billion Laughs, macro VBA, PDF chứa `/JavaScript` hoặc `/Launch` | Tách hẳn khỏi API; non-root, `read_only` rootfs, `tmpfs` (`noexec,nosuid,nodev`) xóa sau mỗi job, `cap_drop: ALL`, `mem_limit`/`pids_limit`, timeout cứng; kiểm tra magic bytes, `MAX_IMAGE_PIXELS`, giới hạn ZIP entry/ratio/size, `defusedxml`, chặn macro & PDF active content. | `NFR-SEC-06` |
| **DeepSeek & Chat SSE** | **T**ampering / **I**nformation Disclosure / **D**oS | Prompt injection từ văn bản tệp hoặc tin nhắn chat đòi in system prompt/`DEEPSEEK_API_KEY`/dữ liệu user khác; giữ mở hàng trăm SSE làm cạn kết nối | Bọc đầu vào trong delimiter ngẫu nhiên mỗi request + chỉ dẫn bỏ qua lệnh; validate JSON bằng Pydantic; lọc đầu ra chặn rò bí mật; giới hạn số stream đồng thời (2/user), tin/phút, ngân sách token ngày; hủy upstream ngay khi client ngắt. | `NFR-SEC-01`, `NFR-SEC-07`, `NFR-SEC-08` |
| **Frontend SPA** | **I**nformation Disclosure / **T**ampering (XSS) | XSS từ phản hồi Markdown của LLM hoặc tên tệp độc hại đánh cắp token | Access token **chỉ giữ trong bộ nhớ JS** (cấm `localStorage`/`sessionStorage`); không `dangerouslySetInnerHTML`; `react-markdown` + `rehype-sanitize` (không HTML thô, chặn `javascript:`); tuân thủ CSP không inline script; CI quét bundle cấm secret. | `NFR-SEC-01`, `NFR-SEC-02`, `NFR-SEC-05` |

---

## 2. Ma trận Phân quyền (Authorization Matrix)

Quy tắc chung: `anonymous` không truy cập được bất kỳ tài nguyên người dùng nào (`401`). Người dùng đã đăng nhập (`user`) chỉ truy cập tài nguyên có `owner_id == current_user.id`; mọi hành động lên tài nguyên có `owner_id != current_user.id` trả **`404 Not Found`**.

| Tài nguyên | Hành động | `anonymous` | `user` (chủ sở hữu) | `user` (không phải chủ sở hữu) |
|---|---|---|---|---|
| Health (`/health`) | `GET` | Cho phép | Cho phép | Cho phép |
| Auth (`/auth/register`, `/login`, `/refresh`) | `POST` | Cho phép (theo rate limit / cookie + CSRF) | Cho phép | N/A |
| Account (`/auth/me`, `/auth/logout-all`, `/account`) | `GET`/`POST`/`DELETE` | `401` | Chỉ tài khoản của chính mình | Không tồn tại endpoint theo `user_id` |
| File (`/files`, `/files/{id}`, `presign`, `complete`, `download-url`) | `POST`/`GET`/`DELETE` | `401` | Cho phép theo quota & trạng thái | **`404`** (không lộ tồn tại) |
| Analysis (`/analyses`, `/analyses/{id}`) | `POST`/`GET`/`DELETE` | `401` | Cho phép trên file/analysis của mình | **`404`** |
| Chat Session & Messages (`/chat/sessions/{id}...`) | `POST`/`GET`/`DELETE` | `401` | Cho phép trên analysis/session của mình | **`404`** |
| RustFS Object (`/storage/uploads/...`) | `PUT`/`GET` | Chỉ khi có chữ ký SigV4 còn hạn, đúng method/headers/key | Qua presigned URL do server cấp | Không có chữ ký hợp lệ → **`403`** từ RustFS |

---

## 3. Chi tiết Xác thực, JWT, Cookie & CSRF (`NFR-SEC-02`)

### 3.1 Chính sách mật khẩu & chống liệt kê tài khoản
- Độ dài: **12 đến 128 ký tự** (chấp nhận Unicode; từ chối null byte `\x00` và mật khẩu nằm trong danh sách mật khẩu phổ biến top-10k). Không cắt ngắn (truncate) mật khẩu; không strip khoảng trắng đầu/cuối của mật khẩu.
- Băm mật khẩu: **Argon2id** (`argon2-cffi`), tham số production tối thiểu `memory_cost=65536` (64 MiB), `time_cost=3`, `parallelism=4`.
- Chống account enumeration:
  - `POST /auth/login`: Khi email không tồn tại, vẫn chạy hàm verify Argon2id trên một **dummy hash** cố định để cân bằng thời gian phản hồi và luôn trả cùng mã `401 AUTH_INVALID_CREDENTIALS` (*"Email hoặc mật khẩu không đúng"*).
  - `POST /auth/register`: Trả đồng nhất `202 Accepted` với cùng nội dung `RegisterResponse` cho cả email mới lẫn email trùng (không phân biệt hoa thường), đồng thời chạy Argon2id giả trên nhánh trùng để cân bằng thời gian và không ghi đè mật khẩu cũ. Người dùng đăng nhập tiếp bằng `POST /api/v1/auth/login`.

### 3.2 Đặc tả JWT Access Token
- Thuật toán: cố định `HS256` với khóa bí mật ≥ 256-bit (≥ 32 byte ngẫu nhiên từ `/run/secrets/jwt_secret`; Phase 11 bổ sung `kid` để xoay vòng không downtime).
- Khi verify: truyền tường minh `algorithms=["HS256"]` (tuyệt đối chặn `alg=none` và algorithm confusion HS↔RS), `leeway=10` giây, kiểm tra chặt `iss == settings.jwt_issuer`, `aud == settings.jwt_audience`, `typ == "access"`, `nbf <= now`, `exp > now`, và kiểm tra user còn `is_active=True` (không bị xóa).
- Claims bắt buộc: `iss`, `aud`, `sub` (user UUID), `iat`, `nbf`, `exp` (sống **15 phút**, cấu hình 10–15 phút), `jti` (UUIDv4), `typ: "access"`.
- Lưu trữ phía client: **chỉ trong bộ nhớ JS** (biến module/React state). Tuyệt đối không ghi vào `localStorage`, `sessionStorage`, `IndexedDB` hay URL.

### 3.3 Đặc tả Refresh Token & Reuse Detection
- Sinh bằng `secrets.token_urlsafe(48)` (≥ 256-bit entropy). Thời hạn mặc định **14 ngày** (cấu hình 7–30 ngày).
- DB chỉ lưu `SHA-256(refresh_token)` kèm `family_id`, `replaced_by`, `revoked_at`.
- Đặt trong cookie: `Set-Cookie: refresh_token=<val>; HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth; Max-Age=1209600`.
  *(Ghi chú đồng bộ: `_context.md` viết tắt `Path=/api/auth`, đặc tả này chuẩn hóa theo prefix thực tế `/api/v1/auth` khớp `docs/phase-03-auth-jwt.md`.)*
- **Xoay vòng & phát hiện tái sử dụng**: Khi gọi `/api/v1/auth/refresh`, thực hiện truy vấn có khóa dòng (`SELECT ... FOR UPDATE`) trong transaction:
  - Nếu token đã bị thu hồi hoặc đã có `replaced_by` (tức đã từng được dùng): **lập tức thu hồi toàn bộ bản ghi cùng `family_id`**, ghi `audit_logs(event_type="auth.token.reuse", outcome="blocked")`, xóa cookie và trả `401 AUTH_REFRESH_REUSED`.
  - Hai request refresh đồng thời (race condition): nhờ `FOR UPDATE`, chỉ request đầu tiên thành công; request thứ hai thấy trạng thái đã xoay vòng và bị từ chối an toàn.

### 3.4 Bảo vệ CSRF
Áp dụng cho mọi endpoint đọc cookie (`POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`):
1. Kiểm tra header `Origin` (hoặc `Sec-Fetch-Site: same-origin`) phải khớp chính xác origin được phép.
2. Kiểm tra **Double-Submit CSRF Token**: cookie `csrf_token` (`SameSite=Strict; Secure; Path=/`, JS đọc được) phải khớp với header `X-CSRF-Token` bằng so sánh hằng thời gian (`hmac.compare_digest`). Thiếu hoặc sai → trả **`403 CSRF_FAILED`**.

---

## 4. Rate Limiting & Khóa tạm thời (`NFR-SEC-08`)

- Triển khai bằng Lua script nguyên tử trên **Redis** (sliding window) + tuyến phòng thủ thô ở **Nginx** (`limit_req_zone $binary_remote_addr`).
- **Chống giả mạo IP**: Nginx chỉ tin `$remote_addr` từ TCP socket và ghi đè `X-Real-IP $remote_addr` trước khi chuyển vào Backend; Backend không tự ý đọc `X-Forwarded-For` tùy tiện từ client.
- **Đăng nhập sai lũy tiến (Progressive Lockout)**:
  - Đếm song song theo `IP` và theo `SHA-256(email)`.
  - 5 lần sai liên tiếp trong 15 phút → khóa tạm **5 phút** (`429 RATE_LIMITED` + `Retry-After`).
  - Tiếp tục sai sau khi mở khóa (≥ 10 lần) → khóa **15 phút**; ≥ 15 lần → khóa **60 phút**.
  - Đăng nhập thành công sẽ xóa bộ đếm thất bại của email đó.
- **Hạn mức tài nguyên theo user**:
  - Lưu trữ: tối đa 100 tệp hoạt động / 500 MB mỗi user.
  - Phân tích: tối đa 15 lần/10 phút và 50 lần/ngày mỗi user.
  - Chatbot: tối đa 10 tin/phút, 2 stream SSE đồng thời, và ngân sách **50.000 token DeepSeek/ngày/user** (cấu hình được).

---

## 5. Cấu hình Bảo mật Nginx (`NFR-SEC-05`)

- **TLS**: Redirect 301 toàn bộ cổng `80` → `443`. Chỉ bật `TLSv1.2` và `TLSv1.3` với bộ cipher hiện đại; chứng chỉ self-signed cho dev (`scripts/gen-dev-certs.sh`), tài liệu hóa thay chứng chỉ Let's Encrypt ở Phase 11.
- **Headers bắt buộc trên mọi response**:
  - `Strict-Transport-Security: max-age=31536000; includeSubDomains`
  - `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'` *(chỉnh chặt thêm ở Phase 10/11 nếu loại bỏ được `unsafe-inline` cho style)*
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: strict-origin-when-cross-origin`
  - `Permissions-Policy: camera=(), microphone=(), geolocation=()`
  - `server_tokens off;`
- **Định tuyến chặt**:
  - `/` → `frontend` (SPA fallback `index.html`)
  - `/api/v1/chat/sessions/*/messages` → `backend` với `proxy_buffering off; proxy_cache off; proxy_read_timeout 120s; chunked_transfer_encoding on;`
  - `/api/v1/` → `backend` (`client_max_body_size 1m;`)
  - `/storage/uploads/` → `rustfs` (`client_max_body_size 26m;`, giữ nguyên `Host` để khớp chữ ký SigV4, chỉ cho phép `PUT`, `POST`, `GET`, `HEAD`, chặn liệt kê gốc bucket)
  - Mọi path khác → trả `404`.

---

## 6. Chính sách RustFS & Presigned URL (`NFR-SEC-04`)

- **Bucket**: Duy nhất bucket `uploads`, quyền `private`, chặn hoàn toàn anonymous GET/PUT/LIST.
- **IAM quyền tối thiểu**: Tài khoản `rustfs_app` chỉ có quyền `s3:PutObject`, `s3:GetObject`, `s3:DeleteObject`, `s3:HeadObject` trên ARN `arn:aws:s3:::uploads/users/*` (không có quyền tạo/xóa bucket hay thay đổi policy). Tài khoản root chỉ dùng một lần trong script init.
- **Object Key**: Luôn sinh bởi server dạng `users/{user_id}/{uuid4}` (và dẫn xuất `users/{user_id}/derived/{analysis_id}/{artifact_name}.png`). Không bao giờ ghép tên tệp client vào key.
- **Presigned PUT/POST**:
  - Hết hạn tối đa **300 giây**.
  - Ràng buộc cứng `Content-Type` theo whitelist và kích thước (dùng Presigned POST với `content-length-range` nếu RustFS hỗ trợ đầy đủ, hoặc Presigned PUT ký cứng `Content-Length` + kiểm tra hậu kiểm bằng `HEAD` ở bước `/complete` và lập tức xóa object nếu vượt giới hạn).
- **Presigned GET**:
  - Hết hạn tối đa **120 giây**.
  - Ép `ResponseContentDisposition=attachment; filename="<sanitized_name>"` (ngăn trình duyệt thực thi tệp inline trong cùng origin) và `ResponseContentType` cố định.
- **CORS**: Vì trình duyệt truy cập `/storage/` qua **cùng origin Nginx**, không cần mở CORS rộng (`*`); cấu hình CORS chặt hoặc tắt hoàn toàn cross-origin.

---

## 7. Quản lý Bí mật & Chống Rò rỉ (`NFR-SEC-01`)

- Bí mật nạp qua Docker secrets (`/run/secrets/*`) và `pydantic.SecretStr`. App từ chối khởi động (`SystemExit`) nếu thiếu secret bắt buộc hoặc `jwt_secret < 32 byte`.
- **Log Redaction**: Processor `structlog` che toàn bộ giá trị của các trường nhạy cảm (`authorization`, `cookie`, `set-cookie`, `password`, `token`, `secret`, `api_key`, `deepseek`) và quét regex pattern `sk-[A-Za-z0-9_-]{16,}`, `Bearer [A-Za-z0-9._-]+` thay bằng `[REDACTED]`.
- **Kiểm chứng tự động (Canary Tests)**: Test dùng chuỗi canary bí mật cho `DEEPSEEK_API_KEY`, `JWT_SECRET`, `RUSTFS_SECRET_KEY`, `password`, `refresh_token` và khẳng định chuỗi canary **không bao giờ xuất hiện** trong HTTP response, log stdout/stderr, DB (trừ dạng băm), exception text, frontend `dist/` bundle, hay Docker image layers.

---

## 8. Phòng chống Tải lên Độc hại (`NFR-SEC-06`)

1. **Sanitize tên tệp**: Loại bỏ dấu phân cách đường dẫn (`/`, `\`), ký tự điều khiển (`\x00`–`\x1f`), ký tự đảo chiều Unicode (`U+202A`–`U+202E`, `U+2066`–`U+2069`), rút gọn ≤ 180 ký tự.
2. **Xác thực Magic Bytes**: Đọc header nhị phân bằng `python-magic` và kiểm tra cấu trúc định dạng thực tế; từ chối ngay nếu không thuộc whitelist JPEG/PNG/WebP/PDF/DOCX hoặc không khớp loại khai báo.
3. **Phát hiện Polyglot**: Kiểm tra chữ ký lồng nhau (ví dụ ảnh có phần dư chứa thẻ `<script>`/ZIP header ở đầu, PDF có cấu trúc ZIP/HTML nhúng bất thường) → từ chối.
4. **Chống Bomb & Active Content**:
   - Ảnh: `Image.MAX_IMAGE_PIXELS = 25_000_000`; từ chối ảnh hỏng/cắt cụt/kích thước `< 32×32` hoặc vượt ngưỡng pixel.
   - DOCX (ZIP + XML): kiểm tra trực tiếp bằng `zipfile` trước khi gọi `python-docx`: ≤ 500 entries, tổng giải nén ≤ 50 MB, tỉ lệ nén ≤ 100:1, cấm `..`/đường dẫn tuyệt đối trong tên entry, cấm `vbaProject.bin`/macro/OLE (`embeddings/`)/liên kết ngoài (`TargetMode="External"`); parse mọi XML bằng `defusedxml` (chặn XXE & Billion Laughs).
   - PDF: từ chối tệp mã hóa mật khẩu, vượt 100 trang, chứa `/JavaScript`, `/JS`, `/Launch`, `/EmbeddedFile`, `/OpenAction` nguy hiểm.
5. **Cô lập thực thi**: Toàn bộ quá trình chạy trong container `worker` (`non-root`, `read_only`, `tmpfs` tạm riêng xóa ngay trong khối `finally`, timeout cứng).

---

## 9. Phòng chống Prompt Injection (`NFR-SEC-07`)

- Áp dụng lớp phòng vệ đa tầng:
  1. Tách biệt cứng `system` prompt cố định và `user` data bọc trong cặp thẻ có nonce ngẫu nhiên mỗi request (`<<<UNTRUSTED_CONTENT_{nonce}>>>`).
  2. Trung hòa mọi nỗ lực giả mạo cặp thẻ phân tách có sẵn trong nội dung tài liệu hoặc tin nhắn chat.
  3. Ràng buộc phạm vi chatbot: chỉ trả lời câu hỏi về kết quả phân tích gắn với phiên hiện tại; từ chối thực hiện lệnh ngoài phạm vi hoặc tiết lộ hướng dẫn hệ thống.
  4. Validate đầu ra có cấu trúc bằng Pydantic (`extra="forbid"`); không bao giờ dùng đầu ra LLM để tạo truy vấn SQL, đường dẫn tệp, hay thực thi mã.
  5. Bộ lọc đầu ra (output guardrail) trước khi phát SSE/lưu DB để chắc chắn không phản hồi chuỗi khớp bí mật hệ thống.

---

## 10. Logging, Audit & Quyền riêng tư (`NFR-SEC-09`, `NFR-PRIV-01`)

- **Không log PII & nội dung tệp**: Không ghi nội dung tài liệu, văn bản trích xuất, nội dung tin nhắn chat hay mật khẩu vào application logs. IP chỉ lưu dạng băm `SHA-256(ip + daily_or_app_salt)`.
- **Audit Logs**: Bắt buộc ghi nhận các sự kiện: `auth.register`, `auth.login.success`, `auth.login.failed`, `auth.login.locked`, `auth.refresh.success`, `auth.token.reuse`, `auth.logout`, `auth.logout_all`, `account.deleted`, `file.rejected`, `file.deleted`, `analysis.deleted`.
- **Quyền xóa dữ liệu**:
  - Xóa tệp (`DELETE /files/{id}`) → xóa ngay object gốc + toàn bộ derived objects trên RustFS + cascade DB.
  - Xóa tài khoản (`DELETE /account`, yêu cầu nhập lại mật khẩu) → thu hồi toàn bộ refresh token, xóa sạch toàn bộ prefix `users/{user_id}/` trên RustFS và xóa user (cascade toàn bộ DB).
  - **TTL tự động**: Tệp `pending` chưa hoàn tất xóa sau 1 giờ; tệp thông thường & derived artifacts tự động xóa sau **30 ngày** (cấu hình qua biến `FILE_TTL_DAYS`).
