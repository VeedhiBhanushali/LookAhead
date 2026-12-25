"""Tiered multi-model routing policy and budget-aware escalation logic."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from lookahead.router.pricing import ModelPricing


@dataclass(frozen=True)
class RoutingDecision:
    task_kind: str
    selected_model: str
    selected_tier: str
    escalated: bool
    reason: str
    estimated_cost_usd: float
    estimated_ttft_s: float


class TieredModelRouter:
    """Routes structured extraction to fast models and multi-hop risk synthesis to frontier models."""

    def __init__(
        self,
        fast_model: ModelPricing,
        frontier_model: ModelPricing,
        complexity_threshold: float = 0.62,
        cache_hit_rate: float = 0.68,
        budget_remaining_usd: float | None = None,
    ) -> None:
        self.fast_model = fast_model
        self.frontier_model = frontier_model
        self.complexity_threshold = complexity_threshold
        self.cache_hit_rate = cache_hit_rate
        self.budget_remaining_usd = budget_remaining_usd

    def _estimate_call_cost(
        self, model: ModelPricing, input_tokens: int, output_tokens: int
    ) -> float:
        cached = input_tokens * self.cache_hit_rate
        uncached = input_tokens * (1.0 - self.cache_hit_rate)
        return round(
            (uncached / 1_000_000) * model.prompt_per_m
            + (cached / 1_000_000) * model.cache_read_per_m
            + (output_tokens / 1_000_000) * model.completion_per_m,
            5,
        )

    def route(
        self,
        task_kind: str,
        complexity_score: float,
        input_tokens: int = 86_000,
        output_tokens: int = 2_400,
        has_conflict_or_injection: bool = False,
    ) -> RoutingDecision:
        needs_frontier = (
            complexity_score >= self.complexity_threshold
            or has_conflict_or_injection
            or task_kind in {"critical_path_synthesis", "ambiguous_ownership", "escalation_plan"}
        )

        frontier_cost = self._estimate_call_cost(self.frontier_model, input_tokens, output_tokens)
        fast_cost = self._estimate_call_cost(self.fast_model, input_tokens, output_tokens)

        if needs_frontier:
            if self.budget_remaining_usd is not None and frontier_cost > self.budget_remaining_usd:
                return RoutingDecision(
                    task_kind=task_kind,
                    selected_model=self.fast_model.id,
                    selected_tier="fast",
                    escalated=False,
                    reason=(
                        f"budget cap fallback (${frontier_cost:.4f} > "
                        f"${self.budget_remaining_usd:.4f} remaining)"
                    ),
                    estimated_cost_usd=fast_cost,
                    estimated_ttft_s=self.fast_model.p95_ttft_s,
                )
            reason = (
                "adversarial/conflict signal detected"
                if has_conflict_or_injection
                else f"complexity {complexity_score:.2f} >= {self.complexity_threshold:.2f}"
            )
            return RoutingDecision(
                task_kind=task_kind,
                selected_model=self.frontier_model.id,
                selected_tier="frontier",
                escalated=True,
                reason=reason,
                estimated_cost_usd=frontier_cost,
                estimated_ttft_s=self.frontier_model.p95_ttft_s,
            )

        return RoutingDecision(
            task_kind=task_kind,
            selected_model=self.fast_model.id,
            selected_tier="fast",
            escalated=False,
            reason=f"structured extraction (complexity {complexity_score:.2f} < {self.complexity_threshold:.2f})",
            estimated_cost_usd=fast_cost,
            estimated_ttft_s=self.fast_model.p95_ttft_s,
        )


def build_pareto_frontier(
    models: list[ModelPricing],
    cache_hit_rate: float = 0.68,
    input_tokens_per_run: int = 86_000,
    output_tokens_per_run: int = 2_400,
) -> list[dict[str, Any]]:
    """Build model + tiered-router comparison points for Pareto visualization."""
    from lookahead.router.pricing import estimate_cost_per_1k_runs, simulate_tiered_router

    points: list[dict[str, Any]] = []
    for m in models:
        points.append(
            {
                "id": m.id,
                "label": m.label,
                "provider": m.provider,
                "tier": m.tier,
                "mode": "single_model",
                "cost_per_1k": estimate_cost_per_1k_runs(
                    m,
                    input_tokens_per_run=input_tokens_per_run,
                    output_tokens_per_run=output_tokens_per_run,
                    cache_hit_rate=cache_hit_rate,
                ),
                "p95_ttft_s": m.p95_ttft_s,
                "pass_rate": round(m.eval_pass_rate * 100.0, 1),
            }
        )

    fast_by_id = {m.id: m for m in models if m.tier == "fast"}
    frontier_by_id = {m.id: m for m in models if m.tier == "frontier"}

    pairs = [
        ("google/gemini-2.5-flash-lite", "anthropic/claude-sonnet-4.6", "LookAhead Auto (Flash Lite -> Sonnet 4.6)"),
        ("openai/gpt-4.1-mini", "openai/gpt-5", "LookAhead Auto (GPT-4.1 Mini -> GPT-5)"),
        ("anthropic/claude-haiku-4.5", "anthropic/claude-sonnet-4.6", "LookAhead Auto (Haiku 4.5 -> Sonnet 4.6)"),
    ]
    for fast_id, front_id, label in pairs:
        if fast_id in fast_by_id and front_id in frontier_by_id:
            sim = simulate_tiered_router(
                fast_by_id[fast_id],
                frontier_by_id[front_id],
                escalation_rate=0.333,
                cache_hit_rate=cache_hit_rate,
                input_tokens_per_run=input_tokens_per_run,
                output_tokens_per_run=output_tokens_per_run,
            )
            points.append(
                {
                    "id": f"router:{fast_id}->{front_id}",
                    "label": label,
                    "provider": "LookAhead Router",
                    "tier": "tiered",
                    "mode": "tiered_router",
                    "cost_per_1k": sim["tiered_cost_per_1k"],
                    "p95_ttft_s": sim["tiered_p95_ttft_s"],
                    "pass_rate": round(sim["tiered_pass_rate"] * 100.0, 1),
                    "savings_vs_frontier_pct": sim["savings_pct"],
                }
            )

    return points
