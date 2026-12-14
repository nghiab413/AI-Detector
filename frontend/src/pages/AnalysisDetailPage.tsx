/**
 * Analysis Result page: polls until done, renders disclaimer, gauges, confidence,
 * image heatmap / document spans, expandable signals, explanation, remediation checklist,
 * limitations, and SSE chatbot.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  CheckSquare,
  Download,
  Info,
  Square,
  Trash2,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ChatPanel } from "../components/ChatPanel";
import { DocumentSpansViewer } from "../components/DocumentSpansViewer";
import { ImageHeatmapViewer } from "../components/ImageHeatmapViewer";
import { ProbabilityGauge } from "../components/ProbabilityGauge";
import { SignalList } from "../components/SignalList";
import {
  DISCLAIMER_FALLBACK,
  formatAnalysisStatus,
  formatCategory,
  formatDateTime,
  formatPriority,
  translateErrorCode,
} from "../i18n/vi";
import {
  ApiError,
  deleteAnalysis,
  deleteFile,
  downloadAnalysisReport,
  getAnalysis,
  getFile,
  getFileDownloadUrl,
} from "../lib/apiClient";

function priorityBadgeClass(priority: "high" | "medium" | "low"): string {
  if (priority === "high") {
    return "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200";
  }
  if (priority === "medium") {
    return "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200";
  }
  return "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300";
}

export function AnalysisDetailPage(): ReactNode {
  const { analysisId = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [checkedSteps, setCheckedSteps] = useState<Record<number, boolean>>({});
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  const analysisQuery = useQuery({
    queryKey: ["analysis", analysisId],
    queryFn: () => getAnalysis(analysisId),
    enabled: Boolean(analysisId),
    refetchInterval: (q) => {
      const st = q.state.data?.status;
      return st === "queued" || st === "running" ? 1500 : false;
    },
  });

  const fileId = analysisQuery.data?.file_id;
  const isDone = analysisQuery.data?.status === "done";

  const fileQuery = useQuery({
    queryKey: ["file", fileId],
    queryFn: () => getFile(fileId ?? ""),
    enabled: Boolean(fileId),
  });

  const isImage = fileQuery.data?.file_category === "image";

  const downloadUrlQuery = useQuery({
    queryKey: ["file-download-url", fileId],
    queryFn: () => getFileDownloadUrl(fileId ?? ""),
    enabled: Boolean(fileId && isDone && isImage),
    staleTime: 60_000,
  });

  const deleteAnalysisMut = useMutation({
    mutationFn: () => deleteAnalysis(analysisId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["analyses"] });
      navigate("/dashboard", { replace: true });
    },
    onError: (err: unknown) => {
      setDeleteError(err instanceof ApiError ? err.message : "Không thể xóa phân tích.");
    },
  });

  const deleteFileMut = useMutation({
    mutationFn: () => deleteFile(fileId ?? ""),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["analyses"] });
      navigate("/dashboard", { replace: true });
    },
    onError: (err: unknown) => {
      setDeleteError(err instanceof ApiError ? err.message : "Không thể xóa tệp gốc.");
    },
  });

  const exportReportMut = useMutation({
    mutationFn: () => downloadAnalysisReport(analysisId),
    onSuccess: (blob) => {
      setExportError(null);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `aidetector-report-${analysisId}.pdf`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 0);
    },
    onError: (err: unknown) => {
      setExportError(
        err instanceof ApiError ? err.message : "Không thể tải báo cáo PDF.",
      );
    },
  });

  if (analysisQuery.isLoading) {
    return (
      <div className="space-y-4" role="status" aria-label="Đang tải kết quả phân tích">
        <div className="h-10 w-64 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="h-52 animate-pulse rounded-2xl bg-slate-200 dark:bg-slate-800" />
          <div className="h-52 animate-pulse rounded-2xl bg-slate-200 dark:bg-slate-800" />
        </div>
      </div>
    );
  }

  if (analysisQuery.isError || !analysisQuery.data) {
    const errMsg =
      analysisQuery.error instanceof ApiError
        ? analysisQuery.error.message
        : "Không tìm thấy kết quả phân tích hoặc bạn không có quyền truy cập.";
    return (
      <div className="mx-auto max-w-xl space-y-4 rounded-2xl border border-rose-200 bg-white p-8 text-center dark:border-rose-900 dark:bg-slate-900">
        <h1 className="text-xl font-bold text-slate-900 dark:text-white">Không thể mở báo cáo</h1>
        <p className="text-sm text-rose-800 dark:text-rose-300" role="alert">
          {errMsg}
        </p>
        <Link
          to="/dashboard"
          className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>Quay lại tổng quan</span>
        </Link>
      </div>
    );
  }

  const analysis = analysisQuery.data;
  const fileInfo = fileQuery.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link
            to="/dashboard"
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-700 hover:underline dark:text-indigo-400"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Quay lại danh sách</span>
          </Link>
          <h1 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            {fileInfo ? fileInfo.original_filename : "Báo cáo phân tích"}
          </h1>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
            {fileInfo ? `${formatCategory(fileInfo.file_category)} • ` : ""}
            Phiên bản thuật toán: {analysis.algorithm_version} • Tạo lúc{" "}
            {formatDateTime(analysis.created_at)}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {isDone && (
            <button
              type="button"
              disabled={exportReportMut.isPending}
              onClick={() => exportReportMut.mutate()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{exportReportMut.isPending ? "Đang tạo PDF..." : "Xuất báo cáo PDF"}</span>
            </button>
          )}
          <button
            type="button"
            disabled={deleteAnalysisMut.isPending}
            onClick={() => deleteAnalysisMut.mutate()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-white px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-900 dark:bg-slate-900 dark:text-rose-300"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Xóa phân tích</span>
          </button>
          {fileId && (
            <button
              type="button"
              disabled={deleteFileMut.isPending}
              onClick={() => deleteFileMut.mutate()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-3 py-2 text-xs font-semibold text-white hover:bg-rose-700"
            >
              <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Xóa tệp & báo cáo</span>
            </button>
          )}
        </div>
      </div>

      {deleteError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          {deleteError}
        </div>
      )}

      {exportError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          {exportError}
        </div>
      )}

      {/* Mandatory probabilistic disclaimer */}
      <div
        role="note"
        aria-label="Cảnh báo giới hạn ước lượng"
        className="flex items-start gap-3 rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-100"
      >
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700 dark:text-amber-400" aria-hidden="true" />
        <div className="space-y-1">
          <p className="font-semibold">
            {analysis.disclaimer || DISCLAIMER_FALLBACK}
          </p>
          {analysis.confidence !== null && (
            <p className="text-xs">
              Độ tin cậy của phép ước lượng:{" "}
              <strong className="tabular-nums">{analysis.confidence.toFixed(1)}%</strong> (độ tin
              cậy càng thấp khi tín hiệu bị thiếu hoặc mâu thuẫn).
            </p>
          )}
        </div>
      </div>

      {(analysis.status === "queued" || analysis.status === "running") && (
        <div
          role="status"
          aria-live="polite"
          className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900"
        >
          <div className="flex items-center justify-between text-sm font-semibold text-slate-900 dark:text-white">
            <span>{formatAnalysisStatus(analysis.status)}...</span>
            <span className="tabular-nums">{analysis.progress}%</span>
          </div>
          <svg
            viewBox="0 0 100 6"
            preserveAspectRatio="none"
            className="mt-3 h-2.5 w-full overflow-hidden rounded-full"
            aria-hidden="true"
          >
            <rect
              x="0"
              y="0"
              width="100"
              height="6"
              rx="3"
              className="fill-slate-200 dark:fill-slate-800"
            />
            <rect
              x="0"
              y="0"
              width={Math.max(8, analysis.progress)}
              height="6"
              rx="3"
              className="fill-indigo-600 dark:fill-indigo-400"
            />
          </svg>
          <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
            Trang sẽ tự động cập nhật ngay khi worker hoàn tất các tín hiệu pháp y và tổng hợp giải
            thích.
          </p>
        </div>
      )}

      {analysis.status === "failed" && (
        <div
          role="alert"
          className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          <p className="font-semibold">Quá trình phân tích không thành công.</p>
          <p className="mt-1">
            {translateErrorCode(analysis.error_code ?? undefined, "Vui lòng thử tải lên lại tệp khác.")}
          </p>
        </div>
      )}

      {isDone && (
        <>
          <div className="grid gap-4 md:grid-cols-2">
            <ProbabilityGauge
              label="Khả năng do AI tạo sinh"
              value={analysis.ai_probability}
              subtitle="Ước lượng mức độ trùng khớp với đặc trưng nội dung tạo bởi AI"
            />
            <ProbabilityGauge
              label="Khả năng đã bị chỉnh sửa"
              value={analysis.manipulation_probability}
              subtitle="Ước lượng dấu hiệu cắt ghép, nén lại hoặc can thiệp nội dung"
            />
          </div>

          {analysis.explanation && (
            <section
              aria-label="Giải thích tổng quan"
              className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
            >
              <div className="mb-2 flex items-center gap-2">
                <Info className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
                <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                  Giải thích kết quả
                </h2>
              </div>
              <p className="text-sm leading-relaxed text-slate-800 dark:text-slate-200">
                {analysis.explanation}
              </p>
            </section>
          )}

          {isImage || analysis.artifacts.length > 0 ? (
            <ImageHeatmapViewer
              originalImageUrl={downloadUrlQuery.data?.download_url ?? null}
              artifacts={analysis.artifacts}
              filename={fileInfo?.original_filename}
            />
          ) : (
            <DocumentSpansViewer spans={analysis.suspicious_spans} />
          )}

          <section aria-label="Chi tiết tín hiệu kỹ thuật" className="space-y-3">
            <h2 className="text-lg font-bold text-slate-900 dark:text-white">
              Các tín hiệu phân tích ({analysis.signals.length})
            </h2>
            <SignalList signals={analysis.signals} />
          </section>

          {analysis.remediation.length > 0 && (
            <section
              aria-label="Hướng khắc phục và kiểm chứng"
              className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
            >
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Hướng khắc phục & kiểm chứng khuyến nghị
              </h2>
              <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                Đánh dấu từng bước khi bạn đã kiểm chứng độc lập xong.
              </p>
              <ul className="mt-4 space-y-2.5">
                {analysis.remediation.map((step, idx) => {
                  const checked = Boolean(checkedSteps[idx]);
                  return (
                    <li key={`${step.title}-${idx}`}>
                      <button
                        type="button"
                        role="checkbox"
                        aria-checked={checked}
                        onClick={() =>
                          setCheckedSteps((prev) => ({ ...prev, [idx]: !prev[idx] }))
                        }
                        className={`flex w-full items-start gap-3 rounded-xl border p-3.5 text-left transition ${
                          checked
                            ? "border-emerald-200 bg-emerald-50/50 dark:border-emerald-900 dark:bg-emerald-950/30"
                            : "border-slate-200 bg-slate-50/70 hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-950/70 dark:hover:bg-slate-800/70"
                        }`}
                      >
                        {checked ? (
                          <CheckSquare
                            className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600 dark:text-emerald-400"
                            aria-hidden="true"
                          />
                        ) : (
                          <Square
                            className="mt-0.5 h-5 w-5 shrink-0 text-slate-400"
                            aria-hidden="true"
                          />
                        )}
                        <div className="flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span
                              className={`text-sm font-semibold ${
                                checked
                                  ? "text-slate-500 line-through dark:text-slate-400"
                                  : "text-slate-900 dark:text-white"
                              }`}
                            >
                              {step.title}
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-xs font-semibold ${priorityBadgeClass(step.priority)}`}
                            >
                              {formatPriority(step.priority)}
                            </span>
                          </div>
                          <p className="mt-1 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                            {step.description}
                          </p>
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {analysis.limitations.length > 0 && (
            <section
              aria-label="Giới hạn của kết quả phân tích"
              className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
            >
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Giới hạn cần lưu ý
              </h2>
              <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm text-slate-700 dark:text-slate-300">
                {analysis.limitations.map((lim, i) => (
                  <li key={i}>{lim}</li>
                ))}
              </ul>
            </section>
          )}

          <ChatPanel analysisId={analysis.id} />
        </>
      )}
    </div>
  );
}
