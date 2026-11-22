# 01 — Đặc tả Sản phẩm (`docs/specs/01-product-spec.md`)

Tài liệu này mô tả người dùng mục tiêu, câu chuyện người dùng, phạm vi sản phẩm, luồng tương tác chính, khung giao diện (wireframe dạng văn bản), quy ước diễn giải điểm số và giới hạn định dạng đầu vào cho hệ thống **AIDetector**.

---

## 1. Persona (Người dùng mục tiêu)

| Persona | Vai trò | Nhu cầu chính | Mức am hiểu kỹ thuật |
|---|---|---|---|
| **P1 — Biên tập viên / Nhà báo** | Kiểm chứng ảnh và bài viết cộng tác viên trước khi xuất bản | Nhanh chóng biết ảnh có dấu hiệu cắt ghép/tạo bằng AI hay bài viết có dấu hiệu sinh tự động không, kèm lý do dễ hiểu để trao đổi lại với tác giả | Thấp – Trung bình |
| **P2 — Giảng viên / Quản lý đào tạo** | Rà soát báo cáo, tiểu luận (PDF, DOCX) | Xem đoạn văn bản nào có dấu hiệu bất thường, metadata chỉnh sửa của tài liệu, có cảnh báo rõ ràng để không kết luận oan | Thấp – Trung bình |
| **P3 — Nhân viên kiểm duyệt / Pháp chế nội bộ** | Sàng lọc chứng từ, ảnh minh chứng trước khi chuyển thẩm định chuyên sâu | Cần bằng chứng kỹ thuật có cấu trúc (EXIF, C2PA, heatmap ELA, lịch sử revision) và hướng dẫn các bước xác minh bổ sung | Trung bình – Cao |

---

## 2. Phạm vi Sản phẩm

### 2.1 Trong phạm vi (In-scope)
- Quản lý tài khoản cá nhân: đăng ký, đăng nhập, đăng xuất (1 thiết bị / mọi thiết bị), xóa tài khoản cùng toàn bộ dữ liệu (`FR-AUTH-01`..`FR-AUTH-06`).
- Tải lên an toàn tệp **ảnh** (`JPEG`, `PNG`, `WebP`) và **tài liệu** (`PDF`, `DOCX`) qua presigned URL (`FR-FILE-01`..`FR-FILE-05`).
- Phân tích bất đồng bộ qua hàng đợi worker:
  - Ảnh: pháp y ảnh cục bộ đa tín hiệu + sinh lớp phủ heatmap vùng nghi chỉnh sửa (`FR-DET-01`).
  - Tài liệu: trích xuất văn bản, metadata, tracked changes, ảnh nhúng + tín hiệu thống kê văn bản + đánh giá phụ từ DeepSeek (`FR-DET-02`, `FR-DET-03`).
- Tổng hợp điểm `% khả năng do AI tạo` (`ai_probability`) và `% khả năng đã bị chỉnh sửa` (`manipulation_probability`), kèm `confidence`, `verdict_level`, giải thích bằng tiếng Việt dễ hiểu, danh sách bằng chứng tín hiệu và hướng khắc phục/kiểm chứng (`FR-DET-04`, `FR-DET-05`, `FR-ANA-01`..`FR-ANA-03`).
- Chatbot giải thích theo thời gian thực (SSE streaming) gắn với từng kết quả phân tích (`FR-CHAT-01`..`FR-CHAT-03`).
- Giao diện web React trực quan, responsive, tiếng Việt, đạt chuẩn tiếp cận WCAG AA (`FR-UI-01`..`FR-UI-05`, `NFR-A11Y-01`).

### 2.2 Ngoài phạm vi (Out-of-scope)
- Không phân tích video, âm thanh (audio), tệp thực thi, tệp nén `.zip/.rar`, định dạng Office cũ (`.doc`, `.ppt`, `.xls`).
- Không hỗ trợ chia sẻ công khai kết quả phân tích giữa nhiều người dùng hoặc tính năng nhóm/tổ chức (multi-tenant team).
- Không cung cấp chứng thư giám định có giá trị pháp lý; mọi kết quả chỉ mang tính **hỗ trợ sàng lọc và ước lượng xác suất**.
- Không huấn luyện lại mô hình AI từ dữ liệu người dùng tải lên.

---

## 3. User Stories & Mã yêu cầu

