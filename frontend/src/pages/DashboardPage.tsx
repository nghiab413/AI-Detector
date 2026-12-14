/** Dashboard listing user-owned analyses with filters, pagination, and safe deletion. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileText,
  GitCompareArrows,
  Image as ImageIcon,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { formatAnalysisStatus, formatCategory, formatDateTime } from "../i18n/vi";
import {
  ApiError,
  deleteAllAnalyses,
  deleteAnalysis,
  listAnalyses,
} from "../lib/apiClient";
import type { AnalysisListItem } from "../schemas/api";

const PAGE_SIZE = 10;

function statusPillClass(status: AnalysisListItem["status"]): string {
  switch (status) {
    case "done":
      return "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200";
    case "running":
    case "queued":
      return "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200";
    case "failed":
      return "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200";
  }
}

export function DashboardPage(): ReactNode {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [sortBy, setSortBy] = useState<"created_at" | "ai_probability" | "manipulation_probability">(
    "created_at",
  );
  const [page, setPage] = useState(0);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [confidenceMin, setConfidenceMin] = useState("");
  const [confidenceMax, setConfidenceMax] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [confirmClearAll, setConfirmClearAll] = useState(false);

  const query = useQuery({
    queryKey: [
      "analyses",
      {
        categoryFilter,
        statusFilter,
        sortBy,
        page,
        search,
        dateFrom,
        dateTo,
        confidenceMin,
        confidenceMax,
      },
    ],
    queryFn: () =>
      listAnalyses({
        file_category: categoryFilter || undefined,
        status: statusFilter || undefined,
        sort_by: sortBy,
        sort_order: "desc",
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
        search: search.trim() || undefined,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
        confidence_min: confidenceMin === "" ? undefined : Number(confidenceMin),
        confidence_max: confidenceMax === "" ? undefined : Number(confidenceMax),
      }),
    refetchInterval: (q) => {
      const hasActive = q.state.data?.items.some(
        (item) => item.status === "queued" || item.status === "running",
      );
      return hasActive ? 3000 : false;
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => deleteAnalysis(id),
    onSuccess: () => {
      setConfirmDeleteId(null);
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["analyses"] });
    },
    onError: (err: unknown) => {
      setActionError(err instanceof ApiError ? err.message : "Không thể xóa phân tích.");
    },
  });

  const clearAllMut = useMutation({
    mutationFn: deleteAllAnalyses,
    onSuccess: () => {
      setConfirmClearAll(false);
      setSelectedIds([]);
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["analyses"] });
    },
    onError: (err: unknown) => {
      setActionError(err instanceof ApiError ? err.message : "Không thể xóa lịch sử.");
    },
  });

  const toggleSelected = (id: string): void => {
    setActionError(null);
    setSelectedIds((current) => {
      if (current.includes(id)) {
        return current.filter((value) => value !== id);
      }
      if (current.length >= 2) {
        setActionError("Chỉ được chọn tối đa 2 kết quả để so sánh.");
        return current;
      }
      return [...current, id];
    });
  };

  const total = query.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const items = query.data?.items ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Lịch sử phân tích của bạn
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Theo dõi trạng thái, phần trăm ước lượng AI/chỉnh sửa và xem báo cáo chi tiết.
          </p>
        </div>

        <Link
          to="/upload"
          className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700"
        >
          <Plus className="h-4 w-4" aria-hidden="true" />
          <span>Tải tệp phân tích mới</span>
        </Link>
      </div>

      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <label className="flex min-w-64 flex-1 items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <Search className="h-4 w-4" aria-hidden="true" />
          <span className="sr-only">Tìm theo tên tệp</span>
          <input
            type="search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(0);
            }}
            placeholder="Tìm theo tên tệp..."
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <span>Từ ngày:</span>
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => {
              setDateFrom(e.target.value);
              setPage(0);
            }}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <span>Đến ngày:</span>
          <input
            type="date"
            value={dateTo}
            onChange={(e) => {
              setDateTo(e.target.value);
              setPage(0);
            }}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <span>Độ tin cậy từ:</span>
          <input
            type="number"
            min={0}
            max={100}
            value={confidenceMin}
            onChange={(e) => {
              setConfidenceMin(e.target.value);
              setPage(0);
            }}
            className="w-20 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <span>Đến:</span>
          <input
            type="number"
            min={0}
            max={100}
            value={confidenceMax}
            onChange={(e) => {
              setConfidenceMax(e.target.value);
              setPage(0);
            }}
            className="w-20 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <span>Loại tệp:</span>
          <select
            value={categoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setPage(0);
            }}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          >
            <option value="">Tất cả</option>
            <option value="image">Hình ảnh</option>
            <option value="pdf">PDF</option>
            <option value="docx">Word (DOCX)</option>
          </select>
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <span>Trạng thái:</span>
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(0);
            }}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          >
            <option value="">Tất cả</option>
            <option value="done">Hoàn tất</option>
            <option value="running">Đang phân tích</option>
            <option value="queued">Đang chờ</option>
            <option value="failed">Thất bại</option>
          </select>
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
          <span>Sắp xếp:</span>
          <select
            value={sortBy}
            onChange={(e) => {
              setSortBy(
                e.target.value as "created_at" | "ai_probability" | "manipulation_probability",
              );
              setPage(0);
            }}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          >
            <option value="created_at">Mới nhất</option>
            <option value="ai_probability">% AI cao nhất</option>
            <option value="manipulation_probability">% Chỉnh sửa cao nhất</option>
          </select>
        </label>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={selectedIds.length !== 2}
            onClick={() => {
              navigate(`/compare/${selectedIds[0]}/${selectedIds[1]}`);
            }}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-40"
          >
            <GitCompareArrows className="h-4 w-4" aria-hidden="true" />
            <span>So sánh 2 kết quả</span>
          </button>
          <span className="text-xs text-slate-600 dark:text-slate-400">
            Đã chọn {selectedIds.length}/2
          </span>
        </div>

        {confirmClearAll ? (
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={clearAllMut.isPending}
              onClick={() => clearAllMut.mutate()}
              className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white"
            >
              Xác nhận xóa toàn bộ
            </button>
            <button
              type="button"
              onClick={() => setConfirmClearAll(false)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            >
              Hủy
            </button>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setConfirmClearAll(true)}
            className="rounded-lg border border-rose-300 px-3 py-1.5 text-xs font-semibold text-rose-700"
          >
            Xóa toàn bộ lịch sử
          </button>
        )}
      </div>

      {actionError && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          {actionError}
        </div>
      )}

      {query.isLoading ? (
        <div className="space-y-3" role="status" aria-label="Đang tải danh sách phân tích">
          {[1, 2, 3].map((n) => (
            <div
              key={n}
              className="h-20 animate-pulse rounded-2xl border border-slate-200 bg-slate-200/70 dark:border-slate-800 dark:bg-slate-800/50"
            />
          ))}
        </div>
      ) : query.isError ? (
        <div
          role="alert"
          className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
        >
          {query.error instanceof ApiError
            ? query.error.message
            : "Không thể tải danh sách phân tích."}
        </div>
      ) : items.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white px-6 py-14 text-center dark:border-slate-700 dark:bg-slate-900">
          <p className="text-base font-semibold text-slate-900 dark:text-white">
            Chưa có phân tích nào
          </p>
          <p className="mt-1 max-w-md text-sm text-slate-600 dark:text-slate-400">
            Tải lên một hình ảnh (JPEG, PNG, WebP) hoặc tài liệu (PDF, DOCX) để nhận báo cáo ước lượng AI và dấu hiệu chỉnh sửa.
          </p>
          <Link
            to="/upload"
            className="mt-5 inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            <span>Bắt đầu phân tích đầu tiên</span>
          </Link>
        </div>
      ) : (
        <>
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <table className="min-w-full divide-y divide-slate-200 text-left text-sm dark:divide-slate-800">
              <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-600 dark:bg-slate-950 dark:text-slate-400">
                <tr>
                  <th scope="col" className="px-4 py-3">So sánh</th>
                  <th scope="col" className="px-4 py-3">Tệp</th>
                  <th scope="col" className="px-4 py-3">Trạng thái</th>
                  <th scope="col" className="px-4 py-3">% AI</th>
                  <th scope="col" className="px-4 py-3">% Chỉnh sửa</th>
                  <th scope="col" className="px-4 py-3">Thời gian</th>
                  <th scope="col" className="px-4 py-3 text-right">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {items.map((item) => (
                  <tr
                    key={item.id}
                    className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40"
                  >
                    <td className="px-4 py-3.5">
                      <input
                        type="checkbox"
                        checked={selectedIds.includes(item.id)}
                        disabled={item.status !== "done"}
                        aria-label={`Chọn ${item.original_filename} để so sánh`}
                        onChange={() => toggleSelected(item.id)}
                        className="h-4 w-4 rounded border-slate-300 text-indigo-600"
                      />
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-2.5">
                        {item.file_category === "image" ? (
                          <ImageIcon
                            className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400"
                            aria-hidden="true"
                          />
                        ) : (
                          <FileText
                            className="h-4 w-4 shrink-0 text-indigo-600 dark:text-indigo-400"
                            aria-hidden="true"
                          />
                        )}
                        <div className="min-w-0">
                          <Link
                            to={`/analyses/${item.id}`}
                            className="block max-w-xs truncate font-semibold text-slate-900 hover:text-indigo-700 dark:text-white dark:hover:text-indigo-300"
                          >
                            {item.original_filename}
                          </Link>
                          <span className="text-xs text-slate-500 dark:text-slate-400">
                            {formatCategory(item.file_category)}
                          </span>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold ${statusPillClass(item.status)}`}
                      >
                        {formatAnalysisStatus(item.status)}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 font-semibold tabular-nums text-slate-900 dark:text-white">
                      {item.ai_probability !== null ? `${item.ai_probability.toFixed(1)}%` : "—"}
                    </td>
                    <td className="px-4 py-3.5 font-semibold tabular-nums text-slate-900 dark:text-white">
                      {item.manipulation_probability !== null
                        ? `${item.manipulation_probability.toFixed(1)}%`
                        : "—"}
                    </td>
                    <td className="px-4 py-3.5 text-xs text-slate-600 dark:text-slate-400">
                      {formatDateTime(item.created_at)}
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <div className="inline-flex items-center gap-2">
                        <Link
                          to={`/analyses/${item.id}`}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                        >
                          <span>Xem</span>
                          <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                        </Link>
                        {confirmDeleteId === item.id ? (
                          <div className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              disabled={deleteMut.isPending}
                              onClick={() => deleteMut.mutate(item.id)}
                              className="rounded-lg bg-rose-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-rose-700"
                            >
                              Xác nhận xóa
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(null)}
                              className="rounded-lg border border-slate-300 px-2 py-1 text-xs text-slate-700 dark:border-slate-700 dark:text-slate-300"
                            >
                              Hủy
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            aria-label={`Xóa phân tích ${item.original_filename}`}
                            onClick={() => setConfirmDeleteId(item.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950/60"
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Xóa</span>
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-400">
            <span>
              Tổng cộng <strong>{total}</strong> phân tích — Trang {page + 1} / {totalPages}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={page === 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                <span>Trước</span>
              </button>
              <button
                type="button"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                <span>Sau</span>
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
