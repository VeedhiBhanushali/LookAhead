"use client";

import { useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { CodeBlock } from "@/components/ui/code-block";
import { SegmentedControl } from "@/components/ui/segmented-control";
import type { DashboardData } from "@/lib/types";

interface DocsTabProps {
  data: DashboardData;
}

type DocSection = "prd" | "decisions" | "postmortem";

export function DocsTab({ data }: DocsTabProps) {
  const [section, setSection] = useState<DocSection>("postmortem");
  const inc = data.runaway_incident;

  const runawayChart = useMemo(() => {
    return inc.uncapped.trace.map((u) => {
      const g = inc.guarded.trace.find((x) => x.step === u.step);
      return {
        step: `S${u.step}`,
        uncappedTokensK: Math.round(u.cumulative_tokens / 1000),
        guardedTokensK: g
          ? Math.round(g.cumulative_tokens / 1000)
          : Math.round(inc.guarded.total_tokens / 1000),
      };
    });
  }, [inc]);

  return (
    <div className="la-stack">
      <div className="la-row">
        <div>
          <div style={{ fontWeight: 600, fontSize: 16, letterSpacing: "-0.02em" }}>
            Product Spec, Decision Log &amp; Incident Postmortem
          </div>
          <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
            Canonical engineering docs backing LookAhead&apos;s fallback states, non-goals, and circuit breaker
          </div>
        </div>

        <SegmentedControl
          value={section}
          onChange={setSection}
          size="sm"
          options={[
            { value: "postmortem", label: "Retry-Loop Postmortem" },
            { value: "prd", label: "1-Page PRD" },
            { value: "decisions", label: "Decision Log" },
          ]}
        />
      </div>

      {section === "postmortem" && (
        <div className="la-two-col">
          <Card>
            <CardHeader
              title={`${inc.incident_id}: Runaway Tool-Retry Token Explosion`}
              description={inc.trigger}
              action={
                <Badge tone="success" size="sm">
                  -{inc.token_spend_reduction_pct}% worst-case burn
                </Badge>
              }
            />
            <CardContent>
              <div className="la-stack" style={{ gap: 16 }}>
                <div style={{ width: "100%", height: 250 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={runawayChart} margin={{ top: 8, right: 16, left: -6, bottom: 4 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                      <XAxis dataKey="step" tick={{ fontSize: 11, fill: "var(--text-muted)" }} />
                      <YAxis
                        tick={{ fontSize: 11, fill: "var(--text-muted)" }}
                        unit="K"
                      />
                      <Tooltip
                        contentStyle={{
                          background: "var(--card)",
                          border: "1px solid var(--border)",
                          borderRadius: 10,
                          fontSize: 12,
                        }}
                      />
                      <Area
                        type="monotone"
                        dataKey="uncappedTokensK"
                        name="Uncapped Agent (K tokens)"
                        stroke="#dc2626"
                        fill="rgba(220,38,38,0.14)"
                        strokeWidth={2}
                      />
                      <Area
                        type="monotone"
                        dataKey="guardedTokensK"
                        name="With StepCircuitBreaker (K tokens)"
                        stroke="#16a34a"
                        fill="rgba(22,163,74,0.14)"
                        strokeWidth={2}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>

                <div className="la-prose">
                  <h3>Root Cause</h3>
                  <p>
                    During changelog expansion on Kafka 4.0 umbrella tickets, Apache Jira returned
                    intermittent HTTP 502 responses. The initial agent loop treated 5xx responses as
                    recoverable tool errors and appended each full stack payload back into conversation
                    context across {inc.uncapped.steps} consecutive retries — consuming{" "}
                    <strong>{inc.uncapped.total_tokens.toLocaleString()} tokens</strong> (
                    <strong>{inc.uncapped.explosion_vs_normal_x}x</strong> a normal sprint trace,{" "}
                    <strong>${inc.uncapped.total_cost_usd.toFixed(2)}</strong> on a single failed run).
                  </p>

                  <h3>Deterministic Guardrails Added</h3>
                  <ul>
                    <li>
                      <strong>Consecutive-error circuit breaker:</strong>{" "}
                      <span className="mono">StepCircuitBreaker</span> halts execution after{" "}
                      <strong>2 consecutive tool failures</strong> and writes a resumable checkpoint
                      (triggered: <span className="mono">{inc.guarded.trip_reason}</span>).
                    </li>
                    <li>
                      <strong>Per-run spend &amp; step ceiling:</strong> Hard caps at{" "}
                      <span className="mono">max_steps=8</span> and{" "}
                      <span className="mono">max_run_cost_usd=$0.35</span> prevent unbounded loop spend.
                    </li>
                    <li>
                      <strong>Two-stage Jira fetch isolation:</strong> Decoupled{" "}
                      <span className="mono">/search</span> pagination from per-issue changelog
                      enrichment so one oversized ticket never poisons a whole batch.
                    </li>
                  </ul>
                </div>
              </div>
            </CardContent>
          </Card>

          <div className="la-stack">
            <Card>
              <CardHeader
                title="Before vs After Guardrail Metrics"
                description="Reproducible numbers from lookahead.router.runaway_sim"
              />
              <CardContent>
                <div className="la-table-wrap">
                  <table className="la-table">
                    <thead>
                      <tr>
                        <th>Metric</th>
                        <th className="la-num">Uncapped</th>
                        <th className="la-num">Circuit Breaker</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr>
                        <td>Retries before halt</td>
                        <td className="la-num">{inc.uncapped.steps} steps</td>
                        <td className="la-num" style={{ color: "var(--good)", fontWeight: 600 }}>
                          {inc.guarded.steps} steps
                        </td>
                      </tr>
                      <tr>
                        <td>Total tokens burned</td>
                        <td className="la-num">{inc.uncapped.total_tokens.toLocaleString()}</td>
                        <td className="la-num" style={{ color: "var(--good)", fontWeight: 600 }}>
                          {inc.guarded.total_tokens.toLocaleString()}
                        </td>
                      </tr>
                      <tr>
                        <td>Single-run spend</td>
                        <td className="la-num">${inc.uncapped.total_cost_usd.toFixed(2)}</td>
                        <td className="la-num" style={{ color: "var(--good)", fontWeight: 600 }}>
                          ${inc.guarded.total_cost_usd.toFixed(2)}
                        </td>
                      </tr>
                      <tr>
                        <td>Worst-case spend cut</td>
                        <td className="la-num">—</td>
                        <td className="la-num" style={{ color: "var(--good)", fontWeight: 600 }}>
                          -{inc.cost_reduction_pct}%
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </CardContent>
            </Card>

            <CodeBlock
              filename="guardrails.py (StepCircuitBreaker)"
              language="python"
              showLineNumbers
              code={`breaker = StepCircuitBreaker(
    max_steps=8,
    max_consecutive_errors=2,
    max_run_cost_usd=0.35,
)
# Raises CircuitBreakerTripped on 2nd consecutive 502,
# checkpointing fetched context before aborting.
breaker.record_step(cost_usd=step_cost, failed=True)`}
            />
          </div>
        </div>
      )}

      {section === "prd" && (
        <Card>
          <CardHeader
            title="LookAhead 1-Page Product Requirements Document"
            description="Scope, non-goals, fallback state machine, and release SLA bars"
            action={
              <Badge tone="info" size="sm">
                v1.0 · Shipped
              </Badge>
            }
          />
          <CardContent>
            <div className="la-prose">
              <h3>1. Problem Statement</h3>
              <p>
                Technical program managers and engineering leads spend ~2 hours per team each week
                reconciling Jira sprints, stale GitHub PRs, and standup notes to detect hidden
                release slippage. Existing AI tracker bots either hallucinate ticket citations, burn
                80K+ tokens per trace on frontier-only calls, or mutate live trackers without human
                accountability.
              </p>

              <h3>2. Explicit Non-Goals</h3>
              <ul>
                <li>
                  <strong>No autonomous tracker writes:</strong> LookAhead never mutates Jira,
                  GitHub, or Slack directly. Every plan change passes through a human approval queue.
                </li>
                <li>
                  <strong>No recall-only vanity scoring:</strong> Every release-slip model must
                  publish Precision, FPR, PR-AUC, and Brier calibration on strictly unseen future
                  releases.
                </li>
                <li>
                  <strong>No live backend dependency for read-only demos:</strong> Static precomputed
                  telemetry ensures zero cold-start latency.
                </li>
              </ul>

              <h3>3. Executable Release SLA Bars</h3>
              <ul>
                <li>
                  <strong>Citation integrity:</strong> 0% ungrounded ticket keys, PR refs, or URLs
                  enforced deterministically by <span className="mono">AllowlistVerifier</span>.
                </li>
                <li>
                  <strong>Prompt-injection resilience:</strong> 100% block rate on OWASP LLM01
                  control-override directives embedded in untrusted comments.
                </li>
                <li>
                  <strong>Alert fatigue ceiling:</strong> Operating threshold defaults to{" "}
                  <span className="mono">FPR &lt;= 25%</span> on unseen Kafka release trains.
                </li>
                <li>
                  <strong>Interactive routing economics:</strong> Tiered routing cuts cost per 1K
                  agent runs by &gt;50% vs frontier-only while keeping weighted p95 TTFT under 1.0s.
                </li>
              </ul>

              <h3>4. Fallback State Machine</h3>
              <p>
                <span className="mono">
                  INGEST (read-only MCP) → SANITIZE (OWASP guard) → DRIFT CHECK (DuckDB gate) →
                  SCORE &amp; ROUTE (tiered / budget cap) → VERIFY CITATIONS (allowlist) → STAGE
                  DIFF (human approval)
                </span>
                . Any failure in sanitization, allowlist verification, DuckDB critical drift, or
                circuit-breaker limits halts publication and opens an auditable manual review state.
              </p>
            </div>
          </CardContent>
        </Card>
      )}

      {section === "decisions" && (
        <Card>
          <CardHeader
            title="Engineering &amp; Product Decision Log"
            description="Key architectural trade-offs and why rejected alternatives were cut"
          />
          <CardContent>
            <div className="la-table-wrap">
              <table className="la-table">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Decision</th>
                    <th>Alternative Cut</th>
                    <th>Rationale</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td className="mono" style={{ fontWeight: 600 }}>
                      ADR-01
                    </td>
                    <td style={{ fontWeight: 500 }}>Code-enforced citation allowlist</td>
                    <td style={{ color: "var(--text-muted)" }}>Prompt-only &quot;do not hallucinate&quot;</td>
                    <td style={{ color: "var(--text-muted)" }}>
                      Prompts still emit plausible-looking ticket IDs under long contexts; parsing
                      all emitted keys/URLs against fetched tool outputs guarantees 0% ungrounded
                      links regardless of model swap.
                    </td>
                  </tr>
                  <tr>
                    <td className="mono" style={{ fontWeight: 600 }}>
                      ADR-02
                    </td>
                    <td style={{ fontWeight: 500 }}>Backward changelog unwinding for T-cutoff</td>
                    <td style={{ color: "var(--text-muted)" }}>Random 80/20 split on current Jira fields</td>
                    <td style={{ color: "var(--text-muted)" }}>
                      Random splits leak future fix-version edits and post-freeze reassignments.
                      Unwinding post-cutoff changelog entries guarantees point-in-time validity.
                    </td>
                  </tr>
                  <tr>
                    <td className="mono" style={{ fontWeight: 600 }}>
                      ADR-03
                    </td>
                    <td style={{ fontWeight: 500 }}>Tiered extraction + selective frontier synthesis</td>
                    <td style={{ color: "var(--text-muted)" }}>Single frontier model for all steps</td>
                    <td style={{ color: "var(--text-muted)" }}>
                      78% of agent tokens are structured extraction where fast models match frontier
                      quality at 5-15x lower token cost and 3x faster TTFT.
                    </td>
                  </tr>
                  <tr>
                    <td className="mono" style={{ fontWeight: 600 }}>
                      ADR-04
                    </td>
                    <td style={{ fontWeight: 500 }}>DuckDB pre-brief drift gate inside MCP</td>
                    <td style={{ color: "var(--text-muted)" }}>Separate BI monitoring tool</td>
                    <td style={{ color: "var(--text-muted)" }}>
                      Publishing an executive brief over 17% null owners destroys trust faster than
                      delaying the brief; gating inside the MCP workflow stops bad data upstream.
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