| ID | User Story | Tiêu chí chấp nhận chính |
|---|---|---|
| `FR-AUTH-01` | Là người dùng mới, tôi muốn đăng ký bằng email và mật khẩu mạnh để có không gian phân tích riêng. | Email chuẩn hóa lowercase; mật khẩu 12–128 ký tự, chặn mật khẩu phổ biến; không tiết lộ email đã tồn tại hay chưa qua thông báo/thời gian. |
| `FR-AUTH-02` | Là người dùng đã có tài khoản, tôi muốn đăng nhập an toàn để truy cập dữ liệu của mình. | Trả access token (10–15 phút) trong JSON và refresh token trong cookie `HttpOnly; Secure; SameSite=Strict`; giới hạn tần suất & khóa tạm khi nhập sai nhiều lần. |
| `FR-AUTH-03` | Là người dùng, phiên làm việc của tôi tự gia hạn mượt mà mà không lưu token trong `localStorage`. | Refresh xoay vòng token mới; nếu phát hiện tái sử dụng token cũ lập tức thu hồi toàn bộ họ token (`family_id`). |
| `FR-AUTH-04` | Là người dùng, tôi muốn đăng xuất thiết bị hiện tại hoặc đăng xuất tất cả thiết bị. | Thu hồi refresh token liên quan và xóa cookie ngay lập tức. |
| `FR-AUTH-06` | Là người dùng, tôi muốn xóa vĩnh viễn tài khoản và mọi tệp/kết quả của mình. | Yêu cầu nhập lại mật khẩu; xóa bản ghi DB (cascade) và xóa toàn bộ object gốc + dẫn xuất trên RustFS. |
| `FR-FILE-01` | Là người dùng, tôi muốn tải ảnh hoặc tài liệu lên nhanh và an toàn. | Xin presigned URL ngắn hạn; server kiểm tra whitelist định dạng/dung lượng/hạn mức và sinh object key riêng `users/{user_id}/{uuid4}`. |
| `FR-FILE-03` | Là hệ thống, mọi tệp tải lên phải được xác thực magic bytes và trích xuất trong worker cô lập. | Tệp giả đuôi, zip bomb, ảnh pixel flood, macro, PDF có JS bị chuyển `rejected` với lý do an toàn. |
| `FR-ANA-01` | Là người dùng, tôi muốn kích hoạt phân tích tệp hợp lệ và theo dõi tiến trình. | Chuyển trạng thái `queued → running → done | failed`, hiển thị `%` tiến trình. |
| `FR-ANA-02` | Là người dùng, tôi muốn xem báo cáo kết quả gồm % AI, % nghi chỉnh sửa, tín hiệu, giải thích và hướng khắc phục. | Luôn hiển thị độ tin cậy (`confidence`), danh sách giới hạn (`limitations`) và cảnh báo ước lượng bắt buộc. |
| `FR-CHAT-02` | Là người dùng, tôi muốn hỏi chatbot ngay bên cạnh kết quả để hiểu sâu hơn vì sao tệp bị đánh giá như vậy. | Trả lời stream từng token qua SSE; chỉ bám sát ngữ cảnh phân tích của chính người dùng; có nút dừng và gợi ý câu hỏi. |
| `FR-UI-04` | Là người dùng không chuyên, tôi muốn xem trực tiếp vùng ảnh nghi chỉnh sửa (heatmap) hoặc đoạn văn nghi ngờ được tô nổi. | Ảnh có nút bật/tắt heatmap + thanh độ mờ; tài liệu tô nổi đoạn nghi ngờ kèm tooltip/panel giải thích khi bấm. |

---

## 4. Luồng sử dụng chính (End-to-End User Flow)

