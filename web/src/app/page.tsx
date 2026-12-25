"use client";

import { useEffect, useState } from "react";
import { WorkspaceHeader, type WorkspaceTab } from "@/components/shell/WorkspaceHeader";
import { ApprovalQueueTab } from "@/components/tabs/ApprovalQueueTab";
import { BacktestTab } from "@/components/tabs/BacktestTab";
import { DocsTab } from "@/components/tabs/DocsTab";
import { DriftGuardTab } from "@/components/tabs/DriftGuardTab";
import { RouterEvalsTab } from "@/components/tabs/RouterEvalsTab";
import type { DashboardData, PlanDiffProposal } from "@/lib/types";

export default function HomePage() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [proposals, setProposals] = useState<PlanDiffProposal[]>([]);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("approvals");
  const [dark, setDark] = useState(false);

  useEffect(() => {
    let active = true;
    fetch("/data/dashboard.json")
      .then((r) => r.json())
      .then((json: DashboardData) => {
        if (!active) return;
        setData(json);
        setProposals(json.approvals.proposals);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", dark);
    root.dataset.theme = dark ? "dark" : "light";
  }, [dark]);

  const handleDecide = (
    id: string,
    status: "approved" | "edited_approved" | "rejected",
    note?: string
  ) => {
    setProposals((prev) =>
      prev.map((p) =>
        p.id === id
          ? {
              ...p,
              status,
              reviewer: "veedhi",
              reviewed_at: new Date().toISOString(),
              reviewer_note: note ?? p.reviewer_note,
            }
          : p
      )
    );
  };

  const handleResetQueue = () => {
    if (data) {
      setProposals(data.approvals.proposals);
    }
  };

  if (!data) {
    return (
      <div className="la-shell">
        <div
          style={{
            margin: "auto",
            fontSize: 13.5,
            color: "var(--text-muted)",
            padding: 32,
          }}
        >
          Loading LookAhead release telemetry…
        </div>
      </div>
    );
  }

  const pendingCount = proposals.filter((p) => p.status === "pending").length;

  return (
    <div className="la-shell">
      <WorkspaceHeader
        activeTab={activeTab}
        onTabChange={setActiveTab}
        pendingCount={pendingCount}
        driftCriticalCount={data.drift.summary.critical}
        dark={dark}
        onToggleTheme={() => setDark((d) => !d)}
      />

      <main className="la-main">
        {activeTab === "approvals" && (
          <ApprovalQueueTab
            data={data}
            proposals={proposals}
            onDecide={handleDecide}
            onResetQueue={handleResetQueue}
          />
        )}
        {activeTab === "backtest" && <BacktestTab data={data} />}
        {activeTab === "router" && <RouterEvalsTab data={data} />}
        {activeTab === "drift" && <DriftGuardTab data={data} />}
        {activeTab === "docs" && <DocsTab data={data} />}
      </main>
    </div>
  );
}
