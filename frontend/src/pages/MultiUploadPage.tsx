/** Batch upload page for up to 20 files with per-item progress and retry. */

import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  Image as ImageIcon,
  RefreshCcw,
  UploadCloud,
  X,
} from "lucide-react";
import {
  type DragEvent,
  type ReactNode,
  useEffect,
  useRef,
  useState,
} from "react";
import { Link } from "react-router-dom";
import { formatBytes } from "../i18n/vi";
import {
  ApiError,
  completeUpload,
  createAnalysis,
  getFile,
  presignUpload,
} from "../lib/apiClient";
import {
  type BatchFileCandidate,
  MAX_BATCH_FILES,
  runWithConcurrency,
  validateBatchSelection,
} from "../lib/batchUpload";
import { putFileWithProgress } from "../lib/uploadClient";

type BatchStatus =
  | "idle"
  | "presigning"
  | "uploading"
  | "completing"
  | "validating"
  | "starting_analysis"
  | "success"
  | "error"
  | "canceled";

interface BatchItem extends BatchFileCandidate {
  status: BatchStatus;
  progress: number;
  message: string | null;
  analysisId: string | null;
  previewUrl: string | null;
}

const STATUS_LABELS: Record<BatchStatus, string> = {
  idle: "Sẵn sàng",
  presigning: "Đang xin liên kết...",
  uploading: "Đang tải lên...",
  completing: "Đang xác nhận...",
  validating: "Đang kiểm tra tệp...",
  starting_analysis: "Đang đưa vào hàng đợi...",
  success: "Hoàn tất",
  error: "Thất bại",
  canceled: "Đã hủy",
};

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = window.setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = (): void => {
      window.clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

export function MultiUploadPage(): ReactNode {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const controllersRef = useRef<Map<string, AbortController>>(new Map());
  const previewUrlsRef = useRef<Set<string>>(new Set());
  const [items, setItems] = useState<BatchItem[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [isBatchRunning, setIsBatchRunning] = useState(false);
  const [batchError, setBatchError] = useState<string | null>(null);

  useEffect(() => {
    const controllers = controllersRef.current;
    const previewUrls = previewUrlsRef.current;
    return () => {
      controllers.forEach((controller) => controller.abort());
      previewUrls.forEach((url) => URL.revokeObjectURL(url));
      previewUrls.clear();
    };
  }, []);

  const updateItem = (id: string, patch: Partial<BatchItem>): void => {
    setItems((current) =>
      current.map((item) => (item.id === id ? { ...item, ...patch } : item)),
    );
  };

  const addFiles = (files: readonly File[]): void => {
    setBatchError(null);
    const remaining = Math.max(0, MAX_BATCH_FILES - items.length);
    if (remaining === 0) {
      setBatchError(`Danh sách đã đạt tối đa ${MAX_BATCH_FILES} tệp.`);
      return;
    }
    const selection = validateBatchSelection(files.slice(0, remaining));
    if (selection.error || files.length > remaining) {
      setBatchError(
        selection.error ||
          `Chỉ xử lý tối đa ${MAX_BATCH_FILES} tệp mỗi lần; các tệp còn lại chưa được thêm.`,
      );
    }
    if (selection.items.length === 0) return;

    const nextItems = selection.items.map((candidate) => {
      const previewUrl =
        candidate.isImage && candidate.contentType
          ? URL.createObjectURL(candidate.file)
          : null;
      if (previewUrl) previewUrlsRef.current.add(previewUrl);
      return {
        ...candidate,
        status: candidate.error ? ("error" as const) : ("idle" as const),
        progress: 0,
        message: candidate.error,
        analysisId: null,
        previewUrl,
      };
    });
    setItems((current) => {
      const existing = new Set(current.map((item) => item.id));
      return [...current, ...nextItems.filter((item) => !existing.has(item.id))];
    });
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>): void => {
    event.preventDefault();
    setIsDragging(false);
    if (!isBatchRunning) addFiles(Array.from(event.dataTransfer.files));
  };

  const processItem = async (item: BatchItem): Promise<void> => {
    if (!item.contentType) return;
    const controller = new AbortController();
    controllersRef.current.set(item.id, controller);

    try {
      updateItem(item.id, {
        status: "presigning",
        progress: 0,
        message: null,
      });
      const presigned = await presignUpload({
        filename: item.file.name,
        content_type: item.contentType,
        size_bytes: item.file.size,
      });

      updateItem(item.id, { status: "uploading" });
      await putFileWithProgress({
        uploadUrl: presigned.upload_url,
        headers: presigned.headers,
        file: item.file,
        onProgress: (progress) => updateItem(item.id, { progress }),
        signal: controller.signal,
      });

      updateItem(item.id, { status: "completing", progress: 100 });
      let fileState = await completeUpload(presigned.file_id);

      updateItem(item.id, { status: "validating" });
      for (let attempt = 0; attempt < 60; attempt += 1) {
        if (fileState.status === "ready") break;
        if (fileState.status === "rejected") {
          throw new Error(fileState.reject_reason || "Tệp bị từ chối bởi máy chủ.");
        }
        await sleep(700, controller.signal);
        fileState = await getFile(presigned.file_id, controller.signal);
      }
      if (fileState.status !== "ready") {
        throw new Error("Quá thời gian chờ xác thực tệp.");
      }

      updateItem(item.id, { status: "starting_analysis" });
      const analysis = await createAnalysis(presigned.file_id);
      updateItem(item.id, {
        status: "success",
        analysisId: analysis.id,
        message: "Đã tạo kết quả phân tích.",
      });
    } catch (error: unknown) {
      if (error instanceof DOMException && error.name === "AbortError") {
        updateItem(item.id, {
          status: "canceled",
          message: "Đã hủy xử lý tệp này.",
        });
      } else {
        updateItem(item.id, {
          status: "error",
          message:
            error instanceof ApiError
              ? error.message
              : error instanceof Error
                ? error.message
                : "Không thể xử lý tệp.",
        });
      }
    } finally {
      controllersRef.current.delete(item.id);
    }
  };

  const startBatch = async (): Promise<void> => {
    const eligible = items.filter(
      (item) => item.contentType && (item.status === "idle" || item.status === "error"),
    );
    if (eligible.length === 0) return;
    setIsBatchRunning(true);
    await runWithConcurrency(eligible, 3, processItem);
    setIsBatchRunning(false);
  };

  const retryItem = async (id: string): Promise<void> => {
    const item = items.find((candidate) => candidate.id === id);
    if (item?.contentType) {
      await processItem(item);
    }
  };

  const cancelAll = (): void => {
    controllersRef.current.forEach((controller) => controller.abort());
    setItems((current) =>
      current.map((item) =>
        item.status === "presigning" ||
        item.status === "uploading" ||
        item.status === "completing" ||
        item.status === "validating" ||
        item.status === "starting_analysis"
          ? { ...item, status: "canceled", message: "Đã hủy xử lý tệp." }
          : item,
      ),
    );
    setIsBatchRunning(false);
  };

  const removeItem = (id: string): void => {
    controllersRef.current.get(id)?.abort();
    setItems((current) => {
      const target = current.find((item) => item.id === id);
      if (target?.previewUrl) {
        URL.revokeObjectURL(target.previewUrl);
        previewUrlsRef.current.delete(target.previewUrl);
      }
      return current.filter((item) => item.id !== id);
    });
  };

  const successCount = items.filter((item) => item.status === "success").length;
  const failedCount = items.filter((item) => item.status === "error").length;
  const activeCount = items.filter((item) =>
    [
      "presigning",
      "uploading",
      "completing",
      "validating",
      "starting_analysis",
    ].includes(item.status),
  ).length;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 dark:text-white">
          Kiểm tra nhiều ảnh
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Chọn tối đa {MAX_BATCH_FILES} tệp. Có thể xử lý đồng thời 10 ảnh hoặc nhiều hơn;
          tối đa 3 tệp được tải cùng lúc để tránh treo giao diện.
        </p>
      </div>

      <div
        role="alert"
        className="flex gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"
      >
        <AlertTriangle className="h-5 w-5 shrink-0" aria-hidden="true" />
        <span>Kết quả chỉ mang tính tham khảo, không phải bằng chứng pháp lý.</span>
      </div>

      {batchError && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm">
          {batchError}
        </div>
      )}

      <div
        onDragOver={(event) => {
          event.preventDefault();
          if (!isBatchRunning) setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        className={`rounded-2xl border-2 border-dashed p-8 text-center ${
          isDragging
            ? "border-indigo-500 bg-indigo-50"
            : "border-slate-300 bg-white dark:border-slate-700 dark:bg-slate-900"
        }`}
      >
        <UploadCloud className="mx-auto h-10 w-10 text-indigo-600" aria-hidden="true" />
        <p className="mt-3 font-semibold">Kéo thả nhiều ảnh vào đây hoặc chọn từ máy</p>
        <p className="mt-1 text-xs text-slate-500">JPEG, PNG, WebP ≤ 20 MB • PDF/DOCX ≤ 25 MB</p>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".jpg,.jpeg,.png,.webp,.pdf,.docx,image/jpeg,image/png,image/webp,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          disabled={isBatchRunning}
          onChange={(event) => {
            addFiles(Array.from(event.target.files ?? []));
            event.target.value = "";
          }}
          className="sr-only"
        />
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          className="mt-4 inline-flex rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white"
        >
          Chọn nhiều tệp
        </button>
      </div>

      {items.length > 0 && (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            <SummaryCard label="Thành công" value={successCount} tone="success" />
            <SummaryCard label="Thất bại" value={failedCount} tone="error" />
            <SummaryCard label="Đang xử lý" value={activeCount} tone="active" />
          </div>

          <div className="space-y-3">
            {items.map((item) => (
              <article
                key={item.id}
                className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex items-start gap-3">
                  {item.previewUrl ? (
                    <img
                      src={item.previewUrl}
                      alt=""
                      className="h-14 w-14 rounded-xl object-cover"
                    />
                  ) : (
                    <span className="flex h-14 w-14 items-center justify-center rounded-xl bg-indigo-50">
                      {item.isImage ? (
                        <ImageIcon className="h-6 w-6" aria-hidden="true" />
                      ) : (
                        <FileText className="h-6 w-6" aria-hidden="true" />
                      )}
                    </span>
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <p className="truncate font-semibold">{item.file.name}</p>
                        <p className="text-xs text-slate-500">{formatBytes(item.file.size)}</p>
                      </div>
                      <button
                        type="button"
                        aria-label={`Bỏ ${item.file.name}`}
                        onClick={() => removeItem(item.id)}
                        disabled={isBatchRunning}
                        className="rounded-lg p-1 text-slate-500 disabled:opacity-40"
                      >
                        <X className="h-4 w-4" aria-hidden="true" />
                      </button>
                    </div>
                    <p className="mt-2 text-sm">{STATUS_LABELS[item.status]}</p>
                    {item.message && <p className="mt-1 text-xs text-slate-600">{item.message}</p>}
                    {item.status === "uploading" && (
                      <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-200">
                        <div
                          className="h-full bg-indigo-600"
                          style={{ width: `${item.progress}%` }}
                        />
                      </div>
                    )}
                    {item.status === "success" && item.analysisId && (
                      <Link
                        to={`/analyses/${item.analysisId}`}
                        className="mt-2 inline-flex items-center gap-1 text-sm font-semibold text-indigo-700"
                      >
                        <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                        Xem kết quả
                      </Link>
                    )}
                    {item.status === "error" && item.contentType && (
                      <button
                        type="button"
                        onClick={() => void retryItem(item.id)}
                        className="mt-2 inline-flex items-center gap-1 rounded-lg border px-3 py-1 text-xs"
                      >
                        <RefreshCcw className="h-3.5 w-3.5" aria-hidden="true" />
                        Thử lại
                      </button>
                    )}
                  </div>
                </div>
              </article>
            ))}
          </div>

          <div className="flex flex-wrap justify-end gap-3">
            {isBatchRunning ? (
              <button
                type="button"
                onClick={cancelAll}
                className="rounded-xl border border-rose-300 px-4 py-2 text-sm font-semibold text-rose-700"
              >
                Hủy toàn bộ
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void startBatch()}
                className="rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white"
              >
                Bắt đầu xử lý
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function SummaryCard({
  label,
  value,
  tone,
}: {
  label: string;
  value: number;
  tone: "success" | "error" | "active";
}): ReactNode {
  const classes =
    tone === "success"
      ? "border-emerald-200 bg-emerald-50 text-emerald-900"
      : tone === "error"
        ? "border-rose-200 bg-rose-50 text-rose-900"
        : "border-sky-200 bg-sky-50 text-sky-900";
  return (
    <div className={`rounded-xl border p-4 ${classes}`}>
      <p className="text-xs font-semibold">{label}</p>
      <p className="mt-1 text-2xl font-bold tabular-nums">{value}</p>
    </div>
  );
}
