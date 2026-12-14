# Đặc tả Hệ thống Kiểm tra Tương đồng / Đạo văn — AIDetector v2 (`docs/specs/13-similarity-spec.md`)

## 1. Nguyên tắc tách biệt trục đánh giá

- Module **`backend/app/similarity/`** vận hành độc lập trong **`worker-analysis`** song song với pipeline phát hiện AI.
- **`similarity_score` (`0..100%`) TUYỆT ĐỐI KHÔNG được gộp, cộng trọng số hay làm sai lệch `ai_probability`**. Hai chỉ số được lưu ở 2 bảng riêng (`analyses` vs `similarity_results`) và hiển thị ở 2 thẻ/tab tách biệt trên giao diện.
- Kết quả tương đồng chỉ ra **mức độ trùng khớp văn bản/hình ảnh với các nguồn trong kho đối chiếu**, kèm cảnh báo *"Bằng chứng đối chiếu kỹ thuật, cần người kiểm duyệt xác minh trích dẫn hợp lệ"*.

---

## 2. Pipeline Tương đồng Văn bản (PDF / DOCX)

### 2.1 Chuẩn hóa tiếng Việt & Token hóa
1. Chuẩn hóa Unicode sang dạng **`NFC`** (`unicodedata.normalize("NFC", text)`) để thống nhất hoàn toàn dấu tiếng Việt tổ hợp và dựng sẵn.
2. Chuyển chữ thường (lowercase), chuẩn hóa khoảng trắng liên tiếp, loại bỏ ký tự điều khiển vô hình (zero-width space, RTLO) nhưng **giữ nguyên dấu tiếng Việt** để tránh trùng sai nghĩa (vd *"ma"* ≠ *"má"* ≠ *"mà"*).
3. Lưu bảng ánh xạ `token_index → (char_start, char_end)` trên văn bản gốc nhằm tái tạo chính xác vị trí highlight (`exact span alignment`).

### 2.2 Tạo dấu vân tay: 5-word k-shingle + Winnowing
- **k-shingle (`k = 5` từ)**: trượt cửa sổ 5 từ liên tiếp trên chuỗi token; tính hash 64-bit tất định (`blake2b(digest_size=8)`).
- **Winnowing (cửa sổ `w = 4`)**: trong mỗi cửa sổ gồm `w` shingle liên tiếp, chọn giá trị hash nhỏ nhất (nếu bằng nhau chọn vị trí phải nhất). Tính chất bảo chứng: mọi đoạn trùng khớp liên tiếp dài `≥ k + w - 1 = 8` từ chắc chắn tạo ra ít nhất 1 fingerprint trùng nhau.
- Giới hạn an toàn: văn bản tối đa `500.000` ký tự, lưu tối đa `50.000` fingerprint/phiên bản vào bảng chỉ mục đảo **`document_fingerprints`**.

### 2.3 Truy xuất ứng viên & Đối chiếu chính xác đoạn trùng (Exact Span Alignment)
1. **Lọc ứng viên (Candidate Retrieval)** trong PostgreSQL:
   - Truy vấn giao `hash_value` trên `document_fingerprints` (ưu tiên index `(workspace_id, hash_value)`).
   - Bổ sung lọc ứng viên tiêu đề/metadata/tag bằng `pg_trgm` khi cần ưu tiên ngữ cảnh cùng campaign.
   - **Loại trừ self-version bắt buộc**: luôn bỏ qua mọi `document_fingerprints` có cùng `document_id` (để phiên bản `v2` của cùng bài nộp không bao giờ bị báo trùng với `v1` của chính nó) và bỏ qua tài liệu đã đưa vào Trash (`deleted_at IS NOT NULL`).
   - Giữ lại top `N = 20` nguồn ứng viên có số fingerprint trùng cao nhất.
2. **Exact Span Alignment**:
   - Với từng nguồn ứng viên, tải chuỗi token đã chuẩn hóa, mở rộng các điểm khớp fingerprint (seed-and-extend) sang hai phía để gom thành các đoạn trùng liên tục (`matched_spans`: `source_start`, `source_end`, `target_start`, `target_end`, `snippet`), gộp các đoạn cách nhau `≤ 3` từ (gap tolerance) và lọc bỏ đoạn quá ngắn (`< 8` từ).
3. **Tính `similarity_score`**:
   - Hợp nhất (union) mọi khoảng ký tự/từ bị trùng trên tài liệu nguồn (không đếm lặp một câu trùng với nhiều nguồn khác nhau):
     $$ \text{similarity\_score} = \frac{|\bigcup \text{matched\_tokens}|}{\text{total\_tokens}} \times 100\% $$
   - Lưu chi tiết từng nguồn trùng vào `similarity_matches` (`similarity_percent`, `matched_spans_json`).

---

