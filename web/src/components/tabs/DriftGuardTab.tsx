"use client";

import { useState } from "react";
import { AlertTriangle, CheckCircle2, Database, ShieldAlert } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { CodeBlock } from "@/components/ui/code-block";
import { NumberTicker } from "@/components/ui/number-ticker";
import { ProgressTracker, type ProgressStep } from "@/components/ui/progress-tracker";
import { Switch } from "@/components/ui/switch";
import type { DashboardData, DriftCheckItem } from "@/lib/types";

interface DriftGuardTabProps {
  data: DashboardData;
}

const sevTone = (s: DriftCheckItem["severity"]) => {
  if (s === "critical") return "danger" as const;
  if (s === "warning") return "warning" as const;
  return "success" as const;
};

export function DriftGuardTab({ data }: DriftGuardTabProps) {
  const [simulateClean, setSimulateClean] = useState(false);
  const [activeCheckId, setActiveCheckId] = useState<string>(
    data.drift.checks.find((c) => c.severity === "critical")?.id ?? data.drift.checks[0]?.id ?? ""
  );

  const checks: DriftCheckItem[] = simulateClean
    ? data.drift.checks.map((c) => ({
        ...c,
        severity: "pass",
        observed: c.expected.replace("<= ", "").replace("(+/- 20%, team cap +100%)", "within SLA"),
        impact: "Baseline contract satisfied; telemetry cleared for weekly brief publication.",
      }))
    : data.drift.checks;

  const criticalCount = checks.filter((c) => c.severity === "critical").length;
  const warningCount = checks.filter((c) => c.severity === "warning").length;
  const passCount = checks.filter((c) => c.severity === "pass").length;
  const publishGate = criticalCount > 0 ? "BLOCKED" : warningCount > 0 ? "WARN" : "CLEAR";

  const activeCheck = checks.find((c) => c.id === activeCheckId) ?? checks[0];

  const gateSteps: ProgressStep[] = [
    { id: "schema", label: "Validate DuckDB telemetry column contract", done: true },
    { id: "nulls", label: "Check owner_handle & ticket_key null-rate SLAs", done: simulateClean },
    { id: "dora", label: "Verify PR review latency & 5th DORA rework bands", done: simulateClean },
    { id: "publish", label: "Publish weekly leadership release brief", done: simulateClean },
  ];

  const teamData = simulateClean
    ? data.drift.team_breakdown.map((t) => ({
        ...t,
        p50_review_hrs: Math.min(t.p50_review_hrs, 22.4),
        rework_pct: Math.min(t.rework_pct, 16.5),
        null_owner_pct: 0,
      }))
    : data.drift.team_breakdown;

  return (
    <div className="la-stack">
      {/* Gate header */}
      <div className="la-row">
        <div>
          <div className="la-inline">
            <span style={{ fontWeight: 600, fontSize: 16, letterSpacing: "-0.02em" }}>
              SQL Telemetry &amp; Schema Drift Guard
            </span>
            <Badge
              tone={publishGate === "BLOCKED" ? "danger" : publishGate === "WARN" ? "warning" : "success"}
              dot
              live={publishGate === "BLOCKED"}
              size="md"
            >
              Publish Gate: {publishGate}
            </Badge>
          </div>
          <div style={{ fontSize: 12.5, color: "var(--text-muted)", marginTop: 2 }}>
            MCP tool <span className="mono">check_kpi_drift</span> validates{" "}
            <span className="mono">{data.drift.current_table}</span> against{" "}
            <span className="mono">{data.drift.baseline_table}</span> in DuckDB before weekly briefs
            publish.
          </div>
        </div>

        <Switch
          checked={simulateClean}
          onChange={(e) => setSimulateClean(e.target.checked)}
          label="Simulate clean baseline batch"
          size="sm"
        />
      </div>

      {/* Summary KPIs */}
      <div className="la-kpi-grid">
        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Critical Failures</span>
              <Badge tone={criticalCount > 0 ? "danger" : "success"} size="sm">
                {criticalCount > 0 ? "Halts brief" : "Clear"}
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker value={criticalCount} />
            </div>
            <div className="la-kpi-foot">Blocks publication on severe data regressions</div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Warnings</span>
              <Badge tone={warningCount > 0 ? "warning" : "neutral"} size="sm">
                Advisory
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker value={warningCount} />
            </div>
            <div className="la-kpi-foot">Additive schema columns or mild metric drift</div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Checks Passed</span>
              <Badge tone="success" size="sm">
                DuckDB
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker value={passCount} />
            </div>
            <div className="la-kpi-foot">Out of {checks.length} automated SQL assertions</div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Rows Validated</span>
              <Badge tone="info" size="sm">
                Current sprint
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker value={data.drift.rows_validated} />
            </div>
            <div className="la-kpi-foot">Across 4 Kafka service teams</div>
          </div>
        </div>
      </div>

      {/* Checks + SQL diagnostic inspector */}
      <div className="la-two-col">
        <Card>
          <CardHeader
            title="Automated Data-Quality Assertions"
            description="Select any check to inspect the generated DuckDB diagnostic SQL query"
            icon={<Database size={16} />}
          />
          <CardContent>
            <div className="la-stack" style={{ gap: 10 }}>
              {checks.map((check) => (
                <button
                  key={check.id}
                  type="button"
                  className="la-prop-btn"
                  data-active={activeCheck?.id === check.id}
                  onClick={() => setActiveCheckId(check.id)}
                >
                  <div className="la-row">
                    <div className="la-inline">
                      {check.severity === "critical" ? (
                        <ShieldAlert size={14} style={{ color: "var(--danger)" }} />
                      ) : check.severity === "warning" ? (
                        <AlertTriangle size={14} style={{ color: "var(--warn)" }} />
                      ) : (
                        <CheckCircle2 size={14} style={{ color: "var(--good)" }} />
                      )}
                      <span style={{ fontWeight: 600, fontSize: 13.5 }}>{check.title}</span>
                    </div>
                    <Badge tone={sevTone(check.severity)} size="sm">
                      {check.severity}
                    </Badge>
                  </div>
                  <div className="la-row" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    <span className="mono">Observed: {check.observed}</span>
                    <span className="mono">SLA: {check.expected}</span>
                  </div>
                  <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>{check.impact}</div>
                </button>
              ))}
            </div>
          </CardContent>
        </Card>

        <div className="la-stack">
          {activeCheck && (
            <CodeBlock
              className="la-full-width"
              filename={`${activeCheck.id}.sql`}
              language="sql"
              code={activeCheck.diagnostic_sql}
              showLineNumbers
              wrap
            />
          )}

          <ProgressTracker
            className="la-full-width"
            key={simulateClean ? "clean" : "blocked"}
            title="Weekly Leadership Brief Publish Pipeline"
            steps={gateSteps}
          />
        </div>
      </div>

      {/* Team breakdown chart + table */}
      <div className="la-two-col-even">
        <Card>
          <CardHeader
            title="PR Review Latency by Service Team"
            description="Median review turnaround hours isolating localized bottlenecks"
          />
          <CardContent>
            <div style={{ width: "100%", height: 240 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={teamData} margin={{ top: 8, right: 16, left: -12, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis dataKey="team" tick={{ fontSize: 11, fill: "var(--text-muted)" }} />
                  <YAxis tick={{ fontSize: 11, fill: "var(--text-muted)" }} unit="h" />
                  <Tooltip
                    contentStyle={{
                      background: "var(--card)",
                      border: "1px solid var(--border)",
                      borderRadius: 10,
                      fontSize: 12,
                    }}
                  />
                  <Bar dataKey="p50_review_hrs" name="p50 Review (hrs)" fill="#1d93d2" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader
            title="Service-Team Telemetry Scorecard"
            description="Per-team latency, deployment rework, and owner attribution completeness"
          />
          <CardContent>
            <div className="la-table-wrap">
              <table className="la-table">
                <thead>
                  <tr>
                    <th>Service Team</th>
                    <th className="la-num">Tickets</th>
                    <th className="la-num">p50 Review</th>
                    <th className="la-num">Rework</th>
                    <th className="la-num">Null Owner</th>
                  </tr>
                </thead>
                <tbody>
                  {teamData.map((row) => (
                    <tr key={row.team}>
                      <td className="mono" style={{ fontWeight: 600 }}>
                        {row.team}
                      </td>
                      <td className="la-num">{row.tickets}</td>
                      <td className="la-num">{row.p50_review_hrs.toFixed(1)}h</td>
                      <td className="la-num">{row.rework_pct.toFixed(1)}%</td>
                      <td className="la-num">
                        <Badge tone={row.null_owner_pct > 5 ? "danger" : "success"} size="sm">
                          {row.null_owner_pct.toFixed(1)}%
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
