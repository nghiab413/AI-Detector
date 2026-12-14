# Đặc tả Phát hiện Nội dung — AIDetector v2 (`docs/specs/05-detection-spec.md`)

## 1. Nguyên tắc cốt lõi & Phạm vi v2 (AI-only + Tương đồng tách biệt)

1. **GỠ BỎ HOÀN TOÀN trục phát hiện chỉnh sửa (`manipulation`)**:
   - Xóa bỏ hoàn toàn trường `manipulation_probability`, `manipulation_verdict`, gauge *"% chỉnh sửa"* khỏi DB, API, Worker và UI.
   - Xóa bỏ hoàn toàn các tín hiệu chỉ phục vụ phát hiện chỉnh sửa:
     - `img_copy_move` (khớp ORB/SIFT phát hiện nhân bản vùng ảnh)
     - `img_double_jpeg` (nén JPEG kép để kết luận chỉnh sửa)
     - `img_metadata_edit` (chấm điểm phần mềm Photoshop/GIMP là "chỉnh sửa giả mạo")
     - `img_noise_inconsistency` (phương sai nhiễu theo khối phát hiện ghép ảnh)
     - `doc_tracked_changes` (dùng `w:ins`/`w:del` làm điểm chỉnh sửa)
   - Mọi bản ghi `analysis_signals` trong v2 chỉ chấp nhận **`target_axis = "ai"`**.
2. **Hai trục đánh giá ĐỘC LẬP, TUYỆT ĐỐI KHÔNG trộn điểm**:
   - **Trục 1 — Phát hiện khả năng tạo sinh bởi AI (`ai_probability`, `0..100%`)**: mô tả chi tiết trong tài liệu này (`algorithm_version = "2.0"`).
   - **Trục 2 — Kiểm tra Tương đồng / Đạo văn (`similarity_score`, `0..100%`)**: chạy độc lập trong `backend/app/similarity/`, đặc tả đầy đủ tại `docs/specs/13-similarity-spec.md`.
3. **Minh bạch xác suất**: Mọi báo cáo luôn kèm `confidence` (`low` | `medium` | `high`), `limitations` và nhãn cố định *"Ước lượng xác suất hỗ trợ kiểm duyệt, không phải bằng chứng pháp lý"*.

---

## 2. Trục 1 — Pipeline Phát hiện AI cho Ảnh (`JPEG`, `PNG`, `WebP`)

Chạy hoàn toàn trong `worker-analysis` trên ảnh đã qua validator (magic bytes, `MAX_IMAGE_PIXELS = 25_000_000`, Pillow decode an toàn).

### 2.1 Các tín hiệu AI cho ảnh (`target_axis = "ai"`)

| Tín hiệu (`signal_name`) | Trọng số mặc định | Cơ chế đo đạc | Ghi chú vai trò v2 |
|---|---|---|---|
| `img_ai_metadata_sig` | `0.35` | Quét trường EXIF, XMP, IPTC và PNG `tEXt`/`iTXt` tìm chuỗi định danh trình tạo ảnh AI (`Midjourney`, `DALL-E`, `Stable Diffusion`, `ComfyUI`, `AUTOMATIC1111`, `Adobe Firefly`, `Imagen`, `Flux`, `sd-metadata`, prompt/seed/steps). | Đồng thời trích xuất **cây EXIF/XMP có cấu trúc đầy đủ** (`exif_tree_json`). Không kết luận "chỉnh sửa" chỉ vì thấy tên phần mềm xuất ảnh. |
| `img_c2pa` | `0.25` | Đọc Content Credentials (C2PA JUMBF manifest). Kiểm tra assertion `c2pa.actions` / `trainedAlgorithmicMedia` và trạng thái chuỗi chữ ký (`verified` vs `unverified`). | Nếu manifest xác thực từ máy ảnh thật → kéo giảm `ai_probability` và tăng `confidence`; nếu ghi nhận tạo sinh AI → tăng mạnh `ai_probability`. Fallback `n/a` nếu không có manifest. |
| `img_frequency_spectrum` | `0.20` | Biến đổi 2D FFT / DCT trên ảnh đã chuẩn hóa (`≤ 2048px`, `float32`), đo phân bố năng lượng theo bán kính tần số cao và bất thường đỉnh tuần hoàn đặc trưng của bước upsampling ở mô hình khuếch tán (diffusion/GAN). | Tự hạ trọng số khi ảnh bị nén JPEG quá mạnh (quality thấp) hoặc độ phân giải < 256px. |
| `img_ela` | `0.20` | Nén lại ảnh ở mức chuẩn (JPEG quality 90–95), tính bản đồ sai số mức nén (Error Level Analysis) để **hỗ trợ ước lượng tính đồng nhất nhân tạo của bề mặt ảnh AI** so với nhiễu cảm biến máy ảnh tự nhiên; đồng thời lưu ảnh ELA trực quan vào RustFS (`ela_artifact_key`). | **Chỉ dùng làm bằng chứng hỗ trợ trục AI + bản đồ ELA chuyên dụng**; TUYỆT ĐỐI không gắn nhãn *"vùng bị cắt ghép/chỉnh sửa"*. |

