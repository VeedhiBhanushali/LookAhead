"""Tests for zero-leakage temporal state reconstruction and release-slip metrics."""

from __future__ import annotations

import copy
from datetime import datetime

import numpy as np

from lookahead.backtest.model import compute_classification_metrics
from lookahead.backtest.temporal import build_release_snapshots, reconstruct_state_at_cutoff


def _sample_issue() -> dict:
    return {
        "key": "KAFKA-19001",
        "summary": "KIP-966 clean leader election recovery path",
        "created": "2024-08-01T10:00:00",
        "resolved": "2025-04-02T14:00:00",
        "status": "Resolved",
        "priority": "Critical",
        "issue_type": "Improvement",
        "assignee": "Bob",
        "components": ["core", "kraft"],
        "fix_versions": ["4.1.0"],
        "changelog": [
            {"ts": "2024-08-02T11:00:00", "field": "Fix Version", "from": None, "to": "4.0.0"},
            {"ts": "2024-08-15T09:00:00", "field": "assignee", "from": None, "to": "Alice"},
            {"ts": "2024-09-10T12:00:00", "field": "status", "from": "Open", "to": "In Progress"},
            # Post-cutoff events (after 2024-12-18 which is T-90d for 2025-03-18)
            {"ts": "2025-01-12T15:00:00", "field": "assignee", "from": "Alice", "to": "Bob"},
            {"ts": "2025-02-01T08:00:00", "field": "pr_link", "from": None, "to": "PR#18888"},
            {"ts": "2025-03-05T18:00:00", "field": "Fix Version", "from": "4.0.0", "to": None},
            {"ts": "2025-03-05T18:00:00", "field": "Fix Version", "from": None, "to": "4.1.0"},
            {"ts": "2025-04-02T14:00:00", "field": "status", "from": "In Progress", "to": "Resolved"},
        ],
    }


def test_reconstruct_unwinds_post_cutoff_mutations() -> None:
    issue = _sample_issue()
    cutoff = datetime(2024, 12, 18, 0, 0, 0)
    state = reconstruct_state_at_cutoff(issue, cutoff)

    assert state["fix_versions"] == ["4.0.0"]
    assert state["status"] == "In Progress"
    assert state["assignee"] == "Alice"
    assert state["has_linked_pr"] is False
    assert state["prior_deferrals"] == 0
    assert state["assignee_churn"] == 1


def test_zero_future_leakage_invariance() -> None:
    """Mutating any post-cutoff event must leave T-90d features bit-for-bit identical."""
    base_issue = _sample_issue()
    mutated = copy.deepcopy(base_issue)

    # Inject arbitrary future mutations strictly after 2024-12-18 while keeping final state consistent
    mutated["resolved"] = "2025-09-01T00:00:00"
    mutated["status"] = "Reopened"
    mutated["assignee"] = "Charlie"
    mutated["fix_versions"] = ["4.2.0"]
    mutated["changelog"].extend(
        [
            {"ts": "2025-05-01T10:00:00", "field": "assignee", "from": "Bob", "to": "Charlie"},
            {"ts": "2025-05-02T10:00:00", "field": "status", "from": "Resolved", "to": "Reopened"},
            {"ts": "2025-05-03T10:00:00", "field": "Fix Version", "from": "4.1.0", "to": None},
            {"ts": "2025-05-03T10:00:00", "field": "Fix Version", "from": None, "to": "4.2.0"},
        ]
    )

    dataset_a = {"release_dates": {"4.0.0": "2025-03-18"}, "issues": [base_issue]}
    dataset_b = {"release_dates": {"4.0.0": "2025-03-18"}, "issues": [mutated]}

    snap_a = build_release_snapshots(dataset_a, ["4.0.0"], horizon_days=90)[0]
    snap_b = build_release_snapshots(dataset_b, ["4.0.0"], horizon_days=90)[0]

    assert snap_a.features == snap_b.features
    assert snap_a.slipped == 1
    assert snap_a.slip_reason == "deferred_from_release"


def test_classification_metrics_reports_precision_recall_fpr_and_brier() -> None:
    y_true = np.array([1, 1, 1, 0, 0, 0, 0, 0])
    y_prob = np.array([0.85, 0.72, 0.30, 0.65, 0.20, 0.15, 0.10, 0.05])
    m = compute_classification_metrics(y_true, y_prob, threshold=0.50)

    assert m["tp"] == 2
    assert m["fp"] == 1
    assert m["fn"] == 1
    assert m["tn"] == 4
    assert m["precision"] == round(2 / 3, 4)
    assert m["recall"] == round(2 / 3, 4)
    assert m["fpr"] == 0.2
    assert 0.0 <= m["brier"] <= 1.0
