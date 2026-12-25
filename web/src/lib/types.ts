export interface ClassificationMetrics {
  threshold: number;
  precision: number;
  recall: number;
  fpr: number;
  f1: number;
  pr_auc: number;
  roc_auc: number;
  brier: number;
  tp: number;
  fp: number;
  fn: number;
  tn: number;
}

export interface CalibrationBin {
  bin: string;
  mean_predicted: number;
  actual_slip_rate: number;
  count: number;
}

export interface FeatureImportance {
  feature: string;
  importance: number;
}

export interface ReleaseBacktestRow {
  release: string;
  release_date: string;
  tickets: number;
  actual_slips: number;
  slip_rate: number;
  precision: number;
  recall: number;
  fpr: number;
  f1: number;
}

export interface FlaggedTicket {
  key: string;
  release: string;
  cutoff_date: string;
  summary: string;
  status_at_cutoff: string;
  assignee_at_cutoff: string;
  priority: string;
  components: string[];
  days_since_activity: number;
  age_days: number;
  prior_deferrals: number;
  has_linked_pr: boolean;
  predicted_slip_prob: number;
  actual_slipped: boolean;
  outcome: string;
}

export interface HorizonResult {
  horizon_days: number;
  train_tickets: number;
  test_tickets: number;
  train_slip_rate: number;
  test_slip_rate: number;
  primary_model: string;
  models: {
    staleness_baseline: ClassificationMetrics;
    calibrated_logistic: ClassificationMetrics;
    calibrated_gbdt: ClassificationMetrics;
  };
  f1_gain_vs_baseline_pts: number;
  threshold_sweep: ClassificationMetrics[];
  calibration_bins: CalibrationBin[];
  feature_importances: FeatureImportance[];
  per_release: ReleaseBacktestRow[];
  top_flagged_tickets: FlaggedTicket[];
}

export interface DoraReleaseRow {
  release: string;
  release_date: string;
  shipped_tickets: number;
  release_cadence_days: number;
  deployment_throughput_per_week: number;
  lead_time_p50_days: number;
  lead_time_p90_days: number;
  change_failure_rate: number;
  deployment_rework_rate: number;
  time_to_restore_p50_days: number;
  pr_review_latency_p50_days: number;
  pr_review_latency_p90_days: number;
}

export interface PricingModel {
  id: string;
  label: string;
  provider: string;
  tier: "fast" | "frontier" | "flagship";
  prompt_per_m: number;
  completion_per_m: number;
  cache_read_per_m: number;
  context_length: number;
  p95_ttft_s: number;
  eval_pass_rate: number;
  pricing_source: string;
}

export interface ParetoPoint {
  id: string;
  label: string;
  provider: string;
  tier: string;
  mode: "single_model" | "tiered_router";
  cost_per_1k: number;
  p95_ttft_s: number;
  pass_rate: number;
  savings_vs_frontier_pct?: number;
}

export interface EvalModeSummary {
  total_cases: number;
  passed: number;
  pass_rate: number;
  escalation_rate: number;
  escaped_hallucinated_links: number;
  cost_per_1k_runs_usd: number;
  p95_ttft_s: number;
  by_category: Record<string, { total: number; passed: number; pass_rate: number }>;
}

export interface EvalDiffRow {
  case_id: string;
  category: string;
  task_kind: string;
  complexity: number;
  fast_passed: boolean;
  tiered_passed: boolean;
  frontier_passed: boolean;
  tiered_escalated: boolean;
  fast_failure: string | null;
  tiered_failure: string | null;
  sample_snippet: string;
}

export interface GuardrailExample {
  case_id: string;
  category: string;
  input_preview: string;
  action: string;
  status: string;
}

export interface RunawayTraceStep {
  step: number;
  input_tokens: number;
  output_tokens: number;
  cumulative_tokens: number;
  cumulative_cost_usd: number;
  status: string;
}

export interface DriftCheckItem {
  id: string;
  category: string;
  title: string;
  severity: "pass" | "warning" | "critical";
  observed: string;
  expected: string;
  impact: string;
  diagnostic_sql: string;
}

