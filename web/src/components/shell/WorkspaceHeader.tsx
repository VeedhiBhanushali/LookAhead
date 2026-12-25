"use client";

import {
  Activity,
  CheckSquare,
  Cpu,
  Database,
  FileText,
  Moon,
  Sun,
} from "lucide-react";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SegmentedControl, type SegmentOption } from "@/components/ui/segmented-control";

export type WorkspaceTab = "approvals" | "backtest" | "router" | "drift" | "docs";

interface WorkspaceHeaderProps {
  activeTab: WorkspaceTab;
  onTabChange: (tab: WorkspaceTab) => void;
  pendingCount: number;
  driftCriticalCount: number;
  dark: boolean;
  onToggleTheme: () => void;
}

export function WorkspaceHeader({
  activeTab,
  onTabChange,
  pendingCount,
  driftCriticalCount,
  dark,
  onToggleTheme,
}: WorkspaceHeaderProps) {
  const navOptions: SegmentOption<WorkspaceTab>[] = [
    {
      value: "approvals",
      label: "Approval Queue",
      icon: <CheckSquare size={14} />,
      count: pendingCount > 0 ? pendingCount : undefined,
    },
    {
      value: "backtest",
      label: "Kafka Backtest",
      icon: <Activity size={14} />,
    },
    {
      value: "router",
      label: "Router & Evals",
      icon: <Cpu size={14} />,
      count: 150,
    },
    {
      value: "drift",
      label: "Drift Guard",
      icon: <Database size={14} />,
      count: driftCriticalCount > 0 ? driftCriticalCount : undefined,
    },
    {
      value: "docs",
      label: "Spec & Postmortem",
      icon: <FileText size={14} />,
    },
  ];

  return (
    <header className="la-header">
      <div className="la-header-inner">
        <div className="la-brand">
          <Avatar kind="agent" seed="lookahead-mcp" size={32} shape="square" color="#1d93d2" />
          <div>
            <div className="la-brand-title">
              <span>LookAhead</span>
              <Badge tone="info" dot live size="sm">
                MCP Read-Only
              </Badge>
            </div>
            <div className="la-brand-sub">Release-risk copilot &amp; agent control plane</div>
          </div>
        </div>

        <SegmentedControl
          value={activeTab}
          onChange={onTabChange}
          options={navOptions}
          size="sm"
          variant="tray"
        />

        <div className="la-header-actions">
          <Badge tone="success" dot size="sm">
            0 Hallucinated Links
          </Badge>
          <Button
            variant="secondary"
            size="sm"
            onClick={onToggleTheme}
            icon={dark ? <Sun size={14} /> : <Moon size={14} />}
            aria-label="Toggle color theme"
          >
            {dark ? "Light" : "Dark"}
          </Button>
        </div>
      </div>
    </header>
  );
}
