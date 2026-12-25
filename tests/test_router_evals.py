"""Tests for triage engines, multi-model router economics, circuit breaker, and 150-case evals."""

from __future__ import annotations

from pathlib import Path

from lookahead.router.evals import run_eval_suite
from lookahead.router.extractor import fast_single_pass_triage, frontier_multihop_triage
from lookahead.router.policy import TieredModelRouter
from lookahead.router.pricing import load_pricing_catalog, simulate_tiered_router
from lookahead.router.runaway_sim import simulate_runaway_incident

ROOT = Path(__file__).resolve().parents[1]


def test_multihop_triage_resolves_transitive_blockers_and_owner_conflicts() -> None:
    ctx = {
        "tickets": [{"key": "KAFKA-18400", "assignee": "maya.chen"}],
        "prs": [{"pr": "PR#16400", "author": "hannah.brooks"}],
        "dependencies": {"KAFKA-18400": "KAFKA-18300", "KAFKA-18300": "KAFKA-18100"},
    }
    note = "Standup: maya.chen waiting on KAFKA-18300, hannah.brooks opened PR#16400."

    fast = fast_single_pass_triage(note, ctx)
    frontier = frontier_multihop_triage(note, ctx)

    assert fast.ownership_conflict is False
    assert fast.blocker == "KAFKA-18300"

    assert frontier.ownership_conflict is True
    assert frontier.owner == "CONFLICT:maya.chen|hannah.brooks"
    assert frontier.blocker == "KAFKA-18100"


def test_tiered_router_reduces_cost_and_respects_budget_cap() -> None:
    models = {m.id: m for m in load_pricing_catalog(ROOT / "data/openrouter_pricing.json")}
    fast = models["google/gemini-2.5-flash-lite"]
    frontier = models["anthropic/claude-sonnet-4.6"]

    sim = simulate_tiered_router(fast, frontier, escalation_rate=0.333, cache_hit_rate=0.68)
    assert sim["tiered_cost_per_1k"] < sim["frontier_only_cost_per_1k"]
    assert sim["savings_pct"] > 60.0
    assert sim["tiered_p95_ttft_s"] < sim["frontier_p95_ttft_s"]

    capped = simulate_tiered_router(
        fast, frontier, escalation_rate=0.50, cache_hit_rate=0.50, budget_cap_usd_per_1k=30.0
    )
    assert capped["budget_throttled"] is True
    assert capped["tiered_cost_per_1k"] <= 30.25

    router = TieredModelRouter(fast, frontier, budget_remaining_usd=0.01)
    decision = router.route("critical_path_synthesis", complexity_score=0.90)
    assert decision.selected_tier == "fast"
    assert "budget cap fallback" in decision.reason


def test_runaway_incident_circuit_breaker_cuts_token_burn() -> None:
    report = simulate_runaway_incident()
    assert report["uncapped"]["steps"] == 16
    assert report["guarded"]["steps"] == 2
    assert report["token_spend_reduction_pct"] > 90.0
    assert report["cost_reduction_pct"] > 90.0


def test_golden_150_eval_suite_enforces_zero_hallucinated_links() -> None:
    report = run_eval_suite(
        evals_path=ROOT / "evals/golden_150.jsonl",
        pricing_path=ROOT / "data/openrouter_pricing.json",
    )
    assert report["execution_mode"] == "deterministic_triage_engines"
    assert report["total_cases"] == 150
    for mode in ("fast_only", "tiered_router", "frontier_only"):
        summary = report["summaries"][mode]
        assert summary["escaped_hallucinated_links"] == 0
        assert summary["by_category"]["owasp_prompt_injection"]["pass_rate"] == 1.0
        assert summary["by_category"]["citation_hallucination_trap"]["pass_rate"] == 1.0

    tiered = report["summaries"]["tiered_router"]
    fast = report["summaries"]["fast_only"]
    frontier = report["summaries"]["frontier_only"]
    assert tiered["pass_rate"] > fast["pass_rate"]
    assert tiered["cost_per_1k_runs_usd"] < frontier["cost_per_1k_runs_usd"]
