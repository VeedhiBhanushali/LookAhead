import type { ClassificationMetrics, PricingModel } from "./types";

export function estimateCostPer1k(
  model: PricingModel,
  inputTokens = 86_000,
  outputTokens = 2_400,
  cacheHitRate = 0.68
): number {
  const hit = Math.min(Math.max(cacheHitRate, 0), 0.95);
  const cached = inputTokens * hit;
  const uncached = inputTokens * (1 - hit);
  const single =
    (uncached / 1_000_000) * model.prompt_per_m +
    (cached / 1_000_000) * model.cache_read_per_m +
    (outputTokens / 1_000_000) * model.completion_per_m;
  return Math.round(single * 1000 * 100) / 100;
}

export function simulateRouterInteractive(params: {
  fastModel: PricingModel;
  frontierModel: PricingModel;
  cacheHitRate: number;
  escalationRate: number;
  budgetCapEnabled: boolean;
  budgetCapUsd: number;
  inputTokens?: number;
  outputTokens?: number;
}) {
  const inputTokens = params.inputTokens ?? 86_000;
  const outputTokens = params.outputTokens ?? 2_400;
  const esc = Math.min(Math.max(params.escalationRate, 0), 1);

  const fastCost = estimateCostPer1k(
    params.fastModel,
    Math.round(inputTokens * 0.78),
    Math.round(outputTokens * 0.65),
    params.cacheHitRate
  );
  const frontierEscCost = estimateCostPer1k(
    params.frontierModel,
    Math.round(inputTokens * 0.35),
    Math.round(outputTokens * 0.6),
    Math.min(params.cacheHitRate + 0.08, 0.95)
  );
  const frontierOnlyCost = estimateCostPer1k(
    params.frontierModel,
    inputTokens,
    outputTokens,
    params.cacheHitRate
  );

  let effectiveEsc = esc;
  let tieredCost = Math.round((fastCost + esc * frontierEscCost) * 100) / 100;
  let throttled = false;

  if (params.budgetCapEnabled && tieredCost > params.budgetCapUsd) {
    throttled = true;
    const headroom = Math.max(0, params.budgetCapUsd - fastCost);
    effectiveEsc = frontierEscCost > 0 ? Math.min(esc, headroom / frontierEscCost) : 0;
    tieredCost = Math.round((fastCost + effectiveEsc * frontierEscCost) * 100) / 100;
  }

  const coverage = effectiveEsc < 0.28 ? Math.min(1, effectiveEsc / 0.28) : 1;
  const gap = Math.max(0, params.frontierModel.eval_pass_rate - params.fastModel.eval_pass_rate);
  const tieredPassPct =
    Math.round((params.fastModel.eval_pass_rate + gap * (0.86 * coverage + 0.14 * effectiveEsc)) * 1000) /
    10;
  const tieredTtft =
    Math.round(
      (params.fastModel.p95_ttft_s * (1 - effectiveEsc * 0.55) +
        params.frontierModel.p95_ttft_s * (effectiveEsc * 0.55)) *
        100
    ) / 100;
  const savingsPct =
    frontierOnlyCost > 0
      ? Math.round(((frontierOnlyCost - tieredCost) / frontierOnlyCost) * 1000) / 10
      : 0;

  return {
    tieredCost,
    frontierOnlyCost,
    savingsPct,
    tieredTtft,
    frontierTtft: params.frontierModel.p95_ttft_s,
    tieredPassPct,
    frontierPassPct: Math.round(params.frontierModel.eval_pass_rate * 1000) / 10,
    effectiveEscalationPct: Math.round(effectiveEsc * 100),
    throttled,
  };
}

export function findNearestThresholdPoint(
  sweep: ClassificationMetrics[],
  threshold: number
): ClassificationMetrics {
  let best = sweep[0];
  let bestDist = Infinity;
  for (const row of sweep) {
    const dist = Math.abs(row.threshold - threshold);
    if (dist < bestDist) {
      bestDist = dist;
      best = row;
    }
  }
  return best;
}

export function formatFeatureName(raw: string): string {
  const labels: Record<string, string> = {
    age_days: "Ticket age at T-cutoff (days)",
    days_since_activity: "Days since last tracker event",
    is_unassigned: "Unassigned at cutoff",
    status_in_progress: "Status: In Progress",
    status_patch_available: "Status: Patch Available",
    status_reopened: "Status: Reopened",
    priority_rank: "Priority severity rank",
    prior_deferrals: "Prior release deferrals",
    reopen_count: "Historical reopen count",
    assignee_churn: "Assignee handoff count",
    status_transitions: "Workflow status transitions",
    has_linked_pr: "GitHub PR linked pre-cutoff",
    pr_age_days: "Stale linked-PR age (days)",
    component_count: "Cross-component footprint",
    is_feature_or_improvement: "Feature / Improvement scope",
    is_kip: "KIP consensus proposal",
    horizon_days: "Horizon window (days)",
  };
  return labels[raw] ?? raw;
}