## 3. Pipeline Tương đồng Ảnh (JPEG / PNG / WebP & Ảnh nhúng)

Áp dụng cho bài nộp dạng ảnh và các ảnh nhúng (≤ 20 ảnh/tài liệu):
1. **Trùng khớp chính xác (`image_sha256`)**: so sánh `sha256` với các bài nộp khác trong workspace và Reference Library → `similarity_percent = 100%`.
2. **Tương đồng thị giác gần (`image_perceptual`)**:
   - Tính `pHash` (64-bit, DCT 2D `scipy.fft.dctn`) và `dHash` (64-bit) bằng **`Pillow + NumPy + SciPy`** trên ảnh đã qua Pillow validator (tái sử dụng `document_versions.phash/dhash` và `embedded_image_hashes_json` cho tối đa 20 ảnh nhúng PDF/DOCX).
   - So sánh khoảng cách Hamming (`hamming_distance`) với kho ảnh trong phạm vi cho phép:
     - `min(d_phash, d_dhash) ≤ 5`: trùng gần rất cao (ví dụ nén lại, đổi kích thước, đổi định dạng JPEG↔PNG) → `similarity_percent = 90–99%`.
     - `6 ≤ min(d_phash, d_dhash) ≤ 10`: tương đồng đáng chú ý (cắt viền nhẹ, đổi độ sáng) → `similarity_percent = 70–89%`.
     - `> 10`: không tính là khớp.

---

## 4. Phạm vi Đối chiếu, Thư viện tham chiếu & Quyền riêng tư liên Workspace

| Nguồn đối chiếu | Điều kiện kích hoạt | Thông tin được trả về trong `similarity_matches` |
|---|---|---|
| **Bài nộp cùng Workspace** (`source_type='submission'`) | Mặc định bật | Với `reviewer`: tiêu đề bài, campaign, tác giả, đoạn trùng khớp. Với `author`: phần trăm trùng và nhãn ẩn danh (*"Một bài nộp khác trong workspace"*) — **không lộ tên hay nội dung đầy đủ bài của tác giả khác**. |
| **Reference Library của Workspace** (`source_type='reference'`) | Mặc định bật | Tên tài liệu mẫu (`title`, `source_label`), phần trăm trùng, đoạn trùng khớp. Chỉ `reviewer` được thêm/xóa tài liệu mẫu vào kho tham chiếu. |
| **Liên Workspace** (`source_type='cross_workspace'`) | **Chỉ bật khi CẢ 2 workspace** (workspace đang kiểm tra VÀ workspace chứa nguồn) đều bật `allow_cross_workspace_matching = true` | **`is_masked = true`**: CHỈ trả về `similarity_percent`, `match_type`, nhãn ẩn danh (*"Nguồn nội bộ từ một workspace đối tác"*), vị trí đoạn bị trùng trên chính bài nộp hiện tại (`source_start..source_end`). **TUYỆT ĐỐI KHÔNG** trả về `matched_source_id`, tên workspace nguồn, tên tác giả nguồn hay văn bản trích từ nguồn bên kia. |

### 2.4 Loại trừ theo chính sách Đợt thu nhận & Trích dẫn hợp lệ
- Trước khi winnowing/alignment, `Campaign` cho phép cấu hình `similarity_exclude_quotes` (loại trừ vùng ngoặc kép `"..."` / `“...”`) và `similarity_exclude_references` (loại trừ phần *Tài liệu tham khảo / References* ở cuối bài) với parser tuyến tính chống ReDoS, và `similarity_author_visible` (ẩn toàn bộ chi tiết tương đồng với Author khi tắt).
- Trong báo cáo `similarity_results`, hệ thống giữ song song **`similarity_score`** (union toàn phần) và **`effective_similarity_score`** (loại bỏ các `similarity_matches` đã được Reviewer xác nhận `accepted_citation = true` qua `PATCH .../similarity/matches/{match_id}`).

---

## 5. Hiệu năng mục tiêu & Giới hạn đã biết

- **Mục tiêu hiệu năng**: kiểm tra 1 tài liệu (~3.000 từ) trên kho 1.000 tài liệu trong workspace hoàn tất trong **< 3 giây** (đo bằng benchmark test `test_phase10_similarity_v2.py` ở Phase 10, tận dụng chỉ mục đảo PostgreSQL `document_fingerprints` + Redis corpus version cache).
- **Dương tính giả đã biết** (ghi rõ trong `limitations` của báo cáo):
  - Tài liệu chứa trích dẫn hợp lệ (có ngoặc kép/tài liệu tham khảo), mẫu biểu hành chính, văn bản quy phạm pháp luật, đề bài chung của giảng viên.
  - Khuyến nghị Reviewer đưa đề bài mẫu/bìa mẫu vào danh sách ngữ cảnh đánh giá và luôn đọc kỹ các đoạn highlight trước khi kết luận.