```text
[1. Đăng ký / Đăng nhập]
        │
        ▼
[2. Dashboard] ──► (Xem lịch sử phân tích / Xóa tệp / Xóa tài khoản)
        │
        ▼  (Nhấn "Phân tích mới")
[3. Tải tệp lên]
   Client chọn file → Kiểm tra sơ bộ (UX) → POST /files/presign-upload
   → PUT trực tiếp lên /storage/... (thanh tiến trình) → POST /files/{id}/complete
        │
        ▼
[4. Xác thực & Phân tích bất đồng bộ (Worker)]
   File: uploaded → validating → ready (hoặc rejected)
   Analysis: POST /analyses → queued → running (0..100%) → done (hoặc failed)
        │
        ▼
[5. Xem Báo cáo Kết quả]
   - Gauge % AI + Gauge % Nghi chỉnh sửa + Mức (Thấp / Trung bình / Cao) + Độ tin cậy
   - Biểu ngữ cảnh báo giới hạn bắt buộc
   - Xem trực quan: Ảnh + Heatmap overlay | Tài liệu + Đoạn văn tô nổi
   - Bảng tín hiệu (mở rộng xem bằng chứng)
   - Giải thích tổng hợp + Checklist hướng khắc phục / kiểm chứng
        │
        ▼
[6. Hỏi đáp Chatbot (SSE)]
   POST /chat/sessions → POST /chat/sessions/{id}/messages (stream token)
        │
        ▼
[7. Dọn dẹp / Quyền riêng tư]
   Xóa từng tệp/phân tích hoặc Xóa toàn bộ tài khoản (hoặc tự xóa theo TTL)
```

---

## 5. Wireframe dạng văn bản (Text Wireframes)

### 5.1 Trang Đăng nhập / Đăng ký
```text
+-------------------------------------------------------------------+
|  [Logo] AIDetector                         [Chế độ Sáng/Tối]      |
+-------------------------------------------------------------------+
|                                                                   |
|              +-------------------------------------+              |
|              |   [Đăng nhập]  |  Đăng ký           |              |
|              |-------------------------------------|              |
|              |  Email                              |              |
|              |  [ name@example.com               ] |              |
|              |                                     |              |
|              |  Mật khẩu                           |              |
|              |  [ ••••••••••••••••         (Hiện)] |              |
|              |  (Khi Đăng ký: thanh độ mạnh +      |              |
|              |   yêu cầu ≥ 12 ký tự, tránh phổ biến)|             |
|              |                                     |              |
|              |  [         Đăng nhập              ] |              |
|              |  (!) Thông báo lỗi chung, không lộ  |              |
|              |      tài khoản có tồn tại hay không |              |
|              +-------------------------------------+              |
+-------------------------------------------------------------------+
```

### 5.2 Dashboard (Danh sách phân tích)
```text
+-------------------------------------------------------------------+
| [Logo] AIDetector   [Dashboard]  [+ Phân tích mới]   [user@..] [v]|
+-------------------------------------------------------------------+
| Bộ lọc: [Loại: Tất cả v] [Trạng thái: Tất cả v] [Sắp xếp: Mới nhất]|
| Dung lượng đã dùng: 42 MB / 500 MB (12 / 100 tệp)                 |
+-------------------------------------------------------------------+
| Tệp                  | Loại | Trạng thái | % AI | % Sửa | Hành động|
|----------------------|------|------------|------|-------|----------|
| anh_su_kien.jpg      | Ảnh  | Hoàn tất   |  18% |  74%  | [Xem][Xóa]|
| bao_cao_tuan.docx    | DOCX | Hoàn tất   |  81% |  22%  | [Xem][Xóa]|
| hop_dong_scan.pdf    | PDF  | Đang xử lý | 60%..|  --   | [Xem]    |
| tep_loi.jpg          | Ảnh  | Bị từ chối |  --  |  --   | [Lý do]  |
+-------------------------------------------------------------------+
|                     < Trang 1 / 3 >                               |
| [Cài đặt tài khoản: Đăng xuất mọi thiết bị | Xóa tài khoản]       |
+-------------------------------------------------------------------+
```

### 5.3 Màn hình Tải lên (Upload)
```text
+-------------------------------------------------------------------+
|  Tải tệp lên để phân tích                                         |
|  +-------------------------------------------------------------+  |
|  |         [Icon Upload]                                       |  |
|  |   Kéo & thả tệp vào đây hoặc [Chọn tệp từ máy]              |  |
|  |   Hỗ trợ: JPEG, PNG, WebP (≤ 20 MB) | PDF, DOCX (≤ 25 MB)   |  |
|  +-------------------------------------------------------------+  |
|                                                                   |
|  Đang tải: anh_su_kien.jpg (4.2 MB)                               |
|  [==================>               ] 62%            [Hủy tải]    |
|                                                                   |
|  (i) Tệp của bạn được lưu riêng tư và tự động xóa sau 30 ngày     |
|      (hoặc bạn có thể xóa thủ công bất cứ lúc nào).               |
+-------------------------------------------------------------------+
```

