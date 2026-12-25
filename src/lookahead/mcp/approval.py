"""Human-in-the-loop approval queue and immutable audit log for tracker diffs."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from lookahead.mcp.guardrails import AllowlistContext, AllowlistVerifier, RBACPolicy

RiskSeverity = Literal["critical", "high", "medium", "low"]
DiffStatus = Literal["pending", "approved", "edited_approved", "rejected"]


class ToolTraceStep(BaseModel):
    tool: str
    summary: str
    duration_ms: int
    status: Literal["success", "error"] = "success"
    args: dict[str, Any] = Field(default_factory=dict)
    result_preview: dict[str, Any] = Field(default_factory=dict)


class PlanDiffProposal(BaseModel):
    id: str
    created_at: str
    release: str
    ticket_key: str
    title: str
    risk_severity: RiskSeverity
    slip_probability: float
    current_owner: str
    proposed_owner: str
    current_target_date: str
    proposed_target_date: str
    blocking_issue_ids: list[str] = Field(default_factory=list)
    source_citations: list[str] = Field(default_factory=list)
    rationale: str
    recommended_action: str
    model_used: str
    estimated_cost_usd: float
    tool_trace: list[ToolTraceStep] = Field(default_factory=list)
    guardrail_summary: dict[str, Any] = Field(default_factory=dict)
    status: DiffStatus = "pending"
    reviewer: str | None = None
    reviewed_at: str | None = None
    reviewer_note: str | None = None


class ApprovalValidationError(ValueError):
    """Raised when a proposed diff fails citation allowlist or schema checks."""


class ApprovalQueue:
    """Stages agent-generated plan diffs until a human lead approves or rejects them."""

    def __init__(self, store_path: Path | None = None) -> None:
        self.store_path = store_path
        self.verifier = AllowlistVerifier()
        self.rbac = RBACPolicy()
        self._items: dict[str, PlanDiffProposal] = {}
        self._audit_log: list[dict[str, Any]] = []
        if store_path and store_path.exists():
            self._load()

    def _load(self) -> None:
        assert self.store_path is not None
        raw = json.loads(self.store_path.read_text())
        self._items = {item["id"]: PlanDiffProposal(**item) for item in raw.get("proposals", [])}
        self._audit_log = list(raw.get("audit_log", []))

    def _save(self) -> None:
        if not self.store_path:
            return
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "proposals": [p.model_dump() for p in self._items.values()],
            "audit_log": self._audit_log,
        }
        self.store_path.write_text(json.dumps(payload, indent=2))

    def stage_proposal(
        self,
        proposal: PlanDiffProposal,
        context: AllowlistContext,
        principal_role: str = "agent_copilot",
    ) -> PlanDiffProposal:
        """Validate citations against tool context and stage as pending."""
        self.rbac.authorize(principal_role, "propose_plan_diff")

        text_fields = [
            proposal.ticket_key,
            proposal.title,
            proposal.rationale,
            proposal.recommended_action,
            *proposal.blocking_issue_ids,
        ]
        audit = self.verifier.verify(text_fields, proposal.source_citations, context)
        if not audit.passed:
            raise ApprovalValidationError(
                "ungrounded citations blocked: "
                f"tickets={audit.ungrounded_tickets}, "
                f"urls={audit.ungrounded_urls}, "
                f"prs={audit.ungrounded_prs}"
            )

        staged = proposal.model_copy(
            update={
                "status": "pending",
                "guardrail_summary": {
                    "allowlist_passed": True,
                    "hallucinated_links": 0,
                    "checked_tickets": len(audit.checked_tickets),
                    "checked_urls": len(audit.checked_urls),
                    "checked_prs": len(audit.checked_prs),
                    "rbac_scope": principal_role,
                },
            }
        )
        self._items[staged.id] = staged
        self._audit_log.append(
            {
                "ts": datetime.now(UTC).isoformat(timespec="seconds"),
                "event": "staged",
                "proposal_id": staged.id,
                "ticket_key": staged.ticket_key,
                "actor": principal_role,
                "hallucinated_links": 0,
            }
        )
        self._save()
        return staged

    def decide(
        self,
        proposal_id: str,
        decision: Literal["approved", "edited_approved", "rejected"],
        reviewer: str,
        note: str = "",
        principal_role: str = "human_approver",
        updated_target_date: str | None = None,
        updated_owner: str | None = None,
    ) -> PlanDiffProposal:
        """Record an explicit human approval or rejection."""
        action = "reject_plan_diff" if decision == "rejected" else "approve_plan_diff"
        self.rbac.authorize(principal_role, action)

        if proposal_id not in self._items:
            raise KeyError(f"proposal '{proposal_id}' not found")

        current = self._items[proposal_id]
        updates: dict[str, Any] = {
            "status": decision,
            "reviewer": reviewer,
            "reviewed_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "reviewer_note": note or None,
        }
        if updated_target_date:
            updates["proposed_target_date"] = updated_target_date
        if updated_owner:
            updates["proposed_owner"] = updated_owner

        updated = current.model_copy(update=updates)
        self._items[proposal_id] = updated
        self._audit_log.append(
            {
                "ts": updated.reviewed_at,
                "event": decision,
                "proposal_id": proposal_id,
                "ticket_key": updated.ticket_key,
                "actor": reviewer,
                "note": note,
            }
        )
        self._save()
        return updated

    def list_proposals(self, status: DiffStatus | None = None) -> list[PlanDiffProposal]:
        items = list(self._items.values())
        if status is not None:
            items = [p for p in items if p.status == status]
        return items

    def stats(self) -> dict[str, Any]:
        items = list(self._items.values())
        decided = [p for p in items if p.status != "pending"]
        approved = sum(1 for p in decided if p.status == "approved")
        edited = sum(1 for p in decided if p.status == "edited_approved")
        rejected = sum(1 for p in decided if p.status == "rejected")
        total_decided = len(decided)
        return {
            "total": len(items),
            "pending": len(items) - total_decided,
            "approved_unedited": approved,
            "edited_approved": edited,
            "rejected": rejected,
            "acceptance_rate": round((approved + edited) / total_decided, 4) if total_decided else 0.0,
            "unedited_rate": round(approved / total_decided, 4) if total_decided else 0.0,
        }
