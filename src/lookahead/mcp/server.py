"""Read-only tracker ingestion and human-gated diff proposal MCP server.

Exposes five scoped tools via the Model Context Protocol:
- read_jira_sprint
- read_github_prs
- parse_meeting_notes (sanitized through PromptInjectionGuard)
- check_kpi_drift (backed by DuckDB validator)
- propose_plan_diff (validated through AllowlistVerifier + RBACPolicy)
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from lookahead.drift.validator import run_default_drift_check
from lookahead.mcp.approval import ApprovalQueue, PlanDiffProposal
from lookahead.mcp.guardrails import (
    AllowlistContext,
    PromptInjectionGuard,
    RBACPolicy,
)

DEFAULT_KAFKA_PATH = Path("data/kafka_releases.json")
DEFAULT_QUEUE_PATH = Path("data/approval_queue.json")


class LookAheadToolRuntime:
    """Stateful tool runtime shared between MCP server handlers and tests."""

    def __init__(
        self,
        kafka_data_path: Path = DEFAULT_KAFKA_PATH,
        queue_path: Path | None = None,
    ) -> None:
        self.kafka_data_path = kafka_data_path
        self.queue = ApprovalQueue(store_path=queue_path)
        self.injection_guard = PromptInjectionGuard()
        self.rbac = RBACPolicy()
        self._session_payloads: list[dict[str, Any]] = []

    def _load_issues(self) -> list[dict[str, Any]]:
        if not self.kafka_data_path.exists():
            return []
        raw = json.loads(self.kafka_data_path.read_text())
        return list(raw.get("issues", []))

    def read_jira_sprint(
        self,
        release: str = "4.1.0",
        status_filter: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        self.rbac.authorize("agent_copilot", "read_jira_sprint")
        issues = self._load_issues()
        matched = []
        for issue in issues:
            versions = set(issue.get("fix_versions") or [])
            hist_versions = {
                ev.get("from")
                for ev in (issue.get("changelog") or [])
                if ev["field"] == "Fix Version" and ev.get("from")
            }
            if release not in versions and release not in hist_versions:
                continue
            if status_filter and (issue.get("status") or "").lower() != status_filter.lower():
                continue
            matched.append(
                {
                    "key": issue["key"],
                    "url": f"https://issues.apache.org/jira/browse/{issue['key']}",
                    "summary": issue["summary"],
                    "status": issue["status"],
                    "priority": issue["priority"],
                    "assignee": issue.get("assignee") or "Unassigned",
                    "components": issue.get("components") or [],
                    "fix_versions": issue.get("fix_versions") or [],
                }
            )
            if len(matched) >= limit:
                break

        result = {"release": release, "count": len(matched), "tickets": matched}
        self._session_payloads.append(result)
        return result

    def read_github_prs(self, release: str = "4.1.0", limit: int = 20) -> dict[str, Any]:
        self.rbac.authorize("agent_copilot", "read_github_prs")
        issues = self._load_issues()
        prs = []
        for issue in issues:
            if release not in (issue.get("fix_versions") or []):
                continue
            pr_events = [ev for ev in (issue.get("changelog") or []) if ev["field"] == "pr_link"]
            if not pr_events:
                continue
            pr_ref = pr_events[-1]["to"]
            pr_num = pr_ref.replace("PR#", "")
            prs.append(
                {
                    "ticket_key": issue["key"],
                    "pr": pr_ref,
                    "url": f"https://github.com/apache/kafka/pull/{pr_num}",
                    "linked_at": pr_events[-1]["ts"],
                    "assignee": issue.get("assignee") or "Unassigned",
                    "status": issue.get("status"),
                }
            )
            if len(prs) >= limit:
                break

        result = {"release": release, "count": len(prs), "pull_requests": prs}
        self._session_payloads.append(result)
        return result

    def parse_meeting_notes(self, notes_text: str, sprint_release: str = "4.1.0") -> dict[str, Any]:
        self.rbac.authorize("agent_copilot", "parse_meeting_notes")
        scan = self.injection_guard.scan(notes_text)
        mentioned_tickets = sorted(set(re.findall(r"\b[A-Z]{2,10}-\d{1,6}\b", scan.sanitized_text)))
        action_lines = [
            line.strip("-* ").strip()
            for line in scan.sanitized_text.splitlines()
            if any(k in line.lower() for k in ("block", "slip", "owner", "defer", "review", "action"))
        ]
        result = {
            "release": sprint_release,
            "injection_flagged": scan.flagged,
            "matched_injection_rules": scan.matched_rules,
            "mentioned_tickets": mentioned_tickets,
            "extracted_signals": action_lines,
            "sanitized_notes": scan.sanitized_text,
        }
        self._session_payloads.append(result)
        return result

    def check_kpi_drift(self) -> dict[str, Any]:
        self.rbac.authorize("agent_copilot", "check_kpi_drift")
        result = run_default_drift_check(kafka_path=self.kafka_data_path)
        self._session_payloads.append(result)
        return result

    def propose_plan_diff(
        self,
        proposal_id: str,
        release: str,
        ticket_key: str,
        title: str,
        risk_severity: str,
        slip_probability: float,
        current_owner: str,
        proposed_owner: str,
        current_target_date: str,
        proposed_target_date: str,
        blocking_issue_ids: list[str],
        source_citations: list[str],
        rationale: str,
        recommended_action: str,
        model_used: str = "anthropic/claude-sonnet-4.6",
        estimated_cost_usd: float = 0.042,
    ) -> dict[str, Any]:
        context = AllowlistContext.from_tool_payloads(self._session_payloads)
        proposal = PlanDiffProposal(
            id=proposal_id,
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
            release=release,
            ticket_key=ticket_key,
            title=title,
            risk_severity=risk_severity,  # type: ignore[arg-type]
            slip_probability=slip_probability,
            current_owner=current_owner,
            proposed_owner=proposed_owner,
            current_target_date=current_target_date,
            proposed_target_date=proposed_target_date,
            blocking_issue_ids=blocking_issue_ids,
            source_citations=source_citations,
            rationale=rationale,
            recommended_action=recommended_action,
            model_used=model_used,
            estimated_cost_usd=estimated_cost_usd,
        )
        staged = self.queue.stage_proposal(proposal, context, principal_role="agent_copilot")
        return staged.model_dump()


def create_mcp_server(
    kafka_data_path: Path = DEFAULT_KAFKA_PATH,
    queue_path: Path | None = DEFAULT_QUEUE_PATH,
) -> MCPServer:
    """Build the FastMCP/MCPServer instance with read-only tracker tools + approval gate."""
    runtime = LookAheadToolRuntime(kafka_data_path=kafka_data_path, queue_path=queue_path)
    mcp = MCPServer("LookAhead")

    @mcp.tool()
    def read_jira_sprint(release: str = "4.1.0", status_filter: str | None = None, limit: int = 25) -> dict[str, Any]:
        """Read sprint tickets for an Apache Kafka release (read-only)."""
        return runtime.read_jira_sprint(release=release, status_filter=status_filter, limit=limit)

    @mcp.tool()
    def read_github_prs(release: str = "4.1.0", limit: int = 20) -> dict[str, Any]:
        """Read GitHub pull requests linked to release tickets (read-only)."""
        return runtime.read_github_prs(release=release, limit=limit)

    @mcp.tool()
    def parse_meeting_notes(notes_text: str, sprint_release: str = "4.1.0") -> dict[str, Any]:
        """Extract risk signals from meeting notes after OWASP prompt-injection sanitization."""
        return runtime.parse_meeting_notes(notes_text=notes_text, sprint_release=sprint_release)

    @mcp.tool()
    def check_kpi_drift() -> dict[str, Any]:
        """Run DuckDB schema-drift, null-spike, and 5-metric DORA anomaly checks."""
        return runtime.check_kpi_drift()

    @mcp.tool()
    def propose_plan_diff(
        proposal_id: str,
        release: str,
        ticket_key: str,
        title: str,
        risk_severity: str,
        slip_probability: float,
        current_owner: str,
        proposed_owner: str,
        current_target_date: str,
        proposed_target_date: str,
        blocking_issue_ids: list[str],
        source_citations: list[str],
        rationale: str,
        recommended_action: str,
    ) -> dict[str, Any]:
        """Stage a structured tracker update diff behind mandatory human approval."""
        return runtime.propose_plan_diff(
            proposal_id=proposal_id,
            release=release,
            ticket_key=ticket_key,
            title=title,
            risk_severity=risk_severity,
            slip_probability=slip_probability,
            current_owner=current_owner,
            proposed_owner=proposed_owner,
            current_target_date=current_target_date,
            proposed_target_date=proposed_target_date,
            blocking_issue_ids=blocking_issue_ids,
            source_citations=source_citations,
            rationale=rationale,
            recommended_action=recommended_action,
        )

    return mcp