### 2.2 Cây EXIF/XMP có cấu trúc & Phân quyền hiển thị
- `exif_tree_json` nhóm chuẩn thành 6 nhánh: `camera` (Make, Model), `lens` (LensModel, FocalLength, Aperture, ISO, Exposure), `timestamps` (DateTimeOriginal, CreateDate, ModifyDate), `software_and_ai` (Software, CreatorTool, AI parameters/prompts nếu có), `color_and_image` (ColorSpace, Dimensions, Orientation), `sensitive` (GPSLatitude/Longitude, BodySerialNumber, LensSerialNumber).
- **Quy tắc ẩn dữ liệu nhạy cảm theo vai trò**:
  - `author`, `member`, `guest` và **Public Share Link**: nhánh `sensitive` (tọa độ GPS, số serial thiết bị) **bắt buộc bị che/loại bỏ** ở tầng service trước khi trả response.
  - `reviewer` (trong workspace) và `admin` (có ghi audit log): được xem nhánh `sensitive` để đối chiếu nguồn gốc bài nộp.

---

## 3. Trục 1 — Pipeline Phát hiện AI cho Tài liệu (`PDF`, `DOCX`)

### 3.1 Trích xuất & An toàn
- PDF (`PyMuPDF` + `pypdf`): chặn `/JavaScript`, `/JS`, `/Launch`, `/EmbeddedFile`; giới hạn ≤ 100 trang, ≤ 500.000 ký tự, ≤ 20 ảnh nhúng.
- DOCX (`zipfile` validator + `python-docx` + `defusedxml`): chặn Zip bomb, `../`, macro `vbaProject.bin`, OLE, external relationships.
- Ảnh nhúng (tối đa 20 ảnh) được chạy qua đúng pipeline **AI-only ảnh** ở Mục 2 và tổng hợp như bằng chứng phụ (không chấm điểm chỉnh sửa).

### 3.2 Các tín hiệu AI cho tài liệu (`target_axis = "ai"`)

| Tín hiệu (`signal_name`) | Trọng số mặc định | Mô tả |
|---|---|---|
| `doc_metadata_ai` | `0.05` | Metadata tác giả, phần mềm sinh tài liệu (`Producer`/`Creator`), dấu vết xuất thẳng từ công cụ sinh văn bản; chỉ mang tính hỗ trợ nhẹ. |
| `doc_structure_ai` | `0.05` | Tính đồng đều bất thường về độ dài đoạn, cấu trúc liệt kê máy móc, mật độ tiêu đề/bullet rập khuôn. |
| `txt_burstiness` | `0.15` | Phương sai độ dài câu & cấu trúc nhịp điệu câu (văn bản AI thường có độ biến thiên đều hơn văn bản tự nhiên). |
| `txt_lexical_diversity` | `0.10` | Đa dạng từ vựng chuẩn hóa theo độ dài cửa sổ (MTLD / windowed TTR) cho tiếng Việt & tiếng Anh (`langdetect` cố định `seed=0`). |
| `txt_structural_repetition` | `0.10` | Lặp mẫu mở đoạn, cấu trúc chuyển ý và khuôn hình câu giữa các đoạn liên tiếp. |
| `txt_template_markers` | `0.10` | Mật độ cụm từ nối/kết luận khuôn mẫu phổ biến của LLM tiếng Việt & tiếng Anh (*"Tóm lại, có thể thấy rằng..."*, *"Trong bối cảnh hiện nay..."*, *"Delve into..."*). |
| `txt_deepseek_judge` | `0.45` | Đánh giá ngữ nghĩa sâu bằng DeepSeek API theo đoạn (chunking có chồng lấp). Văn bản người dùng **bắt buộc bọc trong thẻ phân tách ngẫu nhiên mỗi request** kèm chỉ dẫn chống prompt injection. Trả về điểm AI, giải thích và mảng **`suspicious_spans`** (`{start, end, quote, score, reason}`). |

