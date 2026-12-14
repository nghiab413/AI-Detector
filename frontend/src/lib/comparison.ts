import type { AnalysisResult, SignalOut } from "../schemas/api";

export interface ComparisonMetric {
  label: string;
  left: number | null;
  right: number | null;
  delta: number | null;
}

export function buildComparisonMetrics(
  left: AnalysisResult,
  right: AnalysisResult,
): ComparisonMetric[] {
  return [
    {
      label: "Khả năng do AI tạo",
      left: left.ai_probability,
      right: right.ai_probability,
      delta: delta(left.ai_probability, right.ai_probability),
    },
    {
      label: "Khả năng đã chỉnh sửa",
      left: left.manipulation_probability,
      right: right.manipulation_probability,
      delta: delta(left.manipulation_probability, right.manipulation_probability),
    },
    {
      label: "Mức độ tin cậy",
      left: left.confidence,
      right: right.confidence,
      delta: delta(left.confidence, right.confidence),
    },
  ];
}

export function mainEvidence(analysis: AnalysisResult): SignalOut | null {
  return (
    analysis.signals
      .filter((signal) => signal.status === "ok" && signal.value !== null)
      .sort((a, b) => b.effective_weight - a.effective_weight)[0] ?? null
  );
}

export function analysisDurationMs(analysis: AnalysisResult): number | null {
  if (!analysis.completed_at) return null;
  const start = Date.parse(analysis.created_at);
  const end = Date.parse(analysis.completed_at);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return null;
  return end - start;
}

function delta(left: number | null, right: number | null): number | null {
  if (left === null || right === null) return null;
  return Number((right - left).toFixed(2));
}
