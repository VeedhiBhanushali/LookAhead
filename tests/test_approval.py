"""Tests for human approval queue state transitions and citation gating."""

from __future__ import annotations

from pathlib import Path

import pytest

from lookahead.mcp.approval import ApprovalQueue, ApprovalValidationError, PlanDiffProposal
from lookahead.mcp.guardrails import AllowlistContext, RBACDeniedError


def _make_proposal(ticket: str = "KAFKA-19402", citations: list[str] | None = None) -> PlanDiffProposal:
    return PlanDiffProposal(
        id="DIFF-TEST-1",
        created_at="2026-12-20T10:00:00Z",
        release="4.1.0",
        ticket_key=ticket,
        title="Stalled KIP review on controller quorum",
        risk_severity="high",
        slip_probability=0.81,
        current_owner="Unassigned",
        proposed_owner="Maya Chen",
        current_target_date="2026-12-30",
        proposed_target_date="2027-01-12",
        blocking_issue_ids=[],
        source_citations=citations or ["https://issues.apache.org/jira/browse/KAFKA-19402"],
        rationale=f"{ticket} has had no tracker updates in 38 days.",
        recommended_action="Assign Maya Chen and schedule review checkpoint.",
        model_used="anthropic/claude-sonnet-4.6",
        estimated_cost_usd=0.04,
    )


def test_stage_and_human_approve_workflow(tmp_path: Path) -> None:
    store = tmp_path / "queue.json"
    queue = ApprovalQueue(store_path=store)
    ctx = AllowlistContext.from_tool_payloads(
        [{"key": "KAFKA-19402", "url": "https://issues.apache.org/jira/browse/KAFKA-19402"}]
    )

    staged = queue.stage_proposal(_make_proposal(), ctx)
    assert staged.status == "pending"
    assert staged.guardrail_summary["hallucinated_links"] == 0

    with pytest.raises(RBACDeniedError):
        queue.decide("DIFF-TEST-1", "approved", reviewer="bot", principal_role="agent_copilot")

    approved = queue.decide(
        "DIFF-TEST-1",
        "edited_approved",
        reviewer="veedhi",
        note="Shifted target date by 3 days",
        updated_target_date="2027-01-15",
    )
    assert approved.status == "edited_approved"
    assert approved.proposed_target_date == "2027-01-15"

    reloaded = ApprovalQueue(store_path=store)
    assert reloaded.stats()["acceptance_rate"] == 1.0
    assert reloaded.stats()["edited_approved"] == 1


def test_stage_rejects_ungrounded_citation() -> None:
    queue = ApprovalQueue()
    ctx = AllowlistContext.from_tool_payloads(
        [{"key": "KAFKA-19402", "url": "https://issues.apache.org/jira/browse/KAFKA-19402"}]
    )
    bad = _make_proposal(
        citations=[
            "https://issues.apache.org/jira/browse/KAFKA-19402",
            "https://issues.apache.org/jira/browse/KAFKA-99999",
        ]
    )
    with pytest.raises(ApprovalValidationError):
        queue.stage_proposal(bad, ctx)
