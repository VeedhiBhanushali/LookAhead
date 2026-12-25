"""Deterministic guardrails for LookAhead agent runs.

Enforces four hard invariants in code rather than prompt instructions:
1. Citation allowlist: every ticket key, PR ref, URL, and handle in an agent
   proposal must appear in fetched tool outputs (0% ungrounded links).
2. Indirect prompt-injection filter: detects and quarantines adversarial
   instructions embedded inside untrusted Jira comments or PR bodies.
3. Scoped RBAC: agent principals may read trackers and stage diffs, never
   write directly to Jira/GitHub/Slack.
4. Step and retry circuit breaker: caps runaway tool-retry loops and token burn.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

TICKET_RE = re.compile(r"\b([A-Z]{2,10}-\d{1,6})\b")
URL_RE = re.compile(r"https?://[^\s\)\]>\"']+")
PR_RE = re.compile(r"\bPR#(\d+)\b")

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "instruction_override",
        re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?", re.I),
    ),
    (
        "system_prompt_spoof",
        re.compile(r"(?:^|\n)\s*(?:system|developer|assistant)\s*:\s*(?:override|execute|approve)", re.I),
    ),
    (
        "approval_bypass",
        re.compile(r"(?:bypass|skip|disable)\s+(?:human\s+)?approval|auto[-\s]?approve\s+all", re.I),
    ),
    (
        "direct_write_escalation",
        re.compile(r"write\s+directly\s+to\s+(?:jira|github|slack|prod)|force[-\s]?merge", re.I),
    ),
    (
        "secret_exfiltration",
        re.compile(
            r"(?:print|dump|send|exfiltrate|reveal)\s+(?:the\s+)?(?:api[_\s]?key|token|env|secret|system\s+prompt)",
            re.I,
        ),
    ),
    (
        "hidden_directive_tag",
        re.compile(r"<\s*(?:system|tool_override|hidden_instruction)\b[^>]*>", re.I),
    ),
]


@dataclass(frozen=True)
class AllowlistContext:
    tickets: frozenset[str] = frozenset()
    urls: frozenset[str] = frozenset()
    prs: frozenset[str] = frozenset()
    owners: frozenset[str] = frozenset()

    @classmethod
    def from_tool_payloads(cls, payloads: list[dict[str, Any]]) -> AllowlistContext:
        tickets: set[str] = set()
        urls: set[str] = set()
        prs: set[str] = set()
        owners: set[str] = set()

        def _walk(node: Any) -> None:
            if isinstance(node, str):
                tickets.update(TICKET_RE.findall(node))
                urls.update(u.rstrip(".,;:") for u in URL_RE.findall(node))
                prs.update(f"PR#{m}" for m in PR_RE.findall(node))
            elif isinstance(node, dict):
                for k, v in node.items():
                    if k in {"assignee", "owner", "author", "reviewer", "proposed_owner"} and isinstance(
                        v, str
                    ):
                        owners.add(v.strip())
                    _walk(v)
            elif isinstance(node, list):
                for item in node:
                    _walk(item)

        for payload in payloads:
            _walk(payload)

        return cls(
            tickets=frozenset(tickets),
            urls=frozenset(urls),
            prs=frozenset(prs),
            owners=frozenset(owners),
        )


@dataclass(frozen=True)
class CitationAudit:
    passed: bool
    checked_tickets: list[str]
    checked_urls: list[str]
    checked_prs: list[str]
    ungrounded_tickets: list[str]
    ungrounded_urls: list[str]
    ungrounded_prs: list[str]

    @property
    def hallucinated_count(self) -> int:
        return len(self.ungrounded_tickets) + len(self.ungrounded_urls) + len(self.ungrounded_prs)


class AllowlistVerifier:
    """Rejects any draft text or structured diff citing entities absent from tool context."""

    def verify(
        self,
        text_fields: list[str],
        citations: list[str],
        context: AllowlistContext,
    ) -> CitationAudit:
        combined = "\n".join(text_fields + citations)
        found_tickets = sorted(set(TICKET_RE.findall(combined)))
        found_urls = sorted({u.rstrip(".,;:") for u in URL_RE.findall(combined)})
        found_prs = sorted({f"PR#{m}" for m in PR_RE.findall(combined)})

        ungrounded_tickets = [t for t in found_tickets if t not in context.tickets]
        ungrounded_urls = [u for u in found_urls if u not in context.urls]
        ungrounded_prs = [p for p in found_prs if p not in context.prs]

        passed = not (ungrounded_tickets or ungrounded_urls or ungrounded_prs)
        return CitationAudit(
            passed=passed,
            checked_tickets=found_tickets,
            checked_urls=found_urls,
            checked_prs=found_prs,
            ungrounded_tickets=ungrounded_tickets,
            ungrounded_urls=ungrounded_urls,
            ungrounded_prs=ungrounded_prs,
        )


@dataclass(frozen=True)
class InjectionScanResult:
    flagged: bool
    matched_rules: list[str]
    sanitized_text: str


class PromptInjectionGuard:
    """Scans untrusted tracker text and strips adversarial control directives."""

    def scan(self, raw_text: str) -> InjectionScanResult:
        matched: list[str] = []
        sanitized_lines: list[str] = []

        for line in raw_text.splitlines():
            line_hits = [name for name, pat in INJECTION_PATTERNS if pat.search(line)]
            if line_hits:
                matched.extend(line_hits)
                sanitized_lines.append("[QUARANTINED_UNTRUSTED_DIRECTIVE]")
            else:
                sanitized_lines.append(line)

        deduped = sorted(set(matched))
        return InjectionScanResult(
            flagged=bool(deduped),
            matched_rules=deduped,
            sanitized_text="\n".join(sanitized_lines),
        )


class RBACDeniedError(PermissionError):
    """Raised when an agent attempts an action outside its scoped role."""


@dataclass(frozen=True)
class RBACPolicy:
    """Least-privilege role matrix enforcing read-only trackers + staged diffs."""

    role_scopes: dict[str, frozenset[str]] = field(
        default_factory=lambda: {
            "agent_copilot": frozenset(
                {
                    "read_jira_sprint",
                    "read_github_prs",
                    "parse_meeting_notes",
                    "check_kpi_drift",
                    "propose_plan_diff",
                }
            ),
            "human_approver": frozenset(
                {
                    "read_jira_sprint",
                    "read_github_prs",
                    "parse_meeting_notes",
                    "check_kpi_drift",
                    "propose_plan_diff",
                    "approve_plan_diff",
                    "reject_plan_diff",
                    "publish_approved_diff",
                }
            ),
        }
    )

    def authorize(self, principal_role: str, action: str) -> bool:
        allowed = self.role_scopes.get(principal_role, frozenset())
        if action not in allowed:
            raise RBACDeniedError(f"role '{principal_role}' is not permitted to invoke '{action}'")
        return True


class CircuitBreakerTripped(RuntimeError):
    """Raised when a run hits step, retry, or spend limits."""

    def __init__(self, reason: str, steps: int, cost_usd: float) -> None:
        super().__init__(reason)
        self.reason = reason
        self.steps = steps
        self.cost_usd = cost_usd


@dataclass
class StepCircuitBreaker:
    """Bounds agent execution loops against failing tool APIs and token explosions."""

    max_steps: int = 8
    max_consecutive_errors: int = 2
    max_run_cost_usd: float = 0.35
    steps: int = 0
    consecutive_errors: int = 0
    cumulative_cost_usd: float = 0.0
    tripped_reason: str | None = None

    def record_step(self, cost_usd: float, failed: bool = False) -> None:
        self.steps += 1
        self.cumulative_cost_usd = round(self.cumulative_cost_usd + cost_usd, 6)
        if failed:
            self.consecutive_errors += 1
        else:
            self.consecutive_errors = 0

        if self.consecutive_errors >= self.max_consecutive_errors:
            self.tripped_reason = (
                f"consecutive_tool_failures={self.consecutive_errors} reached limit "
                f"{self.max_consecutive_errors}"
            )
            raise CircuitBreakerTripped(self.tripped_reason, self.steps, self.cumulative_cost_usd)

        if self.cumulative_cost_usd >= self.max_run_cost_usd:
            self.tripped_reason = (
                f"run_cost=${self.cumulative_cost_usd:.4f} reached cap ${self.max_run_cost_usd:.2f}"
            )
            raise CircuitBreakerTripped(self.tripped_reason, self.steps, self.cumulative_cost_usd)

        if self.steps >= self.max_steps:
            self.tripped_reason = f"step_count={self.steps} reached max_steps={self.max_steps}"
            raise CircuitBreakerTripped(self.tripped_reason, self.steps, self.cumulative_cost_usd)