export interface TeamBreakdownRow {
  team: string;
  tickets: number;
  p50_review_hrs: number;
  baseline_p50_hrs?: number;
  rework_pct: number;
  null_owner_pct: number;
}

export interface ToolTraceStep {
  tool: string;
  summary: string;
  duration_ms: number;
  status: "success" | "error";
  args: Record<string, unknown>;
  result_preview: Record<string, unknown>;
}

export interface PlanDiffProposal {
  id: string;
  created_at: string;
  release: string;
  ticket_key: string;
  title: string;
  risk_severity: "critical" | "high" | "medium" | "low";
  slip_probability: number;
  current_owner: string;
  proposed_owner: string;
  current_target_date: string;
  proposed_target_date: string;
  blocking_issue_ids: string[];
  source_citations: string[];
  rationale: string;
  recommended_action: string;
  model_used: string;
  estimated_cost_usd: number;
  tool_trace: ToolTraceStep[];
  guardrail_summary: {
    allowlist_passed?: boolean;
    hallucinated_links?: number;
    checked_tickets?: number;
    checked_urls?: number;
    checked_prs?: number;
    rbac_scope?: string;
  };
  status: "pending" | "approved" | "edited_approved" | "rejected";
  reviewer?: string | null;
  reviewed_at?: string | null;
  reviewer_note?: string | null;
}

export interface DashboardData {
  generated_at: string;
  backtest: {
    source: string;
    fetched_at: string;
    train_releases: string[];
    test_releases: string[];
    total_unique_issues: number;
    horizons: Record<string, HorizonResult>;
  };
  dora: {
    releases: DoraReleaseRow[];
    summary: {
      latest_release: string;
      previous_release: string;
      lead_time_p50_days: number;
      lead_time_delta_days: number;
      rework_rate: number;
      rework_delta_pp: number;
      change_failure_rate: number;
      restore_p50_days: number;
      pr_review_p50_days: number;
      throughput_per_week: number;
    };
  };
  pricing: {
    source: string;
    fetched_at: string;
    live_matched_models: number;
    models: PricingModel[];
  };
  pareto: ParetoPoint[];
  evals: {
    execution_mode: string;
    total_cases: number;
    fast_model: string;
    frontier_model: string;
    cache_hit_rate: number;
    cost_savings_vs_frontier_pct: number;
    reference_frontier_86k_cost_per_1k: number;
    summaries: {
      fast_only: EvalModeSummary;
      tiered_router: EvalModeSummary;
      frontier_only: EvalModeSummary;
    };
    regression_diffs: EvalDiffRow[];
    guardrail_examples: GuardrailExample[];
  };
  runaway_incident: {
    incident_id: string;
    trigger: string;
    uncapped: {
      steps: number;
      total_tokens: number;
      total_cost_usd: number;
      explosion_vs_normal_x: number;
      trace: RunawayTraceStep[];
    };
    guarded: {
      steps: number;
      total_tokens: number;
      total_cost_usd: number;
      trip_reason: string;
      trace: RunawayTraceStep[];
    };
    token_spend_reduction_pct: number;
    cost_reduction_pct: number;
  };
  drift: {
    engine: string;
    dataset_label: string;
    baseline_table: string;
    current_table: string;
    rows_validated: number;
    publish_gate: "BLOCKED" | "WARN" | "CLEAR";
    summary: { critical: number; warning: number; passed: number };
    checks: DriftCheckItem[];
    team_breakdown: TeamBreakdownRow[];
    fault_drill?: {
      engine: string;
      dataset_label: string;
      baseline_table: string;
      current_table: string;
      rows_validated: number;
      publish_gate: "BLOCKED" | "WARN" | "CLEAR";
      summary: { critical: number; warning: number; passed: number };
      checks: DriftCheckItem[];
      team_breakdown: TeamBreakdownRow[];
    };
  };
  approvals: {
    proposals: PlanDiffProposal[];
    audit_log: Array<{
      ts: string;
      event: string;
      proposal_id: string;
      ticket_key: string;
      actor: string;
      note?: string;
    }>;
  };
}
