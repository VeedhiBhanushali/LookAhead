"use client";

import { useMemo, useState } from "react";
import { ExternalLink, Search, SlidersHorizontal } from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { NumberTicker } from "@/components/ui/number-ticker";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { findNearestThresholdPoint, formatFeatureName } from "@/lib/metrics";
import type { DashboardData } from "@/lib/types";

interface BacktestTabProps {
  data: DashboardData;
}

export function BacktestTab({ data }: BacktestTabProps) {
  const availableHorizons = Object.keys(data.backtest.horizons);
  const [horizonKey, setHorizonKey] = useState<string>(
    availableHorizons.includes("T-90d") ? "T-90d" : availableHorizons[0]
  );

  const horizon = data.backtest.horizons[horizonKey];
  const defaultThresh =
    horizon.primary_model === "calibrated_gbdt"
      ? horizon.models.calibrated_gbdt.threshold
      : horizon.models.calibrated_logistic.threshold;

  const [threshold, setThreshold] = useState<number>(defaultThresh);
  const [ticketSearch, setTicketSearch] = useState("");
  const [outcomeFilter, setOutcomeFilter] = useState<"all" | "slipped" | "on_time">("all");

  const activePoint = useMemo(
    () => findNearestThresholdPoint(horizon.threshold_sweep, threshold),
    [horizon.threshold_sweep, threshold]
  );

  const sweepChartData = useMemo(
    () =>
      horizon.threshold_sweep.map((pt) => ({
        threshold: pt.threshold,
        precision: Math.round(pt.precision * 1000) / 10,
        recall: Math.round(pt.recall * 1000) / 10,
        fpr: Math.round(pt.fpr * 1000) / 10,
        f1: Math.round(pt.f1 * 1000) / 10,
      })),
    [horizon.threshold_sweep]
  );

  const calibrationData = useMemo(
    () =>
      horizon.calibration_bins.map((b) => ({
        bin: b.bin,
        predicted: Math.round(b.mean_predicted * 1000) / 10,
        actual: Math.round(b.actual_slip_rate * 1000) / 10,
        perfect: Math.round(b.mean_predicted * 1000) / 10,
        count: b.count,
      })),
    [horizon.calibration_bins]
  );

  const maxImp = Math.max(
    ...horizon.feature_importances.map((f) => Math.abs(f.importance)),
    0.001
  );

  const filteredTickets = useMemo(() => {
    const q = ticketSearch.trim().toLowerCase();
    return horizon.top_flagged_tickets.filter((t) => {
      if (outcomeFilter === "slipped" && !t.actual_slipped) return false;
      if (outcomeFilter === "on_time" && t.actual_slipped) return false;
      if (!q) return true;
      return (
        t.key.toLowerCase().includes(q) ||
        t.summary.toLowerCase().includes(q) ||
        t.release.toLowerCase().includes(q) ||
        t.components.some((c) => c.toLowerCase().includes(q))
      );
    });
  }, [horizon.top_flagged_tickets, ticketSearch, outcomeFilter]);

  const modelRows = [
    {
      name: "Staleness Rule Baseline (open >= 30d, no PR)",
      m: horizon.models.staleness_baseline,
      primary: false,
    },
    {
      name: "Calibrated Logistic Regression",
      m: horizon.models.calibrated_logistic,
      primary: horizon.primary_model === "calibrated_logistic",
    },
    {
      name: "LookAhead Calibrated GBDT",
      m: horizon.models.calibrated_gbdt,
      primary: horizon.primary_model === "calibrated_gbdt",
    },
  ];

  return (
    <div className="la-stack">
      {/* Control header */}
      <div className="la-row">
        <div>
          <div style={{ fontWeight: 600, fontSize: 16, letterSpacing: "-0.02em" }}>
            Apache Kafka Temporal Release-Slip Backtest
          </div>
          <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
            Train: {data.backtest.train_releases.join(", ")} ({horizon.train_tickets} tickets) ·
            Strict unseen holdout: {data.backtest.test_releases.join(", ")} ({horizon.test_tickets}{" "}
            tickets, {(horizon.test_slip_rate * 100).toFixed(1)}% base slip rate)
          </div>
        </div>

        <SegmentedControl
          value={horizonKey}
          onChange={(next) => {
            setHorizonKey(next);
            const h = data.backtest.horizons[next];
            const nextDefault =
              h.primary_model === "calibrated_gbdt"
                ? h.models.calibrated_gbdt.threshold
                : h.models.calibrated_logistic.threshold;
            setThreshold(nextDefault);
          }}
          options={availableHorizons.map((h) => ({
            value: h,
            label: `${h} pre-freeze`,
          }))}
          size="sm"
        />
      </div>

      {/* Interactive KPI strip reflecting slider threshold */}
      <div className="la-kpi-grid">
        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Recall @ τ={activePoint.threshold.toFixed(2)}</span>
              <Badge tone="info" size="sm">
                TP={activePoint.tp}
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker
                value={activePoint.recall}
                format={{ style: "percent", maximumFractionDigits: 1 }}
              />
            </div>
            <div className="la-kpi-foot">True slips caught {horizon.horizon_days}d early</div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>Precision</span>
              <Badge tone="success" size="sm">
                F1 {(activePoint.f1 * 100).toFixed(1)}%
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker
                value={activePoint.precision}
                format={{ style: "percent", maximumFractionDigits: 1 }}
              />
            </div>
            <div className="la-kpi-foot">
              +{horizon.f1_gain_vs_baseline_pts} pts F1 vs staleness rule
            </div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>False-Positive Rate</span>
              <Badge tone={activePoint.fpr <= 0.25 ? "success" : "warning"} size="sm">
                FP={activePoint.fp}
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker
                value={activePoint.fpr}
                format={{ style: "percent", maximumFractionDigits: 1 }}
              />
            </div>
            <div className="la-kpi-foot">
              {activePoint.fpr <= 0.25
                ? "Within <= 25% alert-fatigue SLA"
                : "Slide τ right to tighten FPR <= 25%"}
            </div>
          </div>
        </div>

        <div className="la-kpi-tile">
          <div className="la-kpi-inner">
            <div className="la-kpi-label">
              <span>PR-AUC / Brier</span>
              <Badge tone="neutral" size="sm">
                ROC {(activePoint.roc_auc * 100).toFixed(1)}%
              </Badge>
            </div>
            <div className="la-kpi-value">
              <NumberTicker
                value={activePoint.pr_auc}
                format={{ minimumFractionDigits: 3, maximumFractionDigits: 3 }}
              />
            </div>
            <div className="la-kpi-foot">
              Brier calibration: {activePoint.brier.toFixed(3)} (lower is sharper)
            </div>
          </div>
        </div>
      </div>

      {/* Threshold Slider + Confusion Matrix + Operating Curve */}
      <div className="la-two-col">
        <Card>
          <CardHeader
            title="Precision, Recall & FPR Trade-off Curve"
            description="Drag the operating threshold to balance early recall against alert fatigue on unseen Kafka releases"
            action={
              <Badge tone="info" size="sm">
                τ = {activePoint.threshold.toFixed(2)}
              </Badge>
            }
          />
          <CardContent>
            <div className="la-stack" style={{ gap: 14 }}>
              <div className="la-slider-group">
                <div className="la-slider-head">
                  <span className="la-inline">
                    <SlidersHorizontal size={13} />
                    Operating risk threshold (τ)
                  </span>
                  <span className="mono tnum">
                    τ = {threshold.toFixed(2)} · Flagged: {activePoint.tp + activePoint.fp} /{" "}
                    {horizon.test_tickets} tickets
                  </span>
                </div>
                <input
                  type="range"
                  className="la-range"
                  min={0.15}
                  max={0.85}
                  step={0.02}
                  value={threshold}
                  onChange={(e) => setThreshold(Number(e.target.value))}
                />
              </div>

              <div style={{ width: "100%", height: 270 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={sweepChartData} margin={{ top: 8, right: 16, left: -12, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                    <XAxis
                      dataKey="threshold"
                      tick={{ fontSize: 11, fill: "var(--text-muted)" }}
                      tickFormatter={(v) => Number(v).toFixed(2)}
                    />
                    <YAxis
                      domain={[0, 100]}
                      tick={{ fontSize: 11, fill: "var(--text-muted)" }}
                      tickFormatter={(v) => `${v}%`}
                    />
                    <Tooltip
                      contentStyle={{
                        background: "var(--card)",
                        border: "1px solid var(--border)",
                        borderRadius: 10,
                        fontSize: 12,
                      }}
                    />
                    <ReferenceLine
                      x={activePoint.threshold}
                      stroke="var(--text)"
                      strokeDasharray="4 4"
                    />
                    <Line type="monotone" dataKey="recall" name="Recall (%)" stroke="#1d93d2" strokeWidth={2.2} dot={false} />
                    <Line type="monotone" dataKey="precision" name="Precision (%)" stroke="#16a34a" strokeWidth={2.2} dot={false} />
                    <Line type="monotone" dataKey="f1" name="F1 (%)" stroke="#7c3aed" strokeWidth={2} dot={false} />
                    <Line type="monotone" dataKey="fpr" name="FPR (%)" stroke="#dc2626" strokeWidth={1.8} strokeDasharray="4 3" dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>

              <div className="la-legend">
                <span className="la-legend-item">
                  <span className="la-legend-swatch" style={{ background: "#1d93d2" }} />
                  Recall
                </span>
                <span className="la-legend-item">
                  <span className="la-legend-swatch" style={{ background: "#16a34a" }} />
                  Precision
                </span>
                <span className="la-legend-item">
                  <span className="la-legend-swatch" style={{ background: "#7c3aed" }} />
                  F1 Score
                </span>
                <span className="la-legend-item">
                  <span
                    className="la-legend-swatch"
                    style={{
                      background: "transparent",
                      borderTop: "2px dashed #dc2626",
                      height: 0,
                    }}
                  />
                  False-Positive Rate (FPR)
                </span>
              </div>

              <div className="la-cm-grid">
                <div className="la-cm-cell">
                  <strong style={{ color: "var(--good)" }}>{activePoint.tp}</strong>
                  <span>True Positives (slips flagged early)</span>
                </div>
                <div className="la-cm-cell">
                  <strong style={{ color: "var(--warn)" }}>{activePoint.fp}</strong>
                  <span>False Positives (false alarms)</span>
                </div>
                <div className="la-cm-cell">
                  <strong style={{ color: "var(--danger)" }}>{activePoint.fn}</strong>
                  <span>False Negatives (missed slips)</span>
                </div>
                <div className="la-cm-cell">
                  <strong>{activePoint.tn}</strong>
                  <span>True Negatives (quiet on-time tickets)</span>
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        <div className="la-stack">
          {/* Calibration reliability plot */}
          <Card>
            <CardHeader
              title="Probability Calibration Reliability"
              description="Observed slip frequency vs predicted risk probability across holdout bins"
              action={
                <Badge tone="neutral" size="sm">
                  Brier {activePoint.brier.toFixed(3)}
                </Badge>
              }
            />
            <CardContent>
              <div style={{ width: "100%", height: 210 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <ScatterChart margin={{ top: 8, right: 16, left: -12, bottom: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                    <XAxis
                      type="number"
                      dataKey="predicted"
                      domain={[0, 100]}
                      name="Predicted"
                      unit="%"
                      tick={{ fontSize: 11, fill: "var(--text-muted)" }}
                    />
                    <YAxis
                      type="number"
                      dataKey="actual"
                      domain={[0, 100]}
                      name="Observed"
                      unit="%"
                      tick={{ fontSize: 11, fill: "var(--text-muted)" }}
                    />
                    <Tooltip
                      contentStyle={{
                        background: "var(--card)",
                        border: "1px solid var(--border)",
                        borderRadius: 10,
                        fontSize: 12,
                      }}
                    />
                    <ReferenceLine
                      segment={[
                        { x: 0, y: 0 },
                        { x: 100, y: 100 },
                      ]}
                      stroke="var(--text-muted)"
                      strokeDasharray="4 4"
                    />
                    <Scatter name="Calibration Bin" data={calibrationData} fill="#1d93d2" />
                  </ScatterChart>
                </ResponsiveContainer>
              </div>
            </CardContent>
          </Card>

          {/* Feature importances */}
          <Card>
            <CardHeader
              title="Leading Slippage Predictors"
              description="Permutation importance on unseen Kafka holdout releases (strictly pre-cutoff features)"
            />
            <CardContent>
              <div className="la-stack" style={{ gap: 10 }}>
                {horizon.feature_importances.slice(0, 7).map((item) => {
                  const pct = Math.max(4, Math.round((Math.max(0, item.importance) / maxImp) * 100));
                  return (
                    <div key={item.feature} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                      <div className="la-row" style={{ fontSize: 12.5 }}>
                        <span>{formatFeatureName(item.feature)}</span>
                        <span className="mono tnum" style={{ color: "var(--text-muted)", fontSize: 12 }}>
                          +{item.importance.toFixed(4)}
                        </span>
                      </div>
                      <div className="la-bar-track">
                        <div className="la-bar-fill" style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </CardContent>
          </Card>
        </div>
      </div>

      {/* Model comparison & per-release breakdown */}
      <div className="la-two-col-even">
        <Card>
          <CardHeader
            title="Baseline vs Calibrated Models"
            description="Every model scored on identical strictly unseen Kafka releases"
          />
          <CardContent>
            <div className="la-table-wrap">
              <table className="la-table">
                <thead>
                  <tr>
                    <th>Model</th>
                    <th className="la-num">Prec</th>
                    <th className="la-num">Rec</th>
                    <th className="la-num">FPR</th>
                    <th className="la-num">F1</th>
                    <th className="la-num">PR-AUC</th>
                    <th className="la-num">Brier</th>
                  </tr>
                </thead>
                <tbody>
                  {modelRows.map((row) => (
                    <tr key={row.name}>
                      <td>
                        <div className="la-inline">
                          <span style={{ fontWeight: row.primary ? 600 : 400 }}>{row.name}</span>
                          {row.primary && (
                            <Badge tone="info" size="sm">
                              Active
                            </Badge>
                          )}
                        </div>
                      </td>
                      <td className="la-num">{(row.m.precision * 100).toFixed(1)}%</td>
                      <td className="la-num">{(row.m.recall * 100).toFixed(1)}%</td>
                      <td className="la-num">{(row.m.fpr * 100).toFixed(1)}%</td>
                      <td className="la-num" style={{ fontWeight: 600 }}>
                        {(row.m.f1 * 100).toFixed(1)}%
                      </td>
                      <td className="la-num">{row.m.pr_auc.toFixed(3)}</td>
                      <td className="la-num">{row.m.brier.toFixed(3)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader
            title="Holdout Per-Release Stability"
            description="Performance across consecutive unseen Apache Kafka release trains"
          />
          <CardContent>
            <div className="la-table-wrap">
              <table className="la-table">
                <thead>
                  <tr>
                    <th>Release</th>
                    <th>Date</th>
                    <th className="la-num">Tickets</th>
                    <th className="la-num">Slip Rate</th>
                    <th className="la-num">Prec</th>
                    <th className="la-num">Rec</th>
                    <th className="la-num">F1</th>
                  </tr>
                </thead>
                <tbody>
                  {horizon.per_release.map((r) => (
                    <tr key={r.release}>
                      <td className="mono" style={{ fontWeight: 600 }}>
                        {r.release}
                      </td>
                      <td className="mono" style={{ color: "var(--text-muted)", fontSize: 12 }}>
                        {r.release_date}
                      </td>
                      <td className="la-num">{r.tickets}</td>
                      <td className="la-num">{(r.slip_rate * 100).toFixed(1)}%</td>
                      <td className="la-num">{(r.precision * 100).toFixed(1)}%</td>
                      <td className="la-num">{(r.recall * 100).toFixed(1)}%</td>
                      <td className="la-num" style={{ fontWeight: 600 }}>
                        {(r.f1 * 100).toFixed(1)}%
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Real Kafka tickets table */}
      <Card>
        <CardHeader
          title="Top-Flagged Apache Kafka Tickets"
          description="Real unseen tickets reconstructed strictly at T-cutoff — click any key to verify directly on Apache Jira"
          action={
            <div className="la-inline">
              <div style={{ position: "relative" }}>
                <Search
                  size={13}
                  style={{
                    position: "absolute",
                    left: 10,
                    top: "50%",
                    transform: "translateY(-50%)",
                    color: "var(--text-muted)",
                  }}
                />
                <input
                  type="text"
                  className="la-input"
                  placeholder="Filter key, release, summary…"
                  value={ticketSearch}
                  onChange={(e) => setTicketSearch(e.target.value)}
                  style={{ paddingLeft: 28, width: 220 }}
                />
              </div>
              <SegmentedControl
                value={outcomeFilter}
                onChange={setOutcomeFilter}
                size="sm"
                options={[
                  { value: "all", label: "All" },
                  { value: "slipped", label: "Slipped" },
                  { value: "on_time", label: "On time" },
                ]}
              />
            </div>
          }
        />
        <CardContent>
          {filteredTickets.length === 0 ? (
            <EmptyState
              title="No matching Kafka tickets"
              text="Clear the search query or switch outcome filter to inspect flagged holdout issues."
            />
          ) : (
            <div className="la-table-wrap">
              <table className="la-table">
              <thead>
                <tr>
                  <th>Ticket</th>
                  <th>Release</th>
                  <th>Summary</th>
                  <th>Status @ Cutoff</th>
                  <th className="la-num">Inactive</th>
                  <th className="la-num">Risk</th>
                  <th>Outcome</th>
                </tr>
              </thead>
              <tbody>
                {filteredTickets.slice(0, 14).map((t) => (
                  <tr key={`${t.release}-${t.key}`}>
                    <td>
                      <a
                        href={`https://issues.apache.org/jira/browse/${t.key}`}
                        target="_blank"
                        rel="noreferrer"
                        className="la-citation-pill"
                      >
                        {t.key}
                        <ExternalLink size={11} />
                      </a>
                    </td>
                    <td className="mono">{t.release}</td>
                    <td style={{ maxWidth: 380 }}>
                      <div
                        style={{
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {t.summary}
                      </div>
                    </td>
                    <td style={{ color: "var(--text-muted)", fontSize: 12.5 }}>
                      {t.status_at_cutoff}
                    </td>
                    <td className="la-num">{Math.round(t.days_since_activity)}d</td>
                    <td className="la-num" style={{ fontWeight: 600 }}>
                      {(t.predicted_slip_prob * 100).toFixed(1)}%
                    </td>
                    <td>
                      <Badge tone={t.actual_slipped ? "danger" : "success"} size="sm">
                        {t.actual_slipped ? "Slipped" : "Shipped"}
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