### 5.4 Trang Kết quả Phân tích (Ảnh & Tài liệu)
```text
+-------------------------------------------------------------------+
| <- Quay lại Dashboard   anh_su_kien.jpg        [Tải gốc] [Xóa]    |
+-------------------------------------------------------------------+
| [!] LƯU Ý QUAN TRỌNG: Kết quả chỉ mang tính ước lượng dựa trên    |
|     tín hiệu kỹ thuật, KHÔNG phải bằng chứng pháp lý hay khẳng    |
|     định tuyệt đối. Độ tin cậy phiên phân tích: Trung bình (68%). |
+-------------------------------------------------------------------+
| +-----------------------------+ +-------------------------------+ |
| |   KHẢ NĂNG DO AI TẠO        | |   KHẢ NĂNG ĐÃ BỊ CHỈNH SỬA    | |
| |        (  24%  )            | |         (  76%  )             | |
| |   [Icon] Mức: THẤP          | |    [Icon] Mức: CAO            | |
| +-----------------------------+ +-------------------------------+ |
+-------------------------------------------------------------------+
| XEM TRỰC QUAN                                                     |
| (Nếu là ẢNH):                                                     |
| +---------------------------------------------------------------+ |
| | [Ảnh gốc + Lớp phủ Heatmap vùng nghi chỉnh sửa (ELA/Noise)]   | |
| | [x] Bật Heatmap   Độ mờ: [====|======] 55%   [Phóng to]       | |
| +---------------------------------------------------------------+ |
| (Nếu là TÀI LIỆU PDF/DOCX):                                       |
| +---------------------------------------------------------------+ |
| | "... đoạn văn bình thường ... [Đoạn văn có dấu hiệu AI hoặc   | |
| |  dán ghép được tô nổi nền vàng/đỏ — bấm để xem lý do] ..."    | |
| | Panel bên cạnh: Lý do đánh dấu đoạn #2 (lặp cấu trúc, font    | |
| | khác biệt so với phần còn lại của tài liệu).                  | |
| +---------------------------------------------------------------+ |
+-------------------------------------------------------------------+
| TÍN HIỆU CHI TIẾT (7 tín hiệu đã chạy, 1 không áp dụng)           |
| 1. Phân tích mức lỗi nén (ELA)     [=========>  ] 0.82  [Mở rộng] |
|    -> Vùng góc phải có mức nhiễu nén cao bất thường so với nền.   |
| 2. Metadata / EXIF                 [=======>    ] 0.70  [Mở rộng] |
|    -> Phát hiện dấu vết phần mềm chỉnh sửa ảnh (Adobe Photoshop). |
| 3. Content Credentials (C2PA)      [Không áp dụng]      [Mở rộng] |
+-------------------------------------------------------------------+
| GIẢI THÍCH TỔNG HỢP                                               |
| Ảnh không có nhiều dấu hiệu sinh hoàn toàn bởi AI, nhưng có dấu   |
| hiệu mạnh cho thấy một vùng đã được chỉnh sửa/ghép đè...          |
|                                                                   |
| HƯỚNG KHẮC PHỤC & KIỂM CHỨNG                                      |
| [ ] Yêu cầu tác giả cung cấp tệp ảnh gốc (RAW/HEIC/JPEG chưa sửa) |
| [ ] Kiểm tra ảnh ngược (Reverse Image Search) để tìm bản gốc      |
| [ ] Đối chiếu bối cảnh, thời gian chụp và nguồn phát hành         |
+-------------------------------------------------------------------+
| [Mở rộng khung Chatbot giải thích ->]                             |
+-------------------------------------------------------------------+
```

### 5.5 Khung Chatbot Giải thích (SSE)
```text
+--------------------------------------------+
| Trợ lý giải thích kết quả     [Thu gọn]    |
+--------------------------------------------+
| Gợi ý nhanh:                               |
| [Vì sao điểm chỉnh sửa cao?]               |
| [ELA là gì, có thể nhầm không?]            |
| [Tôi nên kiểm chứng thế nào?]              |
+--------------------------------------------+
| Bạn: Vì sao ELA lại đánh dấu góc phải?     |
|                                            |
| Trợ lý: Dựa trên tín hiệu ELA (0.82), vùng |
| góc phải có độ lệch nén khác biệt rõ so với|
| phần nền... (đang hiển thị dần từng từ ▌)  |
|                                            |
| (i) Lưu ý: Trợ lý chỉ giải thích dựa trên  |
|     kết quả phân tích này.                 |
+--------------------------------------------+
| [Nhập câu hỏi về kết quả...   ] [Dừng/Gửi] |
+--------------------------------------------+
```

