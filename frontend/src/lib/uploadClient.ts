/**
 * Client-side UX pre-validation and direct RustFS presigned PUT upload with progress & abort.
 * Server-side magic-bytes and archive validation remains the source of truth.
 */

export const MAX_IMAGE_BYTES = 20 * 1024 * 1024;
export const MAX_DOC_BYTES = 25 * 1024 * 1024;
export const MIN_FILE_BYTES = 100;

export const ALLOWED_MIME_TYPES = [
  "image/jpeg",
  "image/png",
  "image/webp",
  "application/pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
] as const;

export type AllowedMimeType = (typeof ALLOWED_MIME_TYPES)[number];

const EXTENSION_TO_MIME: Record<string, AllowedMimeType> = {
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".png": "image/png",
  ".webp": "image/webp",
  ".pdf": "application/pdf",
  ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
};

const IMAGE_MIMES = new Set<string>(["image/jpeg", "image/png", "image/webp"]);

export type ClientFileCheck =
  | { ok: true; contentType: AllowedMimeType; isImage: boolean }
  | { ok: false; error: string };

export function detectAllowedMime(file: File): AllowedMimeType | null {
  if ((ALLOWED_MIME_TYPES as readonly string[]).includes(file.type)) {
    return file.type as AllowedMimeType;
  }
  const lower = file.name.toLowerCase();
  const dot = lower.lastIndexOf(".");
  if (dot >= 0) {
    const ext = lower.slice(dot);
    return EXTENSION_TO_MIME[ext] ?? null;
  }
  return null;
}

export function validateFileClientSide(file: File): ClientFileCheck {
  const mime = detectAllowedMime(file);
  if (!mime) {
    return {
      ok: false,
      error: "Chỉ hỗ trợ ảnh JPEG, PNG, WebP và tài liệu PDF, DOCX.",
    };
  }
  if (file.size < MIN_FILE_BYTES) {
    return {
      ok: false,
      error: "Tệp quá nhỏ hoặc rỗng (tối thiểu 100 byte).",
    };
  }
  const isImage = IMAGE_MIMES.has(mime);
  const maxBytes = isImage ? MAX_IMAGE_BYTES : MAX_DOC_BYTES;
  if (file.size > maxBytes) {
    return {
      ok: false,
      error: isImage
        ? "Kích thước ảnh vượt quá giới hạn tối đa 20 MB."
        : "Kích thước tài liệu vượt quá giới hạn tối đa 25 MB.",
    };
  }
  return { ok: true, contentType: mime, isImage };
}

/** Verify presigned URL targets the same-origin /storage/uploads/ path before uploading bytes. */
export function assertSafePresignedUrl(rawUrl: string): URL {
  const parsed = new URL(rawUrl, window.location.origin);
  if (parsed.origin !== window.location.origin || !parsed.pathname.startsWith("/storage/uploads/")) {
    throw new Error("URL tải lên không hợp lệ hoặc khác nguồn cho phép.");
  }
  return parsed;
}

export function putFileWithProgress(params: {
  uploadUrl: string;
  headers: Record<string, string>;
  file: File;
  onProgress: (percent: number) => void;
  signal?: AbortSignal;
}): Promise<void> {
  const safeUrl = assertSafePresignedUrl(params.uploadUrl);

  return new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest();

    const handleAbort = (): void => {
      xhr.abort();
      reject(new DOMException("Upload aborted", "AbortError"));
    };

    if (params.signal) {
      if (params.signal.aborted) {
        reject(new DOMException("Upload aborted", "AbortError"));
        return;
      }
      params.signal.addEventListener("abort", handleAbort, { once: true });
    }

    const cleanup = (): void => {
      params.signal?.removeEventListener("abort", handleAbort);
    };

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        const pct = Math.min(100, Math.round((event.loaded / event.total) * 100));
        params.onProgress(pct);
      }
    };

    xhr.onload = () => {
      cleanup();
      if (xhr.status >= 200 && xhr.status < 300) {
        params.onProgress(100);
        resolve();
      } else {
        reject(new Error(`Tải tệp lên bộ lưu trữ thất bại (HTTP ${xhr.status}).`));
      }
    };

    xhr.onerror = () => {
      cleanup();
      reject(new Error("Mất kết nối mạng khi đang tải tệp lên."));
    };

    xhr.onabort = () => {
      cleanup();
      reject(new DOMException("Upload aborted", "AbortError"));
    };

    xhr.open("PUT", safeUrl.toString(), true);
    for (const [key, value] of Object.entries(params.headers)) {
      if (key.toLowerCase() === "host" || key.toLowerCase() === "content-length") {
        continue;
      }
      xhr.setRequestHeader(key, value);
    }
    xhr.send(params.file);
  });
}
