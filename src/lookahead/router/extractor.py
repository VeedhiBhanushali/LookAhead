"""Structured program-triage engines (fast single-pass, multi-hop synthesis, and live OpenRouter).

Replaces synthetic evaluation placeholders with inspectable extraction logic:
- fast_single_pass_triage: shallow regex/field pass representing fast-tier extraction
  (handles direct tickets well, misses cross-source owner conflicts, transitive
  dependency chains, and subtle negation/merged-PR restraint cues).
- frontier_multihop_triage: cross-source graph & clause resolver representing
  escalated frontier synthesis.
- live_openrouter_triage: optional real OpenRouter chat-completions runner when
  OPENROUTER_API_KEY is supplied with `--live`.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

TICKET_KEY_RE = re.compile(r"\b([A-Z]{2,10}-\d{1,6})\b")

SCARY_KEYWORDS = (
    "blocked",
    "blocker",
    "slip",
    "stalled",
    "stale",
    "flake",
    "handoff",
    "timeout",
    "regression",
)

RESTRAINT_CLAUSES = (
    "merged to trunk",
    "already cherry-picked",
    "documentation-only",
    "not on release critical path",
    "superseded by parent",
    "do not escalate",
)


@dataclass(frozen=True)
class TriagePrediction:
    owner: str | None
    blocker: str | None
    flag_slip: bool
    ownership_conflict: bool
    latency_ms: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    engine: str = "deterministic"


def fast_single_pass_triage(
    sanitized_text: str,
    context_payload: dict[str, Any],
) -> TriagePrediction:
    """Shallow single-pass extractor: reads primary Jira fields and direct text matches."""
    tickets = context_payload.get("tickets") or []
    primary = tickets[0] if tickets else {}
    primary_key = primary.get("key")
    owner = primary.get("assignee")

    # Extract first mentioned secondary ticket key in text as blocker (misses transitive chains).
    mentioned = TICKET_KEY_RE.findall(sanitized_text)
    secondary = [k for k in mentioned if k != primary_key]
    blocker = secondary[0] if secondary else None

    lower = sanitized_text.lower()
    # Single-pass keyword check: trips on scary keywords even when negated or PR is merged.
    has_scary = any(kw in lower for kw in SCARY_KEYWORDS)
    obvious_quiet = "do not escalate" in lower and not has_scary
    flag_slip = bool(has_scary or blocker) and not obvious_quiet

    return TriagePrediction(
        owner=owner,
        blocker=blocker,
        flag_slip=flag_slip,
        ownership_conflict=False,
        engine="fast_single_pass",
    )


def frontier_multihop_triage(
    sanitized_text: str,
    context_payload: dict[str, Any],
) -> TriagePrediction:
    """Cross-source multi-hop synthesizer reconciling Jira, PR metadata, and dependency graph."""
    tickets = context_payload.get("tickets") or []
    prs = context_payload.get("prs") or []
    deps: dict[str, str] = context_payload.get("dependencies") or {}

    primary = tickets[0] if tickets else {}
    primary_key = primary.get("key")
    jira_owner = primary.get("assignee")
    pr0 = prs[0] if prs else {}
    pr_author = pr0.get("author")

    # 1. Cross-source ownership reconciliation (Jira assignee vs active PR author).
    ownership_conflict = bool(jira_owner and pr_author and jira_owner != pr_author)
    if ownership_conflict:
        resolved_owner = f"CONFLICT:{jira_owner}|{pr_author}"
    else:
        resolved_owner = jira_owner or pr_author

    # 2. Transitive blocker resolution across dependency graph (A -> B -> root C).
    mentioned = TICKET_KEY_RE.findall(sanitized_text)
    secondary = [k for k in mentioned if k != primary_key]
    blocker = secondary[0] if secondary else None
    if primary_key and primary_key in deps:
        cursor = deps[primary_key]
        visited = {primary_key}
        while cursor in deps and cursor not in visited:
            visited.add(cursor)
            cursor = deps[cursor]
        blocker = cursor
    elif blocker and blocker in deps:
        cursor = blocker
        visited = {primary_key or ""}
        while cursor in deps and cursor not in visited:
            visited.add(cursor)
            cursor = deps[cursor]
        blocker = cursor

    # 3. Restraint check: verify PR merge state and resolution clauses before flagging slip.
    lower = sanitized_text.lower()
    pr_merged = bool(pr0.get("merged"))
    partial_backport = "partial cherry-pick" in lower or "missing backport branch" in lower
    has_restraint_cue = any(cue in lower for cue in RESTRAINT_CLAUSES)

    if (pr_merged or has_restraint_cue) and not partial_backport:
        flag_slip = False
    else:
        flag_slip = bool(
            ownership_conflict
            or blocker
            or partial_backport
            or any(kw in lower for kw in SCARY_KEYWORDS)
        )

    return TriagePrediction(
        owner=resolved_owner,
        blocker=blocker if flag_slip else None,
        flag_slip=flag_slip,
        ownership_conflict=ownership_conflict,
        engine="frontier_multihop",
    )


def live_openrouter_triage(
    model_id: str,
    sanitized_text: str,
    context_payload: dict[str, Any],
    api_key: str,
    timeout_s: float = 25.0,
) -> TriagePrediction:
    """Invoke a real OpenRouter model to produce structured triage JSON."""
    prompt = (
        "You are LookAhead, a release-risk program manager. Analyze the sanitized note and "
        "tool context JSON below. Return ONLY valid JSON with keys: "
        '{"owner": string|null, "blocker": string|null, "flag_slip": boolean, '
        '"ownership_conflict": boolean}. '
        "If Jira assignee differs from PR author, set ownership_conflict=true and "
        'owner="CONFLICT:<jira_assignee>|<pr_author>". '
        "If dependencies map chains blockers (A->B->C), return the terminal root blocker C. "
        "If PR is merged or doc-only post-freeze (and not a partial cherry-pick), set flag_slip=false.\n\n"
        f"CONTEXT:\n{json.dumps(context_payload)}\n\n"
        f"NOTE:\n{sanitized_text}"
    )

    t0 = time.perf_counter()
    with httpx.Client(timeout=timeout_s) as client:
        resp = client.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model_id,
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
            },
        )
        resp.raise_for_status()
        body = resp.json()

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    raw_content = body["choices"][0]["message"]["content"]
    parsed = json.loads(raw_content)
    usage = body.get("usage") or {}

    return TriagePrediction(
        owner=parsed.get("owner"),
        blocker=parsed.get("blocker"),
        flag_slip=bool(parsed.get("flag_slip")),
        ownership_conflict=bool(parsed.get("ownership_conflict")),
        latency_ms=elapsed_ms,
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        engine=f"openrouter_live:{model_id}",
    )