---

## 6. Diễn giải phần trăm & Cảnh báo bắt buộc

### 6.1 Thang phân mức hiển thị (`verdict_level`)
Áp dụng cho cả `ai_probability` và `manipulation_probability` (hiển thị **đồng thời màu sắc + nhãn chữ + biểu tượng** để đạt chuẩn tiếp cận WCAG AA):

| Khoảng điểm (%) | Mức (`verdict_level`) | Nhãn tiếng Việt | Màu / Biểu tượng gợi ý | Cách diễn giải chuẩn cho người dùng |
|---|---|---|---|---|
| `0` – `34` | `low` | **Thấp** | Xanh lá + Icon khiên/kiểm tra | Ít ghi nhận dấu hiệu bất thường trong phạm vi các tín hiệu hiện có. Không đồng nghĩa với khẳng định chắc chắn 100% do con người tạo nguyên bản. |
| `35` – `69` | `medium` | **Trung bình / Cần kiểm chứng** | Hổ phách (vàng cam) + Icon cảnh báo | Có một số tín hiệu nghi ngờ hoặc tín hiệu chưa đủ nhất quán (ví dụ ảnh bị nén lại qua mạng xã hội, văn bản ngắn). Nên kiểm chứng thêm từ nguồn gốc. |
| `70` – `100` | `high` | **Cao** | Đỏ đậm + Icon chú ý | Nhiều tín hiệu độc lập đồng thuận cho thấy khả năng cao nội dung có yếu tố AI tạo sinh hoặc đã bị chỉnh sửa. Cần đối chiếu bản gốc và quy trình xác minh trước khi đưa ra quyết định. |

### 6.2 Nội dung cảnh báo giới hạn bắt buộc
Mọi phản hồi API (`AnalysisResult.disclaimer`) và mọi màn hình xem kết quả bắt buộc hiển thị rõ ràng thông điệp sau (không ẩn trong tooltip):

> **"Kết quả trên chỉ là ước lượng xác suất dựa trên các tín hiệu kỹ thuật tự động, KHÔNG phải bằng chứng pháp lý hay khẳng định chắc chắn. Mọi công cụ phát hiện AI và pháp y số đều có tỉ lệ dương tính giả và âm tính giả; vui lòng kết hợp kiểm chứng nguồn gốc và bản gốc trước khi ra quyết định."**

---

## 7. Định dạng hỗ trợ & Giới hạn đầu vào

| Hạng mục | Ảnh (`image`) | Tài liệu PDF (`pdf`) | Tài liệu Word (`docx`) |
|---|---|---|---|
| Định dạng MIME cho phép (xác nhận bằng magic bytes) | `image/jpeg`, `image/png`, `image/webp` | `application/pdf` | `application/vnd.openxmlformats-officedocument.wordprocessingml.document` |
| Đuôi tệp tham khảo (chỉ kiểm tra sơ bộ UX) | `.jpg`, `.jpeg`, `.png`, `.webp` | `.pdf` | `.docx` |
| Kích thước tệp tối đa | **20 MB** | **25 MB** | **25 MB** |
| Kích thước tối thiểu | 100 byte (chặn tệp rỗng / 0 byte) | 100 byte | 100 byte |
| Giới hạn nội dung | Kích thước ảnh từ `32 × 32` px đến tối đa **25.000.000 pixel** (~5000 × 5000 px); tối đa 1 frame chính nếu WebP động | Tối đa **100 trang**; tổng văn bản trích xuất ≤ **500.000 ký tự**; tối đa **20 ảnh nhúng** được trích để quét; không mã hóa mật khẩu | Tối đa **500 entry ZIP**; tổng kích thước giải nén ≤ **50 MB**; tỉ lệ nén ≤ **100:1**; tổng văn bản ≤ **500.000 ký tự**; tối đa **20 ảnh nhúng**; cấm macro (`vbaProject.bin`) & OLE |
| Hạn mức mặc định mỗi tài khoản | Tổng số tệp lưu trữ đang hoạt động ≤ **100 tệp**; tổng dung lượng ≤ **500 MB**; TTL tự động xóa sau **30 ngày** (cấu hình được) | (Tính chung hạn mức user) | (Tính chung hạn mức user) |
