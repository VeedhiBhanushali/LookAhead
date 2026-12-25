"""Deterministic simulation of a runaway tool-retry loop vs circuit-breaker cap.

Reproduces the failure mode documented in docs/postmortem-retry-loop.md:
an upstream Jira 502 error causes an uncapped agent to retry while appending
full tool error traces to context, producing quadratic token growth.
"""

from __future__ import annotations

from typing import Any

from lookahead.mcp.guardrails import CircuitBreakerTripped, StepCircuitBreaker


def simulate_runaway_incident(
    base_context_tokens: int = 34_000,
    retry_append_tokens: int = 9_500,
    output_tokens_per_step: int = 900,
    uncapped_retries: int = 16,
    prompt_rate_per_m: float = 3.00,
    completion_rate_per_m: float = 15.00,
    max_consecutive_errors: int = 2,
) -> dict[str, Any]:
    """Compare uncapped retry explosion against LookAhead's StepCircuitBreaker."""
    uncapped_trace: list[dict[str, Any]] = []
    uncapped_tokens = 0
    uncapped_cost = 0.0

    for step in range(1, uncapped_retries + 1):
        step_in = base_context_tokens + (step - 1) * retry_append_tokens
        step_out = output_tokens_per_step
        step_cost = (step_in / 1_000_000) * prompt_rate_per_m + (step_out / 1_000_000) * completion_rate_per_m
        uncapped_tokens += step_in + step_out
        uncapped_cost += step_cost
        uncapped_trace.append(
            {
                "step": step,
                "input_tokens": step_in,
                "output_tokens": step_out,
                "cumulative_tokens": uncapped_tokens,
                "cumulative_cost_usd": round(uncapped_cost, 4),
                "status": "http_502_retry",
            }
        )

    breaker = StepCircuitBreaker(
        max_steps=8,
        max_consecutive_errors=max_consecutive_errors,
        max_run_cost_usd=0.35,
    )
    guarded_trace: list[dict[str, Any]] = []
    guarded_tokens = 0
    guarded_cost = 0.0
    trip_reason = ""

    for step in range(1, uncapped_retries + 1):
        step_in = base_context_tokens + (step - 1) * retry_append_tokens
        step_out = output_tokens_per_step
        step_cost = (step_in / 1_000_000) * prompt_rate_per_m + (step_out / 1_000_000) * completion_rate_per_m
        guarded_tokens += step_in + step_out
        guarded_cost += step_cost
        try:
            breaker.record_step(cost_usd=step_cost, failed=True)
            guarded_trace.append(
                {
                    "step": step,
                    "input_tokens": step_in,
                    "output_tokens": step_out,
                    "cumulative_tokens": guarded_tokens,
                    "cumulative_cost_usd": round(guarded_cost, 4),
                    "status": "http_502_retry",
                }
            )
        except CircuitBreakerTripped as exc:
            trip_reason = exc.reason
            guarded_trace.append(
                {
                    "step": step,
                    "input_tokens": step_in,
                    "output_tokens": step_out,
                    "cumulative_tokens": guarded_tokens,
                    "cumulative_cost_usd": round(guarded_cost, 4),
                    "status": "circuit_breaker_halted_checkpoint_saved",
                }
            )
            break

    normal_single_run_tokens = base_context_tokens + output_tokens_per_step * 2
    explosion_multiplier = round(uncapped_tokens / normal_single_run_tokens, 1)
    token_reduction_pct = round(((uncapped_tokens - guarded_tokens) / uncapped_tokens) * 100.0, 1)
    cost_reduction_pct = round(((uncapped_cost - guarded_cost) / uncapped_cost) * 100.0, 1)

    return {
        "incident_id": "INC-2026-11-14",
        "trigger": "Apache Jira REST /search returned HTTP 502 during changelog expansion",
        "uncapped": {
            "steps": len(uncapped_trace),
            "total_tokens": uncapped_tokens,
            "total_cost_usd": round(uncapped_cost, 4),
            "explosion_vs_normal_x": explosion_multiplier,
            "trace": uncapped_trace,
        },
        "guarded": {
            "steps": len(guarded_trace),
            "total_tokens": guarded_tokens,
            "total_cost_usd": round(guarded_cost, 4),
            "trip_reason": trip_reason,
            "trace": guarded_trace,
        },
        "token_spend_reduction_pct": token_reduction_pct,
        "cost_reduction_pct": cost_reduction_pct,
    }
