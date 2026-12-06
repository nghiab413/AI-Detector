# PHASE 10 — Đối chiếu tài liệu tương tự / đạo văn học thuật

Đọc `docs/v2/_context-v2.md`, `AGENTS.md`, `docs/specs/13-similarity-spec.md`. Lập kế hoạch và chờ duyệt. Module mới `backend/app/similarity/` chạy **trong worker**.

## Mục tiêu
Tìm các tài liệu có **tag/metadata giống** và **nội dung tương tự**, so sánh để hỗ trợ reviewer đánh giá sao chép/đạo văn.

## Việc phải làm
1. **Chuẩn hoá & vân tay văn bản**: Unicode NFC, lowercase, bỏ dấu câu (giữ bản có dấu tiếng Việt), tách từ; **k-shingle (k=5 từ) + winnowing** → bảng `document_fingerprints(version_id, hash BIGINT, position)` có index theo `hash`; tuỳ chọn loại trừ **trích dẫn trong ngoặc kép** và mục **Tài liệu tham khảo** (cấu hình theo campaign); lưu offset để dựng đoạn trùng.
2. **Truy hồi ứng viên theo metadata/tag**: tài liệu cùng `author/title/keywords/subject` trong metadata, cùng tag/folder/campaign, `pg_trgm` trên tiêu đề, phần mềm tạo file, ngày tạo gần nhau; xếp hạng ứng viên rồi mới so nội dung (giới hạn N ứng viên).
3. **So khớp nội dung**: đếm hash chung (inverted index) → ứng viên → căn chỉnh chính xác (mở rộng đoạn trùng liên tục, hợp nhất đoạn gần nhau) → `similarity_score` tổng, danh sách `matches[{source_version, percent, spans[{src_start,src_end,dst_start,dst_end}]}]`. Loại trừ **các phiên bản cùng bài của chính tác giả** (hiển thị riêng "tự đối chiếu").
4. **Ảnh**: `imagehash` (pHash/dHash) + khoảng cách Hamming; SHA-256 trùng khớp; không so nội dung OCR trừ khi bật.
5. **Phạm vi & quyền riêng tư**: mặc định chỉ trong workspace; liên workspace chỉ khi cả hai workspace bật `allow_cross_workspace_matching` và **chỉ trả %/metadata che** (không văn bản, không tên). Author chỉ thấy tóm tắt chung của bài mình (tuỳ cấu hình campaign), **không** thấy danh tính/nội dung bài của người khác; reviewer thấy đầy đủ trong phạm vi workspace.
6. **Thư viện tham chiếu**: reviewer tải tài liệu mẫu/nguồn vào "Reference Library" của workspace để đối chiếu.
7. **Kết hợp vào quy trình**: job `similarity` sau scan; vượt `similarity_flag_threshold` → `flagged`; cache theo `(version_hash, corpus_version)`; chỉ mục tăng dần khi có bài mới; khi tài liệu bị xoá vĩnh viễn → xoá vân tay.
8. **Frontend slice (Stitch S10)**: tab "Đối chiếu" trong trang kết quả: điểm tương đồng + bảng nguồn tương tự (tag/metadata trùng, % nội dung), **xem song song** bài hiện tại ↔ nguồn với đoạn trùng tô màu, đồng bộ cuộn, lọc theo ngưỡng, nút đánh dấu "chấp nhận trích dẫn hợp lệ" (reviewer), nhãn cảnh báo "trùng khớp ≠ đạo văn".

## Test bắt buộc
- Tập dữ liệu tự tạo: trùng nguyên văn, trùng một phần, diễn đạt lại nhẹ, đảo thứ tự đoạn, khác hoàn toàn, trích dẫn đúng nguồn, văn bản ngắn (< 50 từ), toàn tiếng Việt có dấu/không dấu, lẫn Anh–Việt, bảng/công thức.
- Độ chính xác: bảng precision/recall trên tập mẫu; tính tất định.
- Metadata: tag trùng nhưng nội dung khác → điểm thấp; nội dung trùng nhưng metadata khác → vẫn phát hiện (không phụ thuộc hoàn toàn vào metadata).
- **Quyền riêng tư/IDOR**: author không đọc được nội dung/danh tính nguồn; liên workspace khi chưa bật → không xuất hiện; khi bật chỉ có % che; reviewer workspace A không thấy văn bản của B.
- Hiệu năng: 1.000 tài liệu giả lập, thời gian đối chiếu trong ngưỡng; giới hạn N ứng viên; tài liệu rất dài không làm tràn RAM (timeout/giới hạn).
- Xoá vĩnh viễn → fingerprints biến mất; rerun idempotent; ngưỡng cờ đúng biên.
- Injection: nội dung chứa ký tự điều khiển/chuỗi rất dài không phá vỡ bộ đối chiếu hay giao diện (escape).

## DoD
Test xanh; tài liệu `13-similarity-spec.md` ghi rõ thuật toán, tham số, giới hạn và false-positive đã biết.
