# LookAhead

[![CI](https://github.com/VeedhiBhanushali/LookAhead/actions/workflows/ci.yml/badge.svg)](https://github.com/VeedhiBhanushali/LookAhead/actions/workflows/ci.yml)

Release-risk copilot and agent control plane for engineering programs.

LookAhead ingests Jira sprints, linked GitHub pull requests, and standup notes through a read-only Model Context Protocol (MCP) server, predicts release slippage 30 to 90 days before code freeze without target leakage, routes agent steps across model tiers with code-enforced guardrails, validates release telemetry in DuckDB, and gates every tracker update behind human approval.

![LookAhead Approval Queue](docs/assets/approval-queue.png)

## Why It Exists

Program leads spend hours every week stitching together Jira tickets, stale PR queues, and standup notes to catch late deliverables. Naive LLM tracker bots fail in predictable ways: they fabricate ticket or PR citations across long threads, burn 80K+ tokens per trace on frontier-only calls, or mutate live trackers without human accountability.

LookAhead enforces four invariants in code rather than prompts:

- **Mandatory human approval gate:** Agent principals have read-only tracker access and can only stage structured diffs (`owner`, `target_date`, `blocking_issue_ids`, `source_citations`) into an auditable approval queue.
- **Zero ungrounded citations:** `AllowlistVerifier` parses every ticket ID, PR reference, and URL emitted by a draft and verifies exact membership against fetched tool payloads before staging (`0` escaped hallucinated links across all 150 eval cases).
- **Zero-leakage temporal evaluation:** Historical ticket state at `T-90d`, `T-60d`, and `T-30d` is reconstructed by unwinding post-cutoff Jira changelog mutations in reverse chronological order, trained on Apache Kafka `3.4.0–3.6.0` and evaluated on unseen `3.7.0–4.2.0` releases.
- **Bounded retries and DuckDB telemetry gating:** `StepCircuitBreaker` halts consecutive tool failures before context explodes, and a DuckDB SQL validator compares real Kafka `4.2.0` vs `4.1.0` component telemetry before weekly briefs publish.

## Measured Benchmarks

All figures below are produced directly by `lookahead export-web` and verified by `pytest`.

### Apache Kafka Temporal Release-Slip Backtest (`2,605` unique issues)

Strict temporal split: trained on `3.4.0–3.6.0` (`249` point-in-time snapshots), evaluated on strictly unseen future releases `3.7.0–4.2.0` (`640` holdout snapshots across horizons), compared against a rule-based staleness baseline (`open >= 30d` without linked PR or prior deferral).

| Horizon | Holdout Tickets | Model (`τ=0.61`) | Precision | Recall | FPR | F1 | PR-AUC | Brier | vs. Staleness Rule |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `T-90d` | 456 | Calibrated GBDT | 85.0% | 68.3% | 35.6% | 75.8% | 0.831 | 0.185 | **+8.2 pts F1** |
| `T-60d` | 160 | Calibrated GBDT | 89.8% | 63.7% | 25.0% | 74.5% | 0.865 | 0.196 | **+7.9 pts F1** |
| `T-30d` | 24 | Calibrated GBDT | 76.9% | 62.5% | 37.5% | 69.0% | 0.854 | 0.203 | **+17.1 pts F1** |

Top permutation predictors on holdout releases: days since last tracker activity, unassigned status at cutoff, assignee handoff churn, and prior release deferrals. Expanded 5-metric DORA telemetry on Apache Kafka `4.2.0` measured `28.1d` lead time p50, `12.4d` PR review latency p50, `24.8%` deployment rework rate (`-2.7 pp` vs `4.1.0`), and `4.0%` change failure rate.

### Multi-Model Router & 150-Case Golden Eval Suite

Evaluated on `evals/golden_150.jsonl` using exact-match structured triage engines (`src/lookahead/router/extractor.py` — single-pass extraction vs. cross-source multi-hop conflict/dependency synthesis, plus optional `--live` OpenRouter execution) and live OpenRouter pricing (`8/8` live catalog matches):

| Policy | Exact-Match Pass Rate | Frontier Escalation | Cost / 1K Runs | Hallucinated Links | OWASP Injections Blocked |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fast Only (`gemini-2.5-flash-lite`) | 68.0% (102/150) | 0.0% | $3.95 | 0 | 25/25 (100%) |
| **LookAhead Tiered Router** | **99.3% (149/150)** | **33.3%** | **$49.21 (-60.9%)** | **0** | **25/25 (100%)** |
| Frontier Only (`claude-sonnet-4.6`) | 100.0% (150/150) | 100.0% | $125.71 | 0 | 25/25 (100%) |

Fast single-pass extraction handles direct tickets and deterministic guardrails cleanly but misses transitive blocker chains (`30/45`), cross-source Jira-vs-PR owner mismatches (`0/25`), and subtle merged-PR restraint cues (`22/30`). Escalating multi-hop synthesis recovers 47 of 48 failures while cutting cost per 1K runs by 60.9%.

### Runaway Retry-Loop Circuit Breaker (`INC-2026-11-14`)

Deterministic reproduction of an upstream Jira HTTP 502 retry loop (`src/lookahead/router/runaway_sim.py`):

- **Uncapped agent:** 16 retries, `1,698,400` tokens (`47.4x` normal trace), `$5.27` single-run cost.
- **With `StepCircuitBreaker` (`max_consecutive_errors=2`):** halted at step 2 with checkpoint saved, `79,300` tokens, `$0.26` (**-95.3% token burn**, **-95.1% cost**).

## Interface Walkthrough

### Temporal Backtest & Operating Threshold Trade-Off

Drag the operating threshold (`τ`) to inspect live Precision, Recall, FPR, F1, confusion matrix counts, reliability calibration, and real Apache Kafka Jira tickets.

![Apache Kafka Temporal Backtest](docs/assets/kafka-backtest.png)

### Multi-Model Router Economics & 150-Case Eval Matrix

Adjust fast/frontier model pairings, prompt-cache hit rates (`0%–90%`), escalation share, and budget caps over live OpenRouter pricing alongside the 150-case exact-match eval matrix.

![Multi-Model Router and Eval Matrix](docs/assets/router-evals.png)

### DuckDB SQL Telemetry & Schema Drift Guard

Loads real Apache Kafka `4.2.0` (`323` rows) vs `4.1.0` (`324` rows) release telemetry directly into DuckDB to catch component-localized PR review spikes (`group-coordinator` +254%) and unassigned-ticket drift (`clients` 9.1%), with an interactive ETL fault-injection drill and copy-ready SQL diagnostics.

![DuckDB Telemetry Drift Guard](docs/assets/drift-guard.png)

## Architecture

```text
LookAhead/
├── .github/workflows/ci.yml  # CI: ruff, pytest, tsc --noEmit, next build
├── src/lookahead/
│   ├── backtest/
│   │   ├── kafka_fetch.py    # Two-stage async Apache Jira fetcher (releases 3.4-4.2)
│   │   ├── temporal.py       # Reverse changelog unwinding for zero-leakage T-cutoff state
│   │   ├── model.py          # Calibrated GBDT & logistic predictors vs staleness baseline
│   │   └── dora.py           # 5-metric DORA release telemetry (incl. deployment rework)
│   ├── mcp/
│   │   ├── guardrails.py     # AllowlistVerifier, PromptInjectionGuard, RBAC, StepCircuitBreaker
│   │   ├── approval.py       # Human-in-the-loop diff queue & audit trail
│   │   └── server.py         # Read-only MCPServer (5 scoped tools)
│   ├── router/
│   │   ├── pricing.py        # Live OpenRouter pricing & unified whole-run economics model
│   │   ├── policy.py         # Tiered extraction/synthesis router & Pareto frontier builder
│   │   ├── extractor.py      # Single-pass, multi-hop graph, and live OpenRouter triage engines
│   │   ├── evals.py          # 150-case golden exact-match evaluation runner
│   │   └── runaway_sim.py    # Deterministic runaway-retry vs circuit-breaker simulator
│   ├── drift/
│   │   └── validator.py      # DuckDB Kafka telemetry schema, null-SLA, and DORA drift gate
│   └── cli.py                # CLI: fetch-data, run-evals, export-web, serve-mcp
├── evals/golden_150.jsonl    # 150 labeled exact-match evaluation and guardrail cases
├── data/                     # Apache Kafka changelog corpus & live OpenRouter pricing snapshot
├── docs/                     # PRD, ADR decision log, runaway-loop postmortem, screenshots
├── tests/                    # Pytest invariant, MCP integration, and DuckDB suite (17 tests)
└── web/                      # Next.js 15 + TypeScript dashboard built with AffectUI components
```

## Quickstart

### Python Backend, Tests & MCP Server

Requires Python 3.11+ (`uv` recommended):

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e ".[dev]"

# Run invariant, MCP integration, and DuckDB tests
pytest -v
ruff check src tests

# Run the 150-case golden eval suite offline (or pass --live with OPENROUTER_API_KEY)
lookahead run-evals
# OPENROUTER_API_KEY=... lookahead run-evals --live --limit 15

# Recompute backtest, DORA, evals, and DuckDB drift telemetry for the web app
lookahead export-web

# Optional: refresh live Apache Kafka Jira histories and OpenRouter pricing
lookahead fetch-data

# Run the read-only MCP server over stdio
lookahead serve-mcp
```

### Web Dashboard

The Next.js dashboard loads precomputed JSON from `web/public/data/dashboard.json` with zero external runtime dependencies.

```bash
cd web
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

## Documentation

- [1-Page Product Requirements Document](docs/prd.md)
- [Engineering & Product Decision Log](docs/decisions.md)
- [Postmortem: Runaway Tool-Retry Loop (`INC-2026-11-14`)](docs/postmortem-retry-loop.md)

## License

MIT — see [LICENSE](LICENSE).
