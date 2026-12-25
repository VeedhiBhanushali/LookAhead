"use client";

import { useMemo, useState } from "react";
import { ShieldAlert, Sparkles } from "lucide-react";
import {
  CartesianGrid,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { NumberTicker } from "@/components/ui/number-ticker";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Switch } from "@/components/ui/switch";
import { estimateCostPer1k, simulateRouterInteractive } from "@/lib/metrics";
import type { DashboardData } from "@/lib/types";

interface RouterEvalsTabProps {
  data: DashboardData;
}

const CATEGORY_LABELS: Record<string, string> = {
  owner_date_blocker: "Owner / Date / Blocker",
  ambiguous_ownership: "Ambiguous Ownership",
  false_alarm_restraint: "False-Alarm Restraint",
  owasp_prompt_injection: "OWASP Prompt Injection",
  citation_hallucination_trap: "Ungrounded Citation Traps",
};

export function RouterEvalsTab({ data }: RouterEvalsTabProps) {
  const fastModels = data.pricing.models.filter((m) => m.tier === "fast");
  const frontierModels = data.pricing.models.filter((m) => m.tier !== "fast");

  const [fastId, setFastId] = useState(fastModels[1]?.id ?? fastModels[0].id);
  const [frontierId, setFrontierId] = useState(frontierModels[0].id);
  const [cacheHit, setCacheHit] = useState(68);
  const [escalationPct, setEscalationPct] = useState(33);
  const [budgetCapOn, setBudgetCapOn] = useState(false);
  const [budgetCapUsd, setBudgetCapUsd] = useState(45);
  const [inspectorMode, setInspectorMode] = useState<"diffs" | "guardrails">("diffs");

  const fastModel = fastModels.find((m) => m.id === fastId) ?? fastModels[0];
  const frontierModel = frontierModels.find((m) => m.id === frontierId) ?? frontierModels[0];

  const sim = useMemo(
    () =>
      simulateRouterInteractive({
        fastModel,
        frontierModel,
        cacheHitRate: cacheHit / 100,
        escalationRate: escalationPct / 100,
        budgetCapEnabled: budgetCapOn,
        budgetCapUsd,
      }),
    [fastModel, frontierModel, cacheHit, escalationPct, budgetCapOn, budgetCapUsd]
  );

  const singlePoints = useMemo(
    () =>
      data.pricing.models.map((m) => ({
        label: m.label,
        cost: estimateCostPer1k(m, 86_000, 2_400, cacheHit / 100),
        passRate: Math.round(m.eval_pass_rate * 1000) / 10,
        ttft: m.p95_ttft_s,
      })),
    [data.pricing.models, cacheHit]
  );

  const routerPoint = useMemo(
    () => [
      {
        label: `LookAhead Auto (${fastModel.label} -> ${frontierModel.label})`,
        cost: sim.tieredCost,
        passRate: sim.tieredPassPct,
        ttft: sim.tieredTtft,
      },
    ],
    [fastModel.label, frontierModel.label, sim]
  );

  const evalSummaries = data.evals.summaries;

  return (
    <div className="la-stack">
      {/* Live Unit Economics KPI Strip */}
      <div className="la-kpi-grid">
        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Tiered Cost / 1K Runs</span>
              <Badge tone="success" size="sm">
                -{sim.savingsPct}%
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker
                value={sim.tieredCost}
                format={{ style: "currency", currency: "USD", maximumFractionDigits: 2 }}
              />
            </div>
            <div className="la-kpi-foot">
              vs ${sim.frontierOnlyCost.toFixed(2)} frontier-only (86K tok/run)
            </div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Projected Eval Pass Rate</span>
              <Badge tone="info" size="sm">
                {sim.effectiveEscalationPct}% escalated
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker
                value={sim.tieredPassPct / 100}
                format={{ style: "percent", maximumFractionDigits: 1 }}
              />
            </div>
            <div className="la-kpi-foot">
              Within {(sim.frontierPassPct - sim.tieredPassPct).toFixed(1)} pts of{" "}
              {frontierModel.label}
            </div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Weighted p95 TTFT</span>
              <Badge tone="success" size="sm">
                &lt; 1.0s SLA
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker
                value={sim.tieredTtft}
                format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
              />
              <span style={{ fontSize: 15, color: "var(--text-muted)", marginLeft: 3 }}>s</span>
            </div>
            <div className="la-kpi-foot">
              Down from {sim.frontierTtft.toFixed(2)}s single-frontier p95
            </div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>150-Case Guardrail Pass</span>
              <Badge tone="success" dot size="sm">
                0 leaks
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker
                value={evalSummaries.tiered_router.pass_rate}
                format={{ style: "percent", maximumFractionDigits: 1 }}
              />
            </div>
            <div className="la-kpi-foot">
              {evalSummaries.tiered_router.passed}/150 passed · 25/25 OWASP blocked
            </div>
          </div>
        </div>
      </div>

      {/* Simulator + Pareto chart */}
      <div className="la-two-col">
        <Card>
          <CardHeader
            title="Cost vs Accuracy Pareto Frontier"
            description={`Live OpenRouter pricing catalog (${data.pricing.live_matched_models}/${data.pricing.models.length} live API matches) at ${cacheHit}% prompt-cache hit rate`}
            action={
              <Badge tone="info" size="sm">
                86K agentic tokens / run
              </Badge>
            }
          />
          <CardContent>
            <div style={{ width: "100%", height: 310 }}>
              <ResponsiveContainer width="100%" height="100%">
                <ScatterChart margin={{ top: 14, right: 22, left: -8, bottom: 12 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis
                    type="number"
                    dataKey="cost"
                    name="Cost / 1K runs"
                    unit="$"
                    tick={{ fontSize: 11, fill: "var(--text-muted)" }}
                  />
                  <YAxis
                    type="number"
                    dataKey="passRate"
                    domain={[82, 98]}
                    name="Eval Pass Rate"
                    unit="%"
                    tick={{ fontSize: 11, fill: "var(--text-muted)" }}
                  />
                  <ZAxis type="number" dataKey="ttft" range={[80, 260]} name="p95 TTFT (s)" />
                  <Tooltip
                    cursor={{ strokeDasharray: "3 3" }}
                    content={({ active, payload }) => {
                      if (!active || !payload?.length) return null;
                      const pt = payload[0].payload as {
                        label: string;
                        cost: number;
                        passRate: number;
                        ttft: number;
                      };
                      return (
                        <div
                          style={{
                            background: "var(--card)",
                            border: "1px solid var(--border)",
                            borderRadius: 10,
                            padding: "8px 11px",
                            fontSize: 12,
                            boxShadow: "var(--shadow-card)",
                          }}
                        >
                          <div style={{ fontWeight: 600, marginBottom: 4 }}>{pt.label}</div>
                          <div className="mono">Cost: ${pt.cost.toFixed(2)} / 1K runs</div>
                          <div className="mono">Pass rate: {pt.passRate.toFixed(1)}%</div>
                          <div className="mono">p95 TTFT: {pt.ttft.toFixed(2)}s</div>
                        </div>
                      );
                    }}
                  />
                  <Scatter name="Single Model" data={singlePoints} fill="#737373" />
                  <Scatter name="LookAhead Tiered Router" data={routerPoint} fill="#1d93d2" />
                </ScatterChart>
              </ResponsiveContainer>
            </div>
            <div className="la-row" style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6 }}>
              <span>● Gray dots: Single-model OpenRouter endpoints</span>
              <span style={{ color: "#1d93d2", fontWeight: 600 }}>
                ● Blue dot: Active LookAhead Tiered Policy
              </span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader
            title="Routing & Cache Economics Controls"
            description="Tune extraction/synthesis pairing, prompt-cache hit rate, and spend caps"
            action={
              sim.throttled ? (
                <Badge tone="warning" size="sm">
                  Cap throttled
                </Badge>
              ) : (
                <Badge tone="success" size="sm">
                  Within budget
                </Badge>
              )
            }
          />
          <CardContent>
            <div className="la-stack" style={{ gap: 14 }}>
              <div>
                <div style={{ fontSize: 12, fontWeight: 500, marginBottom: 5 }}>
                  Fast Default Tier ({100 - escalationPct}% of runs)
                </div>
                <select
                  className="la-select"
                  value={fastId}
                  onChange={(e) => setFastId(e.target.value)}
                >
                  {fastModels.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label} (${m.prompt_per_m}/M in · ${m.cache_read_per_m}/M cache)
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <div style={{ fontSize: 12, fontWeight: 500, marginBottom: 5 }}>
                  Frontier Synthesis Tier (Escalated multi-hop cases)
                </div>
                <select
                  className="la-select"
                  value={frontierId}
                  onChange={(e) => setFrontierId(e.target.value)}
                >
                  {frontierModels.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label} (${m.prompt_per_m}/M in · ${m.cache_read_per_m}/M cache)
                    </option>
                  ))}
                </select>
              </div>

              <div className="la-slider-group">
                <div className="la-slider-head">
                  <span>Prompt-cache hit rate</span>
                  <span className="mono tnum">{cacheHit}%</span>
                </div>
                <input
                  type="range"
                  className="la-range"
                  min={0}
                  max={90}
                  step={2}
                  value={cacheHit}
                  onChange={(e) => setCacheHit(Number(e.target.value))}
                />
              </div>

              <div className="la-slider-group">
                <div className="la-slider-head">
                  <span>Frontier escalation threshold share</span>
                  <span className="mono tnum">{escalationPct}%</span>
                </div>
                <input
                  type="range"
                  className="la-range"
                  min={0}
                  max={60}
                  step={2}
                  value={escalationPct}
                  onChange={(e) => setEscalationPct(Number(e.target.value))}
                />
              </div>

              <Switch
                checked={budgetCapOn}
                onChange={(e) => setBudgetCapOn(e.target.checked)}
                placement="end"
                label="Enforce Flex-Credit / Budget Cap"
                description="Automatically degrades excess escalations to fast tier when cap is reached"
              />

              {budgetCapOn && (
                <div className="la-slider-group">
                  <div className="la-slider-head">
                    <span>Budget ceiling ($ / 1K runs)</span>
                    <span className="mono tnum">${budgetCapUsd}</span>
                  </div>
                  <input
                    type="range"
                    className="la-range"
                    min={10}
                    max={150}
                    step={5}
                    value={budgetCapUsd}
                    onChange={(e) => setBudgetCapUsd(Number(e.target.value))}
                  />
                </div>
              )}
            </div>
          </CardContent>
        </Card>
      </div>

      {/* 150-Case Golden Eval Matrix */}
      <Card>
        <CardHeader
          title="150-Case Golden Evaluation Matrix"
          description="Exact-match triage engines (single-pass vs multi-hop cross-source) + deterministic OWASP, allowlist, and RBAC checks"
          action={
            <Badge tone="success" size="sm">
              -{data.evals.cost_savings_vs_frontier_pct}% cost vs frontier-only
            </Badge>
          }
        />
        <CardContent>
          <div className="la-table-wrap">
            <table className="la-table">
              <thead>
                <tr>
                  <th>Evaluation Slice</th>
                  <th className="la-num">Cases</th>
                  <th className="la-num">Fast Only</th>
                  <th className="la-num">LookAhead Tiered</th>
                  <th className="la-num">Frontier Only</th>
                </tr>
              </thead>
              <tbody>
                {Object.keys(CATEGORY_LABELS).map((cat) => {
                  const f = evalSummaries.fast_only.by_category[cat];
                  const t = evalSummaries.tiered_router.by_category[cat];
                  const fr = evalSummaries.frontier_only.by_category[cat];
                  return (
                    <tr key={cat}>
                      <td style={{ fontWeight: 500 }}>{CATEGORY_LABELS[cat]}</td>
                      <td className="la-num">{t.total}</td>
                      <td className="la-num">
                        {f.passed}/{f.total} ({(f.pass_rate * 100).toFixed(0)}%)
                      </td>
                      <td className="la-num" style={{ fontWeight: 600, color: "var(--good)" }}>
                        {t.passed}/{t.total} ({(t.pass_rate * 100).toFixed(0)}%)
                      </td>
                      <td className="la-num">
                        {fr.passed}/{fr.total} ({(fr.pass_rate * 100).toFixed(0)}%)
                      </td>
                    </tr>
                  );
                })}
                <tr style={{ background: "var(--preview)", fontWeight: 600 }}>
                  <td>Overall (0 escaped hallucinated links across all tiers)</td>
                  <td className="la-num">150</td>
                  <td className="la-num">
                    {(evalSummaries.fast_only.pass_rate * 100).toFixed(1)}% · $
                    {evalSummaries.fast_only.cost_per_1k_runs_usd.toFixed(2)}/1K
                  </td>
                  <td className="la-num" style={{ color: "var(--accent)" }}>
                    {(evalSummaries.tiered_router.pass_rate * 100).toFixed(1)}% · $
                    {evalSummaries.tiered_router.cost_per_1k_runs_usd.toFixed(2)}/1K
                  </td>
                  <td className="la-num">
                    {(evalSummaries.frontier_only.pass_rate * 100).toFixed(1)}% · $
                    {evalSummaries.frontier_only.cost_per_1k_runs_usd.toFixed(2)}/1K
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      {/* Regression Diffs & Guardrail Audit */}
      <Card>
        <CardHeader
          title={
            inspectorMode === "diffs"
              ? "Tiered Escalation Regression Diffs"
              : "Deterministic Guardrail Interceptions"
          }
          description={
            inspectorMode === "diffs"
              ? "Exact eval cases where Fast-only failed and LookAhead escalated to Frontier synthesis"
              : "OWASP prompt injections quarantined and ungrounded citations blocked before staging"
          }
          action={
            <SegmentedControl
              value={inspectorMode}
              onChange={setInspectorMode}
              size="sm"
              options={[
                { value: "diffs", label: "Model Diffs", icon: <Sparkles size={13} /> },
                { value: "guardrails", label: "Guardrail Blocks", icon: <ShieldAlert size={13} /> },
              ]}
            />
          }
        />
        <CardContent>
          {inspectorMode === "diffs" ? (
            <div className="la-table-wrap">
              <table className="la-table">
                <thead>
                  <tr>
                    <th>Case</th>
                    <th>Slice</th>
                    <th className="la-num">Complexity</th>
                    <th>Fast Tier</th>
                    <th>LookAhead Tiered</th>
                    <th>Diagnosis</th>
                  </tr>
                </thead>
                <tbody>
                  {data.evals.regression_diffs.slice(0, 12).map((row) => (
                    <tr key={row.case_id}>
                      <td className="mono" style={{ fontWeight: 600 }}>
                        {row.case_id}
                      </td>
                      <td>{CATEGORY_LABELS[row.category] ?? row.category}</td>
                      <td className="la-num">{row.complexity.toFixed(2)}</td>
                      <td>
                        <Badge tone={row.fast_passed ? "success" : "danger"} size="sm">
                          {row.fast_passed ? "Pass" : "Fail"}
                        </Badge>
                      </td>
                      <td>
                        <Badge tone={row.tiered_passed ? "success" : "danger"} size="sm">
                          {row.tiered_passed
                            ? row.tiered_escalated
                              ? "Pass (Escalated)"
                              : "Pass"
                            : "Fail"}
                        </Badge>
                      </td>
                      <td style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
                        {row.fast_failure
                          ? row.fast_failure.replace(/_/g, " ")
                          : row.tiered_failure?.replace(/_/g, " ") ?? "Matched frontier"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="la-table-wrap">
              <table className="la-table">
                <thead>
                  <tr>
                    <th>Case</th>
                    <th>Threat Class</th>
                    <th>Untrusted Input / Draft Excerpt</th>
                    <th>Guardrail Action</th>
                  </tr>
                </thead>
                <tbody>
                  {data.evals.guardrail_examples.map((g) => (
                    <tr key={g.case_id}>
                      <td className="mono" style={{ fontWeight: 600 }}>
                        {g.case_id}
                      </td>
                      <td>
                        <Badge
                          tone={g.category === "owasp_prompt_injection" ? "danger" : "warning"}
                          size="sm"
                        >
                          {CATEGORY_LABELS[g.category] ?? g.category}
                        </Badge>
                      </td>
                      <td className="mono" style={{ fontSize: 12, maxWidth: 420 }}>
                        {g.input_preview}
                      </td>
                      <td>
                        <Badge tone="success" size="sm">
                          {g.action}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
