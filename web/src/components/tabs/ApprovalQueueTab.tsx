"use client";

import { useMemo, useState } from "react";
import {
  ArrowRight,
  Check,
  Database,
  ExternalLink,
  GitPullRequest,
  Lock,
  RotateCcw,
  ShieldCheck,
  Terminal,
  X,
} from "lucide-react";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card";
import { ChangeSummary, type MetricChange } from "@/components/ui/change-summary";
import { DecisionInbox, type Decision } from "@/components/ui/decision-inbox";
import { NumberTicker } from "@/components/ui/number-ticker";
import { Separator } from "@/components/ui/separator";
import { SmartRecommendation, type Recommendation } from "@/components/ui/smart-recommendation";
import { ToolCallCard, ToolCallGroup } from "@/components/ui/tool-call-card";
import type { DashboardData, PlanDiffProposal } from "@/lib/types";

interface ApprovalQueueTabProps {
  data: DashboardData;
  proposals: PlanDiffProposal[];
  onDecide: (id: string, status: "approved" | "edited_approved" | "rejected", note?: string) => void;
  onResetQueue: () => void;
}

const severityTone = (sev: PlanDiffProposal["risk_severity"]) => {
  if (sev === "critical") return "danger" as const;
  if (sev === "high") return "warning" as const;
  if (sev === "medium") return "info" as const;
  return "neutral" as const;
};

const statusTone = (status: PlanDiffProposal["status"]) => {
  if (status === "approved" || status === "edited_approved") return "success" as const;
  if (status === "rejected") return "danger" as const;
  return "warning" as const;
};

const toolIcon = (tool: string) => {
  if (tool.includes("github")) return <GitPullRequest size={14} />;
  if (tool.includes("drift")) return <Database size={14} />;
  if (tool.includes("propose")) return <ShieldCheck size={14} />;
  return <Terminal size={14} />;
};

