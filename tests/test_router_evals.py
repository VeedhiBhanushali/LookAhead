"""Tests for multi-model router economics, runaway-loop breaker, and 150-case eval suite."""

from __future__ import annotations

from pathlib import Path

from lookahead.router.evals import run_eval_suite
from lookahead.router.policy import TieredModelRouter
from lookahead.router.pricing import load_pricing_catalog, simulate_tiered_router
from lookahead.router.runaway_sim import simulate_runaway_incident

ROOT = Path(__file__).resolve().parents[1]


def test_tiered_router_reduces_cost_and_respects_budget_cap() -> None:
    models = {m.id: m for m in load_pricing_catalog(ROOT / "data/openrouter_pricing.json")}
    fast = models["google/gemini-2.5-flash-lite"]
    frontier = models["anthropic/claude-sonnet-4.6"]

    sim = simulate_tiered_router(fast, frontier, escalation_rate=0.24, cache_hit_rate=0.68)
    assert sim["tiered_cost_per_1k"] < sim["frontier_only_cost_per_1k"]
    assert sim["savings_pct"] > 50.0
    assert sim["tiered_p95_ttft_s"] < sim["frontier_p95_ttft_s"]

    capped = simulate_tiered_router(
        fast, frontier, escalation_rate=0.40, cache_hit_rate=0.50, budget_cap_usd_per_1k=25.0
    )
    assert capped["budget_throttled"] is True
    assert capped["tiered_cost_per_1k"] <= 25.05

    router = TieredModelRouter(fast, frontier, budget_remaining_usd=0.01)
    decision = router.route("critical_path_synthesis", complexity_score=0.90)
    assert decision.selected_tier == "fast"
    assert "budget cap fallback" in decision.reason


def test_runaway_incident_circuit_breaker_cuts_token_burn() -> None:
    report = simulate_runaway_incident()
    assert report["uncapped"]["steps"] == 16
    assert report["guarded"]["steps"] == 2
    assert report["token_spend_reduction_pct"] > 85.0
    assert report["cost_reduction_pct"] > 85.0


def test_golden_150_eval_suite_enforces_zero_hallucinated_links() -> None:
    report = run_eval_suite(
        evals_path=ROOT / "evals/golden_150.jsonl",
        pricing_path=ROOT / "data/openrouter_pricing.json",
    )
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
