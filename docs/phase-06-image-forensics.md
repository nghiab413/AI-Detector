# PHASE 6 — Pháp y ảnh: phát hiện chỉnh sửa & dấu hiệu AI

Đọc `docs/prompts/_context.md`, `AGENTS.md`, `docs/tech-stack.md` và các file liên quan trong `docs/specs/`. Chỉ làm **đúng phase này**.

## Mục tiêu
Module `forensics/` thuần cục bộ (không gọi DeepSeek) cho ra các **tín hiệu có cấu trúc** từ ảnh theo `05-detection-spec.md`.

## Nhiệm vụ
1. Interface chung `Signal`: `name, value(0–1), weight, status(ok|n/a|error), evidence(text), details(dict an toàn)`.
2. Triển khai các tín hiệu (mỗi tín hiệu một module, độc lập, có timeout):
   - **Metadata/EXIF**: thiếu EXIF, phần mềm chỉnh sửa (Photoshop, GIMP…), chữ ký công cụ AI (Stable Diffusion/Midjourney/DALL·E/… trong EXIF, PNG text chunks, XMP), mâu thuẫn thời gian/thiết bị. **C2PA/Content Credentials** nếu đọc được.
   - **ELA** (Error Level Analysis) + bản đồ nhiệt vùng nghi sửa.
   - **Nhất quán nhiễu** theo khối; **copy-move** (đặc trưng điểm + khớp); **phổ tần số** (dấu hiệu upsampling/GAN) ; **double JPEG quantization**.
   - Tuỳ chọn: bộ phân loại AI-image cục bộ nếu có model hợp pháp, nhẹ (ghi vào tech-stack; không bắt buộc).
3. Sinh **heatmap/overlay** lưu vào RustFS (`users/{id}/derived/...`), trả qua presigned GET.
4. Hiệu chỉnh: mỗi tín hiệu có ngưỡng cấu hình; ghi rõ false-positive đã biết (ảnh nén lại, ảnh chụp màn hình, ảnh qua mạng xã hội làm yếu ELA) và hạ `confidence` tương ứng.
5. Ghi rõ trong `evidence` bằng ngôn ngữ dễ hiểu, không thuật ngữ trần.

## Test bắt buộc
- Bộ ảnh mẫu tự tạo bằng code: ảnh gốc; ảnh bị vá vùng (paste); ảnh copy-move; ảnh nén lại nhiều lần; ảnh có EXIF Photoshop; PNG có chunk "parameters" kiểu Stable Diffusion; ảnh không EXIF.
- Mỗi tín hiệu: trường hợp dương/âm, ảnh nhỏ nhất/lớn nhất cho phép, ảnh xám/RGBA/palette/CMYK/animated, EXIF hỏng, ảnh 1×1.
- Tín hiệu lỗi không làm sập cả phân tích (`status=error`, trọng số được chuẩn hoá lại).
- Tính tất định (cùng ảnh → cùng kết quả); thời gian tối đa mỗi ảnh.
- Metadata độc hại (chuỗi rất dài, ký tự điều khiển) được làm sạch trước khi lưu/hiển thị.

## Definition of Done
Test xanh; báo cáo bảng độ nhạy/độ đặc hiệu sơ bộ trên bộ mẫu và các giới hạn đã biết.