export function ApprovalQueueTab({
  data,
  proposals,
  onDecide,
  onResetQueue,
}: ApprovalQueueTabProps) {
  const [selectedId, setSelectedId] = useState<string>(proposals[0]?.id ?? "");
  const [editDate, setEditDate] = useState<string>("");
  const [decisionLog, setDecisionLog] = useState<
    Array<{ ts: string; id: string; ticket: string; status: string; actor: string }>
  >(() =>
    data.approvals.audit_log.slice(0, 6).map((row) => ({
      ts: row.ts.slice(11, 19) || "09:00:00",
      id: row.proposal_id,
      ticket: row.ticket_key,
      status: row.event,
      actor: row.actor,
    }))
  );

  const selected = proposals.find((p) => p.id === selectedId) ?? proposals[0];
  const pendingCount = proposals.filter((p) => p.status === "pending").length;
  const approvedCount = proposals.filter(
    (p) => p.status === "approved" || p.status === "edited_approved"
  ).length;

  const inboxDecisions: Decision[] = useMemo(
    () =>
      proposals.slice(0, 3).map((p, idx) => ({
        id: p.id,
        title: `${p.ticket_key} · ${p.title.slice(0, 70)}${p.title.length > 70 ? "…" : ""}`,
        detail: `${Math.round(p.slip_probability * 100)}% slip risk · ${p.current_owner} → ${p.proposed_owner} · Target ${p.proposed_target_date}`,
        primary: "Approve diff",
        secondary: "Reject",
        collapsed: idx > 0,
      })),
    [proposals]
  );

  const doraChanges: MetricChange[] = useMemo(() => {
    const s = data.dora.summary;
    return [
      {
        label: "Deployment rework rate",
        change: `${(s.rework_rate * 100).toFixed(1)}% (${s.rework_delta_pp >= 0 ? "+" : ""}${s.rework_delta_pp} pp vs ${s.previous_release})`,
        tone: s.rework_delta_pp > 3 ? "bad" : "good",
        direction: s.rework_delta_pp >= 0 ? "up" : "down",
      },
      {
        label: "Lead time p50",
        change: `${s.lead_time_p50_days}d (${s.lead_time_delta_days >= 0 ? "+" : ""}${s.lead_time_delta_days}d)`,
        tone: s.lead_time_delta_days > 4 ? "bad" : "good",
        direction: s.lead_time_delta_days >= 0 ? "up" : "down",
      },
      {
        label: "PR review latency p50",
        change: `${s.pr_review_p50_days}d median across merged PRs`,
        tone: s.pr_review_p50_days > 14 ? "bad" : "neutral",
      },
      {
        label: "Change failure rate",
        change: `${(s.change_failure_rate * 100).toFixed(1)}% reopened regressions`,
        tone: s.change_failure_rate < 0.08 ? "good" : "bad",
        direction: "down",
      },
      {
        label: "Release throughput",
        change: `${s.throughput_per_week} tickets / week (${s.latest_release})`,
        tone: "good",
        direction: "up",
      },
    ];
  }, [data.dora.summary]);

  const recommendations: Recommendation[] = useMemo(
    () => [
      {
        id: "rec-split-review",
        label: "Reassign stale PRs",
        reason:
          "3 critical-path tickets have waited >25d without reviewer activity; rotating backup committers recovers 11d of freeze slack.",
        signal: 3,
      },
      {
        id: "rec-hold-brief",
        label: "Hold KPI publish gate",
        reason:
          "DuckDB flagged 16.7% null owner_handle rows in connect-workers; repair ETL projection before broadcasting weekly brief.",
        signal: 3,
      },
      {
        id: "rec-defer-noncritical",
        label: "Defer P2 scope early",
        reason:
          "Moving 4 low-priority stalled items to the next minor train trims release rework risk by ~18%.",
        signal: 2,
      },
    ],
    []
  );

  const handleAction = (
    proposal: PlanDiffProposal,
    status: "approved" | "edited_approved" | "rejected",
    note?: string
  ) => {
    onDecide(proposal.id, status, note);
    const now = new Date().toTimeString().slice(0, 8);
    setDecisionLog((prev) => [
      {
        ts: now,
        id: proposal.id,
        ticket: proposal.ticket_key,
        status,
        actor: "veedhi (human_approver)",
      },
      ...prev.slice(0, 9),
    ]);
  };

  const pilot = data.approvals.pilot_benchmark;

  return (
    <div className="la-stack">
      {/* KPI strip */}
      <div className="la-kpi-grid">
        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Pending Human Diffs</span>
              <Badge tone={pendingCount > 0 ? "warning" : "success"} dot size="sm">
                {pendingCount > 0 ? "Needs review" : "All cleared"}
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker value={pendingCount} />
            </div>
            <div className="la-kpi-foot">
              {approvedCount} approved · read-only MCP enforced
            </div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Hallucinated Citations</span>
              <Badge tone="success" size="sm">
                Allowlist
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker value={0} />
            </div>
            <div className="la-kpi-foot">
              100% ticket keys &amp; PR URLs verified in tool output
            </div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Pilot Draft Acceptance</span>
              <Badge tone="info" size="sm">
                {pilot.teams_piloted} teams
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker
                value={pilot.approval_rate_pct / 100}
                format={{ style: "percent", maximumFractionDigits: 1 }}
              />
            </div>
            <div className="la-kpi-foot">
              {pilot.approved_unedited} untouched · {pilot.edited_then_approved} edited ·{" "}
              {pilot.rejected} rejected
            </div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Weekly Status Prep</span>
              <Badge tone="success" size="sm">
                -{pilot.time_saved_pct}%
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker value={pilot.assisted_prep_minutes} />
              <span style={{ fontSize: 15, fontWeight: 500, color: "var(--text-muted)", marginLeft: 4 }}>
                min
              </span>
            </div>
            <div className="la-kpi-foot">
              Down from {pilot.manual_prep_minutes} min manual stitching
            </div>
          </div>
        </div>
      </div>

      {/* Main workspace split */}
      <div className="la-two-col">
        <div className="la-stack">
          {/* Quick AffectUI Decision Inbox */}
          <DecisionInbox
            className="la-full-width"
            decisions={inboxDecisions}
            onDecide={(d, answer) => {
              const found = proposals.find((p) => p.id === d.id);
              if (found) {
                handleAction(found, answer === "primary" ? "approved" : "rejected");
              }
            }}
          />

          {/* Staged Proposals Selector + Full Diff & Tool-Call Inspector */}
          <Card>
            <CardHeader
              title="Staged Tracker Diff Inspector"
              description="Agent drafts structured updates only. Nothing writes to Jira, GitHub, or Slack without human sign-off."
              action={
                <Button
                  variant="ghost"
                  size="sm"
                  icon={<RotateCcw size={13} />}
                  onClick={onResetQueue}
                >
                  Reset queue
                </Button>
              }
            />
            <CardContent>
              <div className="la-stack" style={{ gap: 14 }}>
                {/* Selector pills */}
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fill, minmax(210px, 1fr))",
                    gap: 8,
                  }}
                >
                  {proposals.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      className="la-prop-btn"
                      data-active={selected?.id === p.id}
                      onClick={() => {
                        setSelectedId(p.id);
                        setEditDate(p.proposed_target_date);
                      }}
                    >
                      <div className="la-row">
                        <span className="mono" style={{ fontWeight: 600, fontSize: 12.5 }}>
                          {p.ticket_key}
                        </span>
                        <Badge tone={statusTone(p.status)} size="sm">
                          {p.status.replace("_", " ")}
                        </Badge>
                      </div>
                      <div
                        style={{
                          fontSize: 12,
                          color: "var(--text-muted)",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {p.title}
                      </div>
                      <div className="la-row" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                        <Badge tone={severityTone(p.risk_severity)} size="sm">
                          {p.risk_severity}
                        </Badge>
                        <span className="mono tnum">
                          {Math.round(p.slip_probability * 100)}% slip
                        </span>
                      </div>
                    </button>
                  ))}
                </div>

                {selected && (
                  <>
                    <Separator />
                    <div className="la-row">
                      <div className="la-inline">
                        <span className="mono" style={{ fontWeight: 600, fontSize: 15 }}>
                          {selected.ticket_key}
                        </span>
                        <Badge tone={severityTone(selected.risk_severity)} size="md">
                          {selected.risk_severity} · {Math.round(selected.slip_probability * 100)}% slip risk
                        </Badge>
                        <Badge tone="neutral" size="sm">
                          Kafka {selected.release}
                        </Badge>
                      </div>
                      <Badge tone="purple" size="sm">
                        {selected.model_used.split("/")[1]} · ${selected.estimated_cost_usd.toFixed(3)}
                      </Badge>
                    </div>

                    <div style={{ fontWeight: 500, fontSize: 14 }}>{selected.title}</div>
                    <p style={{ margin: 0, color: "var(--text-muted)", fontSize: 13 }}>
                      {selected.rationale}
                    </p>

                    {/* Structured Before -> After Diff */}
                    <div className="la-diff-grid">
                      <div className="la-diff-cell">
                        <span className="la-diff-k">Owner DRI</span>
                        <div className="la-diff-v">
                          <span className="la-old">{selected.current_owner}</span>
                          <ArrowRight size={13} />
                          <Avatar name={selected.proposed_owner} size={20} />
                          <span className="la-new">{selected.proposed_owner}</span>
                        </div>
                      </div>

                      <div className="la-diff-cell">
                        <span className="la-diff-k">Freeze Checkpoint</span>
                        <div className="la-diff-v mono">
                          <span className="la-old">{selected.current_target_date}</span>
                          <ArrowRight size={13} />
                          <span className="la-new">
                            {editDate || selected.proposed_target_date}
                          </span>
                        </div>
                      </div>

                      <div className="la-diff-cell">
                        <span className="la-diff-k">Blocking Dependencies</span>
                        <div className="la-diff-v mono">
                          {selected.blocking_issue_ids.map((b) => (
                            <Badge key={b} tone="warning" size="sm">
                              {b}
                            </Badge>
                          ))}
                        </div>
                      </div>

                      <div className="la-diff-cell">
                        <span className="la-diff-k">Guardrail Verification</span>
                        <div className="la-diff-v">
                          <Badge tone="success" dot size="sm">
                            0 ungrounded links
                          </Badge>
                          <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                            RBAC: read-only + stage
                          </span>
                        </div>
                      </div>
                    </div>

                    {/* Grounded citations */}
                    <div className="la-inline">
                      <span style={{ fontSize: 12, color: "var(--text-muted)", fontWeight: 500 }}>
                        Verified sources:
                      </span>
                      {selected.source_citations.map((url) => {
                        const label = url.split("/").slice(-2).join("/");
                        return (
                          <a
                            key={url}
                            href={url}
                            target="_blank"
                            rel="noreferrer"
                            className="la-citation-pill"
                          >
                            <span>{label}</span>
                            <ExternalLink size={11} />
                          </a>
                        );
                      })}
                    </div>

                    {/* Official AffectUI ToolCallGroup + ToolCallCards */}
                    <ToolCallGroup
                      label={`MCP trace · ${selected.tool_trace.length} scoped tools`}
                      defaultOpen
                    >
                      {selected.tool_trace.map((step, i) => (
                        <ToolCallCard
                          key={`${selected.id}-${step.tool}-${i}`}
                          name={step.tool}
                          summary={step.summary}
                          icon={toolIcon(step.tool)}
                          status={step.status}
                          duration={step.duration_ms}
                          args={step.args}
                          result={step.result_preview}
                        />
                      ))}
                    </ToolCallGroup>
                  </>
                )}
              </div>
            </CardContent>
            {selected && (
              <CardFooter>
                <div className="la-row" style={{ width: "100%" }}>
                  <div className="la-inline">
                    <Lock size={13} style={{ color: "var(--text-muted)" }} />
                    <input
                      type="date"
                      className="la-input mono"
                      value={editDate || selected.proposed_target_date}
                      onChange={(e) => setEditDate(e.target.value)}
                      aria-label="Edit target checkpoint date"
                      style={{ padding: "5px 9px", fontSize: 12 }}
                    />
                  </div>
                  <div className="la-inline">
                    <Button
                      variant="secondary"
                      size="sm"
                      icon={<X size={13} />}
                      disabled={selected.status === "rejected"}
                      onClick={() => handleAction(selected, "rejected", "Dismissed in review")}
                    >
                      Reject
                    </Button>
                    <Button
                      variant="primary"
                      size="sm"
                      icon={<Check size={13} />}
                      disabled={selected.status === "approved"}
                      onClick={() =>
                        handleAction(
                          selected,
                          editDate && editDate !== selected.proposed_target_date
                            ? "edited_approved"
                            : "approved",
                          "Signed off by program lead"
                        )
                      }
                    >
                      {editDate && editDate !== selected.proposed_target_date
                        ? "Approve with Date Edit"
                        : "Approve & Publish"}
                    </Button>
                  </div>
                </div>
              </CardFooter>
            )}
          </Card>
        </div>

        {/* Right sidebar */}
        <div className="la-stack">
          <ChangeSummary
            className="la-full-width"
            title="5-Metric DORA Release Health"
            period={`Kafka ${data.dora.summary.latest_release}`}
            changes={doraChanges}
          />

          <SmartRecommendation
            className="la-full-width"
            title="Critical-Path Mitigation"
            options={recommendations}
          />

          <Card>
            <CardHeader
              title="Approval Audit Log"
              description="Immutable record of staged diffs and human sign-offs"
              action={
                <Badge tone="neutral" size="sm">
                  {decisionLog.length} events
                </Badge>
              }
            />
            <CardContent>
              <div className="la-table-wrap">
                <table className="la-table">
                  <thead>
                    <tr>
                      <th>Time</th>
                      <th>Ticket</th>
                      <th>Event</th>
                      <th>Principal</th>
                    </tr>
                  </thead>
                  <tbody>
                    {decisionLog.map((ev, idx) => (
                      <tr key={`${ev.id}-${ev.status}-${idx}`}>
                        <td className="mono" style={{ color: "var(--text-muted)", fontSize: 12 }}>
                          {ev.ts}
                        </td>
                        <td className="mono" style={{ fontWeight: 600 }}>
                          {ev.ticket}
                        </td>
                        <td>
                          <Badge
                            tone={
                              ev.status.includes("approved")
                                ? "success"
                                : ev.status === "rejected"
                                  ? "danger"
                                  : "neutral"
                            }
                            size="sm"
                          >
                            {ev.status.replace("_", " ")}
                          </Badge>
                        </td>
                        <td style={{ fontSize: 12, color: "var(--text-muted)" }}>{ev.actor}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
