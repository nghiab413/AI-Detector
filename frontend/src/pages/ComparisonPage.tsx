/** Responsive two-result comparison page. */

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, GitCompareArrows } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { formatDateTime } from "../i18n/vi";
import { getAnalysis, getFile } from "../lib/apiClient";
import {
  analysisDurationMs,
  buildComparisonMetrics,
  mainEvidence,
} from "../lib/comparison";
import type { AnalysisResult } from "../schemas/api";

function formatPercent(value: number | null): string {
  return value === null ? "—" : `${value.toFixed(1)}%`;
}

function formatDuration(ms: number | null): string {
  if (ms === null) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} giây`;
}

export function ComparisonPage(): ReactNode {
  const { firstId = "", secondId = "" } = useParams();
  const leftQuery = useQuery({
    queryKey: ["analysis", firstId],
    queryFn: () => getAnalysis(firstId),
    enabled: Boolean(firstId),
  });
  const rightQuery = useQuery({
    queryKey: ["analysis", secondId],
    queryFn: () => getAnalysis(secondId),
    enabled: Boolean(secondId),
  });

  const leftFileId = leftQuery.data?.file_id;
  const rightFileId = rightQuery.data?.file_id;
  const leftFileQuery = useQuery({
    queryKey: ["file", leftFileId],
    queryFn: () => getFile(leftFileId ?? ""),
    enabled: Boolean(leftFileId),
  });
  const rightFileQuery = useQuery({
    queryKey: ["file", rightFileId],
    queryFn: () => getFile(rightFileId ?? ""),
    enabled: Boolean(rightFileId),
  });

  if (leftQuery.isLoading || rightQuery.isLoading) {
    return <div role="status">Đang tải kết quả để so sánh...</div>;
  }

  if (leftQuery.isError || rightQuery.isError || !leftQuery.data || !rightQuery.data) {
    return (
      <div role="alert" className="rounded-2xl border border-rose-200 bg-white p-6">
        Không thể tải hai kết quả để so sánh.
      </div>
    );
  }

  const left = leftQuery.data;
  const right = rightQuery.data;
  const metrics = buildComparisonMetrics(left, right);

  return (
    <div className="space-y-6">
      <div>
        <Link
          to="/dashboard"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-700"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Quay lại lịch sử</span>
        </Link>
        <h1 className="mt-2 text-2xl font-bold text-slate-900 dark:text-white">
          So sánh hai kết quả
        </h1>
      </div>

      <div
        role="alert"
        className="flex gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"
      >
        <AlertTriangle className="h-5 w-5 shrink-0" aria-hidden="true" />
        <span>Kết quả chỉ mang tính tham khảo, không phải bằng chứng pháp lý.</span>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <ResultCard
          title={leftFileQuery.data?.original_filename ?? "Kết quả 1"}
          analysis={left}
        />
        <ResultCard
          title={rightFileQuery.data?.original_filename ?? "Kết quả 2"}
          analysis={right}
        />
      </div>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <GitCompareArrows className="h-5 w-5" aria-hidden="true" />
          Chênh lệch rõ ràng
        </h2>
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          {metrics.map((metric) => (
            <div key={metric.label} className="rounded-xl bg-slate-50 p-4 dark:bg-slate-950">
              <p className="text-xs text-slate-600 dark:text-slate-400">{metric.label}</p>
              <p className="mt-2 text-lg font-bold tabular-nums">
                {metric.delta === null
                  ? "Không đủ dữ liệu"
                  : `${metric.delta > 0 ? "+" : ""}${metric.delta.toFixed(1)} điểm`}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Kết quả 2 − Kết quả 1
              </p>
            </div>
          ))}
        </div>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-lg font-semibold">Bằng chứng chính</h2>
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <EvidenceCard title="Kết quả 1" analysis={left} />
          <EvidenceCard title="Kết quả 2" analysis={right} />
        </div>
      </section>
    </div>
  );
}

function ResultCard({
  title,
  analysis,
}: {
  title: string;
  analysis: AnalysisResult;
}): ReactNode {
  return (
    <article className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      <h2 className="truncate text-lg font-semibold text-slate-900 dark:text-white">{title}</h2>
      <dl className="mt-4 space-y-3 text-sm">
        <MetricRow label="Khả năng do AI tạo" value={formatPercent(analysis.ai_probability)} />
        <MetricRow
          label="Khả năng đã chỉnh sửa"
          value={formatPercent(analysis.manipulation_probability)}
        />
        <MetricRow label="Mức độ tin cậy" value={formatPercent(analysis.confidence)} />
        <MetricRow label="Thời gian bắt đầu" value={formatDateTime(analysis.created_at)} />
        <MetricRow
          label="Thời gian phân tích"
          value={formatDuration(analysisDurationMs(analysis))}
        />
      </dl>
    </article>
  );
}

function EvidenceCard({
  title,
  analysis,
}: {
  title: string;
  analysis: AnalysisResult;
}): ReactNode {
  const evidence = mainEvidence(analysis);
  return (
    <div className="rounded-xl bg-slate-50 p-4 dark:bg-slate-950">
      <p className="text-xs font-semibold uppercase text-slate-500">{title}</p>
      {evidence ? (
        <>
          <p className="mt-2 font-semibold">{evidence.display_name}</p>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            {evidence.evidence}
          </p>
        </>
      ) : (
        <p className="mt-2 text-sm text-slate-600">Không có bằng chứng chính khả dụng.</p>
      )}
    </div>
  );
}

function MetricRow({ label, value }: { label: string; value: string }): ReactNode {
  return (
    <div className="flex items-center justify-between gap-4">
      <dt className="text-slate-600 dark:text-slate-400">{label}</dt>
      <dd className="font-semibold tabular-nums text-slate-900 dark:text-white">{value}</dd>
    </div>
  );
}
