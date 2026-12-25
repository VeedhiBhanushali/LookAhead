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
  const [faultDrill, setFaultDrill] = useState(false);
  const activeReport = faultDrill && data.drift.fault_drill ? data.drift.fault_drill : data.drift;

  const [activeCheckId, setActiveCheckId] = useState<string>(
    activeReport.checks.find((c) => c.severity === "critical")?.id ??
      activeReport.checks[0]?.id ??
      ""
  );

  const checks = activeReport.checks;
  const activeCheck = checks.find((c) => c.id === activeCheckId) ?? checks[0];
  const criticalCount = activeReport.summary.critical;
  const warningCount = activeReport.summary.warning;
  const passCount = activeReport.summary.passed;
  const publishGate = activeReport.publish_gate;

  const schemaOk = checks.find((c) => c.id === "schema_contract")?.severity === "pass";
  const nullOk =
    checks.find((c) => c.id === "null_sla_owner_handle")?.severity !== "critical";
  const latencyOk =
    checks.find((c) => c.id === "kpi_pr_review_latency")?.severity !== "critical";

  const gateSteps: ProgressStep[] = [
    { id: "schema", label: "Validate DuckDB 9-column telemetry contract", done: schemaOk },
    { id: "nulls", label: "Check owner_handle & ticket_key null SLAs", done: nullOk },
    { id: "dora", label: "Verify component PR review latency vs 4.1.0", done: latencyOk },
    {
      id: "publish",
      label: "Release weekly leadership KPI brief",
      done: publishGate === "CLEAR",
    },
  ];

  return (
    <div className="la-stack">
      {/* Gate header */}
      <div className="la-row">
        <div>
          <div className="la-inline">
            <span style={{ fontWeight: 600, fontSize: 16, letterSpacing: "-0.02em" }}>
              DuckDB SQL Telemetry &amp; Schema Drift Guard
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
            {activeReport.dataset_label} · <span className="mono">{activeReport.current_table}</span>{" "}
            vs <span className="mono">{activeReport.baseline_table}</span> in DuckDB
          </div>
        </div>

        <Switch
          checked={faultDrill}
          onChange={(e) => {
            const next = e.target.checked;
            setFaultDrill(next);
            const nextReport = next && data.drift.fault_drill ? data.drift.fault_drill : data.drift;
            const firstCrit = nextReport.checks.find((c) => c.severity === "critical");
            if (firstCrit) setActiveCheckId(firstCrit.id);
          }}
          label="Run ETL fault-injection drill"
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
            <div className="la-kpi-foot">Additive schema columns or localized attribution drift</div>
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
              <span>Kafka Rows Validated</span>
              <Badge tone="info" size="sm">
                4.2.0 live
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker value={activeReport.rows_validated} />
            </div>
            <div className="la-kpi-foot">
              Across {activeReport.team_breakdown.length} Kafka component teams
            </div>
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
            key={faultDrill ? "fault" : "live"}
            title="Weekly Leadership Brief Publish Pipeline"
            steps={gateSteps}
          />
        </div>
      </div>

      {/* Component team breakdown chart + table */}
      <div className="la-two-col-even">
        <Card>
          <CardHeader
            title="PR Review Latency by Kafka Component"
            description="Real Kafka 4.2.0 median hours vs 4.1.0 baseline isolating team-level queues"
          />
          <CardContent>
            <div style={{ width: "100%", height: 240 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={activeReport.team_breakdown}
                  margin={{ top: 8, right: 16, left: -6, bottom: 4 }}
                >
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
                  <Bar
                    dataKey="baseline_p50_hrs"
                    name="Kafka 4.1.0 p50 (hrs)"
                    fill="#a3a3a3"
                    radius={[5, 5, 0, 0]}
                  />
                  <Bar
                    dataKey="p50_review_hrs"
                    name="Kafka 4.2.0 p50 (hrs)"
                    fill="#1d93d2"
                    radius={[5, 5, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader
            title="Component Telemetry Scorecard (Kafka 4.2.0)"
            description="Per-component review latency, deployment rework, and unassigned ticket rate"
          />
          <CardContent>
            <div className="la-table-wrap">
              <table className="la-table">
                <thead>
                  <tr>
                    <th>Component</th>
                    <th className="la-num">Tickets</th>
                    <th className="la-num">4.2 p50</th>
                    <th className="la-num">4.1 p50</th>
                    <th className="la-num">Rework</th>
                    <th className="la-num">Unassigned</th>
                  </tr>
                </thead>
                <tbody>
                  {activeReport.team_breakdown.map((row) => (
                    <tr key={row.team}>
                      <td className="mono" style={{ fontWeight: 600 }}>
                        {row.team}
                      </td>
                      <td className="la-num">{row.tickets}</td>
                      <td className="la-num">{row.p50_review_hrs.toFixed(0)}h</td>
                      <td className="la-num" style={{ color: "var(--text-muted)" }}>
                        {(row.baseline_p50_hrs ?? 0).toFixed(0)}h
                      </td>
                      <td className="la-num">{row.rework_pct.toFixed(1)}%</td>
                      <td className="la-num">
                        <Badge tone={row.null_owner_pct >= 8 ? "danger" : "success"} size="sm">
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
