# Postmortem: Runaway Tool-Retry Loop (`INC-2026-11-14`)

## Summary

An upstream HTTP 502 from Apache Jira's `/rest/api/2/search` endpoint caused an early uncapped version of the LookAhead ingestion agent to retry 16 consecutive times while appending each full error payload to conversation context. The failed run burned **1,698,400 tokens** (**47.4x** a normal single sprint trace) and **$5.27** on a single unsuccessful execution before hitting context limits.

## Timeline

1. **T+00s:** Agent invoked `read_jira_sprint` with changelog expansion against Kafka `4.0.0`.
2. **T+02s:** Upstream Jira returned HTTP 502 on an oversized umbrella issue.
3. **T+03s – T+41s:** Without a consecutive-failure breaker, the agent retried the same tool call 16 times, growing per-step input context linearly (`34K -> 176.5K` tokens) and cumulative token burn quadratically (`1.70M` tokens).
4. **T+42s:** Run failed with context exhaustion and zero staged diffs.

## Root Cause

- Transient 5xx tool errors were returned to the model as ordinary tool observations without an infrastructure retry cap.
- Full raw error payloads were appended into prompt history instead of summarized error codes.
- No per-run token or dollar ceiling enforced early termination.

## Reproducible Verification

The failure mode and circuit-breaker fix are reproduced deterministically in `src/lookahead/router/runaway_sim.py` and verified in `tests/test_router_evals.py`:

| Metric | Uncapped Agent | With `StepCircuitBreaker` | Delta |
| --- | ---: | ---: | ---: |
| Steps before halt | 16 | 2 | -14 steps |
| Total tokens burned | 1,698,400 | 79,300 | **-95.3%** |
| Single-run cost (USD) | $5.27 | $0.26 | **-95.1%** |

## Action Items Completed

1. Implemented `StepCircuitBreaker` in `src/lookahead/mcp/guardrails.py` with hard limits (`max_consecutive_errors=2`, `max_steps=8`, `max_run_cost_usd=0.35`) and checkpointed early halt.
2. Refactored `src/lookahead/backtest/kafka_fetch.py` to separate `/search` discovery from bounded-concurrency per-issue changelog fetches.
3. Added regression test `test_runaway_incident_circuit_breaker_cuts_token_burn` in `tests/test_router_evals.py`.