### 3.3 Hiệu chuẩn điểm, Độ tin cậy & Quy tắc gắn cờ
- Các tín hiệu có `status != "ok"` được loại khỏi mẫu số và chuẩn hóa lại trọng số các tín hiệu hợp lệ.
- **Giảm `confidence`** xuống `low` khi:
  - Văn bản < 150 từ (chưa đủ thống kê).
  - Ảnh đã mất toàn bộ EXIF + kích thước nhỏ (< 512px) hoặc độ nén cao (điển hình ảnh qua mạng xã hội).
  - DeepSeek API không khả dụng (dùng điểm thống kê thuần + giải thích mẫu dự phòng).
  - Các tín hiệu mâu thuẫn mạnh (độ lệch chuẩn giữa tín hiệu > 0.35).
- **Phân mức `verdict`**:
  - `< 35%`: `low_ai_likelihood` (*Khả năng AI thấp*)
  - `35% – 69.99%`: `uncertain` (*Cần xem xét thêm*)
  - `≥ 70%`: `high_ai_likelihood` (*Khả năng AI cao — tự động gắn cờ nếu ≥ `campaign.ai_flag_threshold`*)

---

## 4. Revision Advisor (`services/revision_advisor.py`)

Khi một tài liệu có `suspicious_spans` hoặc `ai_probability ≥ 35%`, worker tạo gợi ý trong bảng `revision_suggestions` nhằm giúp **Author nâng cao tính nguyên bản và minh bạch**:

- **Đầu ra bắt buộc cho mỗi đoạn nghi vấn (tối đa 5 đoạn nổi bật nhất)**:
  1. `explanation`: giải thích bằng tiếng Việt vì sao đoạn văn có dấu hiệu giống văn bản sinh tự động (vd: giọng điệu chung chung, cấu trúc liệt kê lặp khuôn mẫu, thiếu dẫn chứng cụ thể).
  2. `suggestions` (3–5 mục): gợi ý cải thiện theo hướng **học thuật & minh bạch** (bổ sung ví dụ thực nghiệm/số liệu tự thu thập, trích dẫn rõ nguồn tham khảo, trình bày lập luận cá nhân/phản biện, khai báo rõ công cụ hỗ trợ nếu quy chế đợt nộp cho phép).
  3. `self_check_questions` (2–3 câu hỏi): câu hỏi tự kiểm chứng để tác giả rà lại hiểu biết thực tế của mình.
- **Rào chắn đạo đức & an toàn (BẮT BUỘC — có unit test kiểm chứng)**:
  - System prompt + bộ lọc hậu kiểm (`output_guard`) **cấm tuyệt đối** trả về các từ khóa/hướng dẫn kiểu *"paraphrase để né detector"*, *"thêm lỗi chính tả để lách AI"*, *"dùng công cụ humanizer"*, hoặc **viết lại nguyên đoạn/nguyên bài** thay cho tác giả.
  - Nếu đầu ra LLM vi phạm rào chắn hoặc DeepSeek lỗi/timeout → tự động dùng **mẫu dự phòng tất định (`is_fallback=true`)** theo nhóm tín hiệu đã kích hoạt.

---

## 5. Re-run & So sánh phiên bản (Version Compare)

- **Re-run (`POST .../analyses/rerun`)**: giữ nguyên lịch sử các lần chạy trước (`run_no = 1, 2, ...`), tạo bản ghi `analyses` mới chạy qua hàng đợi `analysis`, có rate limit chống lạm dụng quota DeepSeek.
- **Compare (`GET /documents/{doc_id}/compare?v1=...&v2=...`)**: trả về diff văn bản giữa 2 phiên bản (thêm/xóa/giữ nguyên), biến động `ai_probability` (`delta_ai`), biến động `similarity_score` (`delta_similarity`) và bảng đối chiếu từng tín hiệu.

---

## 6. Trục 2 — Tương đồng / Đạo văn (`similarity`) — Liên kết đặc tả

Trục tương đồng chạy độc lập song song trong `worker-analysis` bằng module `backend/app/similarity/`:
- **Văn bản**: Chuẩn hóa Unicode NFC (giữ dấu tiếng Việt), tách 5-word k-shingle, chọn dấu vân tay bằng thuật toán **winnowing**, lưu chỉ mục đảo `document_fingerprints`, lọc ứng viên kết hợp `pg_trgm` và đối chiếu chính xác đoạn trùng (`exact span alignment`). Loại trừ chính các phiên bản trước của cùng `document_id`.
- **Ảnh**: So khớp chính xác `SHA-256` và tương đồng thị giác bằng **pHash/dHash** (`imagehash`, ngưỡng khoảng cách Hamming cấu hình được).
- **Phạm vi**: Trong workspace + **Reference Library** của workspace; liên workspace chỉ kích hoạt khi **cả hai workspace bật `allow_cross_workspace_matching = true`** và chỉ trả phần trăm + metadata ẩn danh.
- **Chi tiết thuật toán, ngưỡng, và bảo mật dữ liệu**: xem **`docs/specs/13-similarity-spec.md`**.
