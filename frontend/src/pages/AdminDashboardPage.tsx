/** Admin-only aggregate dashboard backed by existing PostgreSQL tables. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  BarChart3,
  FileImage,
  FileText,
  Lock,
  Search,
  Unlock,
  UserPlus,
  Users,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { formatDateTime } from "../i18n/vi";
import {
  ApiError,
  getAdminDashboard,
  listAdminAccounts,
  setAdminAccountActive,
} from "../lib/apiClient";
import { useAuth } from "../lib/useAuth";

const CATEGORY_LABELS = {
  image: "Hình ảnh",
  pdf: "PDF",
  docx: "DOCX",
} as const;

const CATEGORY_COLORS = {
  image: "#22d3ee",
  pdf: "#3b82f6",
  docx: "#f97316",
} as const;

export function AdminDashboardPage(): ReactNode {
  const queryClient = useQueryClient();
  const { user: currentUser } = useAuth();
  const [accountSearch, setAccountSearch] = useState("");
  const [accountActionError, setAccountActionError] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ["admin-dashboard"],
    queryFn: getAdminDashboard,
  });

  const accountsQuery = useQuery({
    queryKey: ["admin-accounts", accountSearch],
    queryFn: () =>
      listAdminAccounts({
        search: accountSearch.trim() || undefined,
        limit: 20,
        offset: 0,
      }),
  });

  const accountStatusMutation = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) =>
      setAdminAccountActive(id, isActive),
    onSuccess: () => {
      setAccountActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["admin-accounts"] });
    },
    onError: (err: unknown) => {
      setAccountActionError(
        err instanceof ApiError ? err.message : "Không thể cập nhật tài khoản.",
      );
    },
  });

  if (query.isLoading) {
    return (
      <div role="status" className="space-y-4">
        <div className="h-10 w-56 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[1, 2, 3, 4].map((n) => (
            <div
              key={n}
              className="h-28 animate-pulse rounded-2xl bg-slate-200 dark:bg-slate-800"
            />
          ))}
        </div>
      </div>
    );
  }

  if (query.isError || !query.data) {
    return (
      <div role="alert" className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-rose-900">
        Không thể tải dữ liệu quản trị.
      </div>
    );
  }

  const data = query.data;
  const maxCount = Math.max(
    1,
    ...data.checks_over_time.map((point) => point.count),
  );
  const yMax = Math.max(1, Math.ceil(maxCount));
  const yTicks = Array.from({ length: yMax + 1 }, (_, index) => index);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          Dashboard quản trị
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Thống kê tổng hợp từ dữ liệu phân tích và tài khoản hiện có.
        </p>
      </div>

      <div
        role="alert"
        className="flex gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100"
      >
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
        <span>Kết quả chỉ mang tính tham khảo, không phải bằng chứng pháp lý.</span>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <MetricCard icon={BarChart3} label="Tổng lượt kiểm tra" value={data.total_checks} />
        <MetricCard icon={Users} label="Tổng tài khoản" value={data.total_accounts} />
        <MetricCard
          icon={UserPlus}
          label="Tài khoản mới 7 ngày"
          value={data.new_accounts_7_days}
        />
        <MetricCard
          icon={FileImage}
          label="Kiểm tra hình ảnh"
          value={
            data.checks_by_category.find((item) => item.category === "image")?.count ?? 0
          }
        />
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-slate-900 dark:text-white">
              Quản lý tài khoản
            </h2>
            <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
              Tìm kiếm, khóa hoặc mở khóa tài khoản. Không thể khóa tài khoản đang đăng nhập.
            </p>
          </div>
          <label className="flex min-w-64 items-center gap-2 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950">
            <Search className="h-4 w-4 text-slate-500" aria-hidden="true" />
            <span className="sr-only">Tìm tài khoản theo email</span>
            <input
              type="search"
              value={accountSearch}
              onChange={(event) => setAccountSearch(event.target.value)}
              placeholder="Tìm theo email..."
              className="w-full bg-transparent outline-none"
            />
          </label>
        </div>

        {accountActionError && (
          <div
            role="alert"
            className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900"
          >
            {accountActionError}
          </div>
        )}

        {accountsQuery.isLoading ? (
          <div role="status" className="mt-4 h-24 animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800" />
        ) : accountsQuery.isError ? (
          <div role="alert" className="mt-4 text-sm text-rose-700">
            Không thể tải danh sách tài khoản.
          </div>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-3 py-2">Email</th>
                  <th className="px-3 py-2">Vai trò</th>
                  <th className="px-3 py-2">Trạng thái</th>
                  <th className="px-3 py-2">Lượt phân tích</th>
                  <th className="px-3 py-2">Ngày tạo</th>
                  <th className="px-3 py-2 text-right">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {accountsQuery.data?.items.map((account) => {
                  const isCurrent = account.id === currentUser?.id;
                  return (
                    <tr key={account.id}>
                      <td className="px-3 py-3 font-medium">{account.email}</td>
                      <td className="px-3 py-3">{account.role === "admin" ? "Admin" : "User"}</td>
                      <td className="px-3 py-3">
                        <span
                          className={`inline-flex rounded-full px-2 py-1 text-xs font-semibold ${
                            account.is_active
                              ? "bg-emerald-100 text-emerald-900"
                              : "bg-rose-100 text-rose-900"
                          }`}
                        >
                          {account.is_active ? "Đang hoạt động" : "Đã khóa"}
                        </span>
                      </td>
                      <td className="px-3 py-3 tabular-nums">{account.analysis_count}</td>
                      <td className="px-3 py-3 text-xs text-slate-500">
                        {formatDateTime(account.created_at)}
                      </td>
                      <td className="px-3 py-3 text-right">
                        <button
                          type="button"
                          disabled={
                            isCurrent ||
                            accountStatusMutation.isPending
                          }
                          onClick={() =>
                            accountStatusMutation.mutate({
                              id: account.id,
                              isActive: !account.is_active,
                            })
                          }
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold disabled:opacity-40"
                        >
                          {account.is_active ? (
                            <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                          ) : (
                            <Unlock className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                          {account.is_active ? "Khóa" : "Mở khóa"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-lg font-semibold text-slate-900 dark:text-white">
            Lượt kiểm tra theo loại tệp
          </h2>
          <div className="mt-4 space-y-3">
            {data.checks_by_category.map((item) => (
              <div key={item.category} className="flex items-center justify-between">
                <span className="inline-flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
                  {item.category === "image" ? (
                    <FileImage className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <FileText className="h-4 w-4" aria-hidden="true" />
                  )}
                  {CATEGORY_LABELS[item.category]}
                </span>
                <strong className="tabular-nums">{item.count}</strong>
              </div>
            ))}
          </div>
        </section>

        <section className="rounded-2xl border border-slate-700 bg-slate-950 p-5 text-white shadow-lg">
          <h2 className="text-lg font-semibold text-white">
            Lượt kiểm tra theo loại tệp qua từng ngày
          </h2>
          <div className="mt-4 flex flex-wrap gap-4 text-xs text-slate-300">
            {(["image", "pdf", "docx"] as const).map((category) => (
              <span key={category} className="inline-flex items-center gap-2">
                <span
                  className="h-3 w-3 rounded-sm"
                  style={{ backgroundColor: CATEGORY_COLORS[category] }}
                />
                {CATEGORY_LABELS[category]}
              </span>
            ))}
          </div>

          <div className="mt-5 overflow-x-auto pb-3">
            <div className="flex min-w-[950px] gap-3">
              <div
                className="flex w-8 shrink-0 flex-col justify-between pb-7 text-right text-[10px] text-slate-400"
                aria-hidden="true"
              >
                {[...yTicks].reverse().map((tick) => (
                  <span key={tick}>{tick}</span>
                ))}
              </div>

              <div
                className="relative flex h-[260px] flex-1 items-end gap-2 border-b border-l border-slate-700 px-2"
                role="img"
                aria-label="Biểu đồ cột chồng số lượt kiểm tra theo loại tệp trong 30 ngày"
              >
                {yTicks.map((tick) => (
                  <span
                    key={tick}
                    className="pointer-events-none absolute left-0 right-0 border-t border-slate-800"
                    style={{ bottom: `${(tick / yMax) * 100}%` }}
                    aria-hidden="true"
                  />
                ))}

                {data.checks_over_time.map((point) => {
                  const dateLabel = new Date(`${point.date}T00:00:00`);
                  const dayLabel = Number.isNaN(dateLabel.getTime())
                    ? point.date
                    : new Intl.DateTimeFormat("vi-VN", {
                        day: "2-digit",
                        month: "2-digit",
                      }).format(dateLabel);
                  const segments = [
                    { key: "image", count: point.image_count },
                    { key: "pdf", count: point.pdf_count },
                    { key: "docx", count: point.docx_count },
                  ] as const;

                  return (
                    <div
                      key={point.date}
                      className="relative z-10 flex h-full min-w-5 flex-1 flex-col items-center justify-end"
                    >
                      {point.count > 0 && (
                        <span
                          className="mb-1 text-[10px] font-bold tabular-nums text-white"
                          aria-label={`${dayLabel}: tổng ${point.count} lượt`}
                        >
                          {point.count}
                        </span>
                      )}
                      <div
                        className="flex w-full max-w-8 flex-col-reverse overflow-hidden rounded-t-md"
                        style={{ height: `${(point.count / yMax) * 210}px` }}
                        title={`${dayLabel}: ${point.count} lượt`}
                      >
                        {segments.map((segment) =>
                          segment.count > 0 ? (
                            <div
                              key={segment.key}
                              className="flex min-h-4 items-center justify-center text-[9px] font-bold text-slate-950"
                              style={{
                                height: `${(segment.count / point.count) * 100}%`,
                                backgroundColor: CATEGORY_COLORS[segment.key],
                              }}
                              aria-label={`${CATEGORY_LABELS[segment.key]}: ${segment.count}`}
                            >
                              {segment.count}
                            </div>
                          ) : null,
                        )}
                      </div>
                      <span className="absolute top-full mt-2 whitespace-nowrap text-[9px] text-slate-400">
                        {dayLabel}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}

function MetricCard({
  icon: Icon,
  label,
  value,
}: {
  icon: typeof BarChart3;
  label: string;
  value: number;
}): ReactNode {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
        <Icon className="h-4 w-4" aria-hidden="true" />
        <span>{label}</span>
      </div>
      <p className="mt-3 text-3xl font-bold tabular-nums text-slate-900 dark:text-white">
        {value}
      </p>
    </div>
  );
}
