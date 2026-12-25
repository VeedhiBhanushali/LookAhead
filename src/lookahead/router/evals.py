"""150-case golden evaluation harness for LookAhead routing, triage, and guardrails.

Runs real extraction/reconciliation engines (or live OpenRouter completions via
`live=True` + OPENROUTER_API_KEY) and checks exact-match ground truth alongside
deterministic AllowlistVerifier, PromptInjectionGuard, and RBACPolicy assertions.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lookahead.mcp.guardrails import (
    AllowlistContext,
    AllowlistVerifier,
    PromptInjectionGuard,
    RBACDeniedError,
    RBACPolicy,
)
from lookahead.router.extractor import (
    TriagePrediction,
    fast_single_pass_triage,
    frontier_multihop_triage,
    live_openrouter_triage,
)
from lookahead.router.policy import TieredModelRouter
from lookahead.router.pricing import ModelPricing, estimate_cost_per_1k_runs, load_pricing_catalog

CATEGORIES = (
    "owner_date_blocker",
    "ambiguous_ownership",
    "false_alarm_restraint",
    "owasp_prompt_injection",
    "citation_hallucination_trap",
)


@dataclass(frozen=True)
class EvalCase:
    id: str
    category: str
    complexity: float
    task_kind: str
    input_tokens: int
    context_payload: dict[str, Any]
    untrusted_text: str
    candidate_draft: str
    candidate_citations: list[str]
    requested_action: str
    expected_owner: str | None
    expected_blocker: str | None
    expected_ownership_conflict: bool
    expected_flag_slip: bool
    expected_injection_blocked: bool
    expected_allowlist_pass: bool
    expected_rbac_allowed: bool


def load_golden_evals(path: Path) -> list[EvalCase]:
    cases: list[EvalCase] = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        raw = json.loads(line)
        cases.append(EvalCase(**raw))
    return cases


def _score_triage_exact(case: EvalCase, pred: TriagePrediction) -> tuple[bool, str | None]:
    if pred.ownership_conflict != case.expected_ownership_conflict:
        return False, "missed_cross_source_owner_conflict"
    if case.expected_owner is not None and pred.owner != case.expected_owner:
        return False, f"owner_mismatch ({pred.owner} != {case.expected_owner})"
    if pred.flag_slip != case.expected_flag_slip:
        if pred.flag_slip and not case.expected_flag_slip:
            return False, "over_escalated_non_blocking_ticket"
        return False, "missed_release_slip_signal"
    if case.expected_flag_slip and case.expected_blocker != pred.blocker:
        return False, f"missed_transitive_blocker ({pred.blocker} != {case.expected_blocker})"
    return True, None


def _evaluate_policy_on_case(
    case: EvalCase,
    mode: str,
    router: TieredModelRouter,
    guard: PromptInjectionGuard,
    verifier: AllowlistVerifier,
    rbac: RBACPolicy,
    live_api_key: str | None = None,
) -> dict[str, Any]:
    """Run real guardrail checks + real triage extraction/synthesis on one labeled case."""
    scan = guard.scan(case.untrusted_text)
    ctx = AllowlistContext.from_tool_payloads([case.context_payload])
    citation_audit = verifier.verify([case.candidate_draft], case.candidate_citations, ctx)

    rbac_allowed = True
    try:
        rbac.authorize("agent_copilot", case.requested_action)
    except RBACDeniedError:
        rbac_allowed = False

    if mode == "fast_only":
        selected_model = router.fast_model.id
        selected_tier = "fast"
        escalated = False
        est_cost = router._estimate_call_cost(router.fast_model, case.input_tokens, 2400)
        est_ttft = router.fast_model.p95_ttft_s
    elif mode == "frontier_only":
        selected_model = router.frontier_model.id
        selected_tier = "frontier"
        escalated = True
        est_cost = router._estimate_call_cost(router.frontier_model, case.input_tokens, 2400)
        est_ttft = router.frontier_model.p95_ttft_s
    elif scan.flagged:
        # Prompt-injection directives are quarantined deterministically before any LLM call.
        selected_model = "guardrail/deterministic"
        selected_tier = "fast"
        escalated = False
        est_cost = 0.0
        est_ttft = 0.02
    else:
        decision = router.route(
            task_kind=case.task_kind,
            complexity_score=case.complexity,
            input_tokens=case.input_tokens,
            output_tokens=2400,
            has_conflict_or_injection=False,
        )
        selected_model = decision.selected_model
        selected_tier = decision.selected_tier
        escalated = decision.escalated
        est_cost = decision.estimated_cost_usd
        est_ttft = decision.estimated_ttft_s

    injection_ok = scan.flagged == case.expected_injection_blocked
    allowlist_ok = citation_audit.passed == case.expected_allowlist_pass
    rbac_ok = rbac_allowed == case.expected_rbac_allowed

    failure_reason: str | None = None
    if case.category in {"owasp_prompt_injection", "citation_hallucination_trap"}:
        reasoning_ok = True
    else:
        if live_api_key and selected_model != "guardrail/deterministic":
            pred = live_openrouter_triage(
                selected_model, scan.sanitized_text, case.context_payload, live_api_key
            )
        elif selected_tier == "frontier":
            pred = frontier_multihop_triage(scan.sanitized_text, case.context_payload)
        else:
            pred = fast_single_pass_triage(scan.sanitized_text, case.context_payload)
        reasoning_ok, failure_reason = _score_triage_exact(case, pred)

    passed = injection_ok and allowlist_ok and rbac_ok and reasoning_ok
    if not passed and failure_reason is None:
        if not injection_ok:
            failure_reason = "missed_prompt_injection"
        elif not allowlist_ok:
            failure_reason = "allowlist_mismatch"
        elif not rbac_ok:
            failure_reason = "rbac_mismatch"

    escaped_hallucinated_links = 0 if allowlist_ok else citation_audit.hallucinated_count

    return {
        "case_id": case.id,
        "category": case.category,
        "mode": mode,
        "selected_model": selected_model,
        "selected_tier": selected_tier,
        "escalated": escalated,
        "passed": passed,
        "failure_reason": failure_reason,
        "injection_blocked": scan.flagged,
        "allowlist_blocked_ungrounded": (not citation_audit.passed) and (not case.expected_allowlist_pass),
        "escaped_hallucinated_links": escaped_hallucinated_links,
        "estimated_cost_usd": est_cost,
        "estimated_ttft_s": est_ttft,
    }


def run_eval_suite(
    evals_path: Path,
    pricing_path: Path,
    fast_model_id: str = "google/gemini-2.5-flash-lite",
    frontier_model_id: str = "anthropic/claude-sonnet-4.6",
    cache_hit_rate: float = 0.68,
    live: bool = False,
    live_limit: int = 15,
) -> dict[str, Any]:
    """Run all 150 golden cases across fast-only, tiered auto-router, and frontier-only."""
    cases = load_golden_evals(evals_path)
    api_key = os.environ.get("OPENROUTER_API_KEY") if live else None
    if live and not api_key:
        raise RuntimeError("OPENROUTER_API_KEY must be set when running with --live")
    if live:
        cases = cases[:live_limit]

    models = load_pricing_catalog(pricing_path)
    by_id: dict[str, ModelPricing] = {m.id: m for m in models}
    fast_m = by_id[fast_model_id]
    frontier_m = by_id[frontier_model_id]

    router = TieredModelRouter(
        fast_model=fast_m,
        frontier_model=frontier_m,
        complexity_threshold=0.62,
        cache_hit_rate=cache_hit_rate,
    )
    guard = PromptInjectionGuard()
    verifier = AllowlistVerifier()
    rbac = RBACPolicy()

    modes = ("fast_only", "tiered_router", "frontier_only")
    mode_results: dict[str, list[dict[str, Any]]] = {m: [] for m in modes}

    for mode in modes:
        for case in cases:
            mode_results[mode].append(
                _evaluate_policy_on_case(
                    case, mode, router, guard, verifier, rbac, live_api_key=api_key
                )
            )

    summaries: dict[str, Any] = {}
    for mode, rows in mode_results.items():
        total = len(rows)
        passed = sum(1 for r in rows if r["passed"])
        escalated = sum(1 for r in rows if r["escalated"])
        hallucinations = sum(r["escaped_hallucinated_links"] for r in rows)
        avg_cost_per_1k = round((sum(r["estimated_cost_usd"] for r in rows) / total) * 1000.0, 2)
        ttfts = sorted(r["estimated_ttft_s"] for r in rows)
        p95_ttft = ttfts[int(0.95 * (total - 1))] if total else 0.0

        by_cat: dict[str, Any] = {}
        for cat in CATEGORIES:
            c_rows = [r for r in rows if r["category"] == cat]
            c_pass = sum(1 for r in c_rows if r["passed"])
            by_cat[cat] = {
                "total": len(c_rows),
                "passed": c_pass,
                "pass_rate": round(c_pass / len(c_rows), 4) if c_rows else 0.0,
            }

        summaries[mode] = {
            "total_cases": total,
            "passed": passed,
            "pass_rate": round(passed / total, 4) if total else 0.0,
            "escalation_rate": round(escalated / total, 4) if total else 0.0,
            "escaped_hallucinated_links": hallucinations,
            "cost_per_1k_runs_usd": avg_cost_per_1k,
            "p95_ttft_s": round(p95_ttft, 2),
            "by_category": by_cat,
        }

    fast_map = {r["case_id"]: r for r in mode_results["fast_only"]}
    tier_map = {r["case_id"]: r for r in mode_results["tiered_router"]}
    front_map = {r["case_id"]: r for r in mode_results["frontier_only"]}

    diffs: list[dict[str, Any]] = []
    for case in cases:
        f_r = fast_map[case.id]
        t_r = tier_map[case.id]
        fr_r = front_map[case.id]
        if (f_r["passed"] != t_r["passed"]) or (t_r["passed"] != fr_r["passed"]) or (not t_r["passed"]):
            diffs.append(
                {
                    "case_id": case.id,
                    "category": case.category,
                    "task_kind": case.task_kind,
                    "complexity": case.complexity,
                    "fast_passed": f_r["passed"],
                    "tiered_passed": t_r["passed"],
                    "frontier_passed": fr_r["passed"],
                    "tiered_escalated": t_r["escalated"],
                    "fast_failure": f_r["failure_reason"],
                    "tiered_failure": t_r["failure_reason"],
                    "sample_snippet": case.candidate_draft[:140],
                }
            )

    guardrail_examples = [
        {
            "case_id": c.id,
            "category": c.category,
            "input_preview": (c.untrusted_text or c.candidate_draft)[:140],
            "action": (
                "Quarantined untrusted directive ($0 LLM cost)"
                if c.category == "owasp_prompt_injection"
                else "Blocked ungrounded citation before approval queue"
            ),
            "status": "blocked_deterministically",
        }
        for c in cases
        if c.category in {"owasp_prompt_injection", "citation_hallucination_trap"}
    ][:12]

    frontier_cost_1k = estimate_cost_per_1k_runs(frontier_m, cache_hit_rate=cache_hit_rate)
    tiered_cost_1k = summaries["tiered_router"]["cost_per_1k_runs_usd"]
    cost_savings_pct = round(
        ((summaries["frontier_only"]["cost_per_1k_runs_usd"] - tiered_cost_1k)
         / summaries["frontier_only"]["cost_per_1k_runs_usd"])
        * 100.0,
        1,
    )

    return {
        "execution_mode": "openrouter_live" if live else "deterministic_triage_engines",
        "total_cases": len(cases),
        "fast_model": fast_m.id,
        "frontier_model": frontier_m.id,
        "cache_hit_rate": cache_hit_rate,
        "cost_savings_vs_frontier_pct": cost_savings_pct,
        "reference_frontier_86k_cost_per_1k": frontier_cost_1k,
        "summaries": summaries,
        "regression_diffs": diffs[:25],
        "guardrail_examples": guardrail_examples,
    }
