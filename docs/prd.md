# LookAhead PRD

## Problem

Engineering leads and technical program managers spend roughly two hours per team each week reconciling Jira sprints, stale GitHub pull requests, and standup notes to spot release slippage early. Existing tracker bots fail in predictable ways: they hallucinate ticket IDs or PR URLs across long threads, burn 80K+ tokens per trace on frontier-only calls, or mutate live trackers without human sign-off.

## Goals

- Ingest Jira sprints, linked GitHub PRs, and meeting notes through a scoped, read-only MCP server.
- Predict release slippage 30 to 90 days before release freeze without target leakage, publishing Precision, Recall, FPR, F1, PR-AUC, and Brier calibration against a staleness baseline.
- Route structured extraction to fast models and escalate multi-hop risk synthesis selectively to frontier models, while enforcing deterministic citation, prompt-injection, RBAC, and recursion guardrails in code.
- Gate weekly leadership KPI briefs on DuckDB schema-drift and metric-anomaly checks.
- Require explicit human approval (approve, edit, or reject) with an immutable audit log before any tracker diff can publish.

## Non-Goals

- Autonomous writes to Jira, GitHub, or Slack.
- Recall-only accuracy reporting or randomly shuffled train/test splits on tracker histories.
- Live external API dependencies for read-only portfolio inspection (the web app loads precomputed telemetry JSON directly).

## Fallback State Machine

```text
INGEST (read-only MCP)
  -> SANITIZE (OWASP LLM01 indirect prompt-injection filter)
  -> VALIDATE TELEMETRY (DuckDB schema, null-SLA, and DORA drift gate)
  -> SCORE & ROUTE (temporal risk model + tiered model router + budget cap)
  -> VERIFY CITATIONS (code-level ticket/PR/URL allowlist)
  -> STAGE DIFF (human approval queue -> approve / edit / reject)
```

Failure transitions:
- Prompt injection detected: quarantine untrusted line, skip frontier escalation, log security event.
- DuckDB critical drift: set `publish_gate = BLOCKED`, emit diagnostic SQL, hold weekly brief.
- Ungrounded ticket/PR/URL detected: raise `ApprovalValidationError`, never enter approval queue.
- Consecutive tool errors (`>= 2`), `max_steps` (`>= 8`), or run cost (`>= $0.35`): trip `StepCircuitBreaker`, checkpoint fetched context, halt run.

## Release SLA Bars

| Metric | Target | Enforcement |
| --- | --- | --- |
| Ungrounded ticket / PR / URL citations | 0% | `AllowlistVerifier` in `src/lookahead/mcp/guardrails.py` |
| OWASP LLM01 indirect injection block rate | 100% | `PromptInjectionGuard` unit + 150-case eval suite |
| Direct tracker write by agent principal | Denied | `RBACPolicy` role matrix |
| Alert-fatigue ceiling on holdout backtest | Tunable threshold (`FPR` exposed) | Interactive operating slider in web UI |
| Cost reduction vs single-frontier routing | >50% per 1K runs | Tiered router + prompt-cache economics |
| Runaway retry worst-case spend cut | >85% | `StepCircuitBreaker` |
