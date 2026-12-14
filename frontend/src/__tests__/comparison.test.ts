import { describe, expect, it } from "vitest";
import { buildComparisonMetrics, mainEvidence } from "../lib/comparison";
import type { AnalysisResult } from "../schemas/api";

function makeAnalysis(
  id: string,
  ai: number,
  manipulation: number,
  confidence: number,
): AnalysisResult {
  return {
    id,
    file_id: `${id}-file`,
    status: "done",
    progress: 100,
    algorithm_version: "v1",
    ai_probability: ai,
    manipulation_probability: manipulation,
    confidence,
    verdict_level: "medium",
    disclaimer: "Tham khảo",
    signals: [
      {
        signal_name: "img_ela",
        display_name: "ELA",
        target_axis: "both",
        value: 0.8,
        weight: 0.7,
        effective_weight: 0.7,
        status: "ok",
        evidence: "Bằng chứng chính",
        details: {},
      },
    ],
    explanation: null,
    remediation: [],
    limitations: [],
    suspicious_spans: [],
    artifacts: [],
    error_code: null,
    created_at: "2026-12-01T10:00:00Z",
    completed_at: "2026-12-01T10:00:02Z",
  };
}

describe("result comparison helpers", () => {
  it("calculates explicit deltas from result 1 to result 2", () => {
    const metrics = buildComparisonMetrics(
      makeAnalysis("one", 20, 30, 60),
      makeAnalysis("two", 35, 25, 80),
    );
    expect(metrics.map((metric) => metric.delta)).toEqual([15, -5, 20]);
  });

  it("chooses the strongest available evidence", () => {
    const analysis = makeAnalysis("one", 20, 30, 60);
    expect(mainEvidence(analysis)?.evidence).toBe("Bằng chứng chính");
  });
});
