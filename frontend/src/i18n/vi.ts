/** Centralized Vietnamese UI copy & error messages (i18n-ready). */

export const DISCLAIMER_FALLBACK =
  "Kết quả chỉ mang tính ước lượng xác suất dựa trên các tín hiệu kỹ thuật tự động, KHÔNG phải bằng chứng pháp lý hay khẳng định tuyệt đối.";

export const SUGGESTED_CHAT_QUESTIONS: readonly string[] = [
  "Vì sao hệ thống ước lượng tỷ lệ AI và chỉnh sửa ở mức này?",
  "Tín hiệu kỹ thuật nào ảnh hưởng mạnh nhất đến kết quả?",
  "Tôi cần làm gì tiếp theo để kiểm chứng lại tệp này?",
  "Những giới hạn nào có thể làm kết quả bị sai lệch?",
];

const ERROR_MESSAGES: Record<string, string> = {
  AUTH_INVALID_CREDENTIALS: "Email hoặc mật khẩu không đúng.",
  AUTH_TOKEN_INVALID: "Phiên đăng nhập không hợp lệ, vui lòng đăng nhập lại.",
  AUTH_TOKEN_EXPIRED: "Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.",
  AUTH_REFRESH_REUSED: "Phát hiện truy cập bất thường, phiên đã được thu hồi để bảo vệ tài khoản.",
  CSRF_FAILED: "Xác thực bảo mật phiên thất bại, vui lòng tải lại trang.",
  ACCOUNT_DISABLED: "Tài khoản đang bị tạm khóa.",
  QUOTA_EXCEEDED: "Bạn đã đạt giới hạn lượt sử dụng trong ngày.",
  TOKEN_BUDGET_EXCEEDED: "Bạn đã dùng hết ngân sách hỏi đáp AI trong ngày hôm nay.",
  RESOURCE_NOT_FOUND: "Không tìm thấy tài nguyên hoặc bạn không có quyền truy cập.",
  FILE_NOT_READY: "Tệp đang được xác thực hoặc không hợp lệ để phân tích.",
  UPLOAD_INCOMPLETE: "Tệp chưa tải lên hoàn tất, vui lòng thử lại.",
  PAYLOAD_TOO_LARGE: "Dữ liệu gửi lên vượt quá giới hạn cho phép.",
  VALIDATION_ERROR: "Dữ liệu nhập chưa hợp lệ, vui lòng kiểm tra lại.",
  RATE_LIMITED: "Bạn thao tác quá nhanh, vui lòng chờ một lát rồi thử lại.",
  UPSTREAM_UNAVAILABLE: "Trợ lý AI tạm thời bận hoặc gián đoạn, vui lòng thử lại sau ít phút.",
  STREAM_INTERRUPTED: "Kết nối phản hồi bị ngắt giữa chừng. Bạn có thể bấm Thử lại.",
  INTERNAL_ERROR: "Hệ thống gặp sự cố tạm thời, vui lòng thử lại sau.",
};

export function translateErrorCode(code: string | undefined, fallback?: string): string {
  if (code && ERROR_MESSAGES[code]) {
    return ERROR_MESSAGES[code];
  }
  return fallback || "Đã xảy ra lỗi không xác định, vui lòng thử lại.";
}

export function formatCategory(category: "image" | "pdf" | "docx"): string {
  switch (category) {
    case "image":
      return "Hình ảnh";
    case "pdf":
      return "Tài liệu PDF";
    case "docx":
      return "Tài liệu Word";
  }
}

export function formatAnalysisStatus(status: "queued" | "running" | "done" | "failed"): string {
  switch (status) {
    case "queued":
      return "Đang chờ xử lý";
    case "running":
      return "Đang phân tích";
    case "done":
      return "Hoàn tất";
    case "failed":
      return "Thất bại";
  }
}

export function formatVerdictLevel(level: "low" | "medium" | "high"): string {
  switch (level) {
    case "low":
      return "Mức thấp";
    case "medium":
      return "Mức trung bình";
    case "high":
      return "Mức cao";
  }
}

export function formatAxis(axis: "ai" | "manipulation" | "both"): string {
  switch (axis) {
    case "ai":
      return "Khả năng do AI";
    case "manipulation":
      return "Dấu hiệu chỉnh sửa";
    case "both":
      return "Tổng hợp";
  }
}

export function formatPriority(priority: "low" | "medium" | "high"): string {
  switch (priority) {
    case "high":
      return "Ưu tiên cao";
    case "medium":
      return "Ưu tiên vừa";
    case "low":
      return "Tham khảo";
  }
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("vi-VN", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(date);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}
