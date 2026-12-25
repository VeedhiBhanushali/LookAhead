# Engineering & Product Decision Log

## ADR-01: Enforce Citation Allowlists in Code Instead of Prompts

- **Decision:** Parse every ticket key (`KAFKA-\d+`), PR reference (`PR#\d+`), and URL emitted in a proposed tracker diff and verify exact membership against the session's fetched tool payloads before enqueueing.
- **Rejected alternative:** Prompt instructions asking the model not to fabricate links, paired with post-hoc LLM-as-a-judge checks.
- **Rationale:** Under 60K–100K token traces, models still invent plausible ticket numbers when summarizing cross-team blockers. A deterministic parser makes ungrounded citations structurally impossible across model swaps (`0/150` escaped hallucinations in the golden eval suite).

## ADR-02: Unwind Jira Changelogs Backwards to Guarantee Zero Leakage

- **Decision:** Reconstruct `fix_versions`, `status`, `assignee`, `priority`, and PR links strictly at `T_cutoff = release_date - horizon_days` by unwinding post-cutoff changelog entries in reverse chronological order, and split train (`3.4.0–3.6.0`) strictly before test (`3.7.0–4.2.0`).
- **Rejected alternative:** Random 80/20 split over final Jira fields.
- **Rationale:** Current Jira fields reflect post-freeze triage, late PR links, and final fix-version changes. A random split leaks future outcomes and produces inflated metrics that collapse in production. `tests/test_temporal.py` asserts invariance under arbitrary post-cutoff mutations.

## ADR-03: Two-Stage Async Jira Fetch to Isolate Pathological Umbrella Issues

- **Decision:** Paginate `/rest/api/2/search` without `expand=changelog`, then enrich unique keys concurrently via `/rest/api/2/issue/{key}?expand=changelog` under an `asyncio.Semaphore(16)`.
- **Rejected alternative:** Requesting `expand=changelog` directly inside batch search pages.
- **Rationale:** Apache Jira Server returns HTTP 500 when a single umbrella ticket with an oversized changelog lands inside a search page. Decoupling discovery from enrichment prevents one issue from failing an entire release harvest.

## ADR-04: Route Fast Extraction Separately from Multi-Hop Risk Synthesis

- **Decision:** Execute structured extraction (~78% of trace tokens) on a fast tier (`google/gemini-2.5-flash-lite` or `anthropic/claude-haiku-4.5`) and escalate ambiguous ownership or critical-path dependency synthesis to a frontier model (`anthropic/claude-sonnet-4.6`), with an optional budget cap that gracefully degrades excess escalations.
- **Rejected alternative:** Running every agent step on a single frontier model.
- **Rationale:** Multi-step tracker runs average ~86K tokens. Tiered routing with prompt caching cuts cost per 1K runs by >55% while staying within 1 percentage point of frontier-only accuracy on the 150-case eval suite.

## ADR-05: Gate Weekly Leadership Briefs on DuckDB SQL Drift Checks

- **Decision:** Expose `check_kpi_drift` directly as an MCP tool inside the workflow so schema drift, null-rate spikes on `owner_handle`, and localized per-team PR review bottlenecks set `publish_gate = BLOCKED` and generate diagnostic SQL before any weekly brief publishes.
- **Rejected alternative:** Separate passive BI dashboard monitoring.
- **Rationale:** Sending an executive release brief built on broken upstream ETL erodes trust immediately. Detecting team-localized latency spikes (where org-wide medians still look normal) catches slippage before code freeze.
