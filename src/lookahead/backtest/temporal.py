"""Zero-leakage point-in-time feature reconstruction from Jira changelogs.

For any release cutoff T_cutoff = release_date - horizon_days, every ticket
attribute (fix versions, status, assignee, priority, PR links, activity age)
is unwound from current state back to T_cutoff so post-cutoff edits cannot
leak into feature vectors.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

PRIORITY_RANK = {
    "Trivial": 0,
    "Minor": 1,
    "Major": 2,
    "Critical": 3,
    "Blocker": 4,
}

FEATURE_NAMES = [
    "age_days",
    "days_since_activity",
    "is_unassigned",
    "status_in_progress",
    "status_patch_available",
    "status_reopened",
    "priority_rank",
    "prior_deferrals",
    "reopen_count",
    "assignee_churn",
    "status_transitions",
    "has_linked_pr",
    "pr_age_days",
    "component_count",
    "is_feature_or_improvement",
    "is_kip",
    "horizon_days",
]


@dataclass(frozen=True)
class TicketSnapshot:
    key: str
    release: str
    horizon_days: int
    cutoff_date: str
    release_date: str
    summary: str
    status_at_cutoff: str
    assignee_at_cutoff: str | None
    priority_at_cutoff: str
    components: list[str]
    slipped: int
    slip_reason: str
    features: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_iso(ts: str) -> datetime:
    cleaned = ts.strip()
    if len(cleaned) == 10:
        return datetime.strptime(cleaned, "%Y-%m-%d")
    return datetime.strptime(cleaned[:19], "%Y-%m-%dT%H:%M:%S")


def reconstruct_state_at_cutoff(issue: dict[str, Any], cutoff_dt: datetime) -> dict[str, Any]:
    """Unwind post-cutoff changelog mutations to recover exact state at cutoff_dt."""
    cutoff_iso = cutoff_dt.strftime("%Y-%m-%dT%H:%M:%S")
    changelog: list[dict[str, Any]] = issue.get("changelog") or []

    fix_versions = set(issue.get("fix_versions") or [])
    status = issue.get("status") or "Open"
    assignee = issue.get("assignee")
    priority = issue.get("priority") or "Major"

    # Reverse-replay events strictly after cutoff_dt to recover state at cutoff_dt.
    for ev in reversed(changelog):
        if ev["ts"] <= cutoff_iso:
            continue
        field = ev["field"]
        from_val = ev.get("from")
        to_val = ev.get("to")
        if field == "Fix Version":
            if to_val:
                fix_versions.discard(to_val)
            if from_val:
                fix_versions.add(from_val)
        elif field == "status":
            if from_val:
                status = from_val
        elif field == "assignee":
            assignee = from_val
        elif field == "priority":
            if from_val:
                priority = from_val

    events_before = [ev for ev in changelog if ev["ts"] <= cutoff_iso]

    prior_deferrals = sum(
        1 for ev in events_before if ev["field"] == "Fix Version" and ev.get("from")
    )
    reopen_count = sum(
        1 for ev in events_before if ev["field"] == "status" and ev.get("to") == "Reopened"
    )
    assignee_churn = sum(1 for ev in events_before if ev["field"] == "assignee")
    status_transitions = sum(1 for ev in events_before if ev["field"] == "status")

    pr_events = [ev for ev in events_before if ev["field"] == "pr_link"]
    has_linked_pr = bool(pr_events) or status == "Patch Available"
    if pr_events:
        first_pr_dt = _parse_iso(pr_events[0]["ts"])
        pr_age_days = max(0.0, (cutoff_dt - first_pr_dt).total_seconds() / 86400.0)
    else:
        pr_age_days = 0.0

    created_dt = _parse_iso(issue["created"])
    last_activity_dt = _parse_iso(events_before[-1]["ts"]) if events_before else created_dt
    age_days = max(0.0, (cutoff_dt - created_dt).total_seconds() / 86400.0)
    days_since_activity = max(0.0, (cutoff_dt - last_activity_dt).total_seconds() / 86400.0)

    return {
        "fix_versions": sorted(fix_versions),
        "status": status,
        "assignee": assignee,
        "priority": priority,
        "prior_deferrals": prior_deferrals,
        "reopen_count": reopen_count,
        "assignee_churn": assignee_churn,
        "status_transitions": status_transitions,
        "has_linked_pr": has_linked_pr,
        "pr_age_days": round(pr_age_days, 2),
        "age_days": round(age_days, 2),
        "days_since_activity": round(days_since_activity, 2),
    }


def build_release_snapshots(
    dataset: dict[str, Any],
    releases: list[str],
    horizon_days: int = 90,
) -> list[TicketSnapshot]:
    """Construct point-in-time ticket snapshots for a set of releases and horizon."""
    release_dates: dict[str, str] = dataset["release_dates"]
    issues: list[dict[str, Any]] = dataset["issues"]
    snapshots: list[TicketSnapshot] = []

    for rel in releases:
        rel_date_str = release_dates.get(rel)
        if not rel_date_str:
            continue
        rel_dt = _parse_iso(rel_date_str)
        # Allow a 1-day buffer for release-day tag/close lag in Apache Jira.
        rel_end_dt = rel_dt + timedelta(days=1, hours=23, minutes=59, seconds=59)
        cutoff_dt = rel_dt - timedelta(days=horizon_days)

        for issue in issues:
            created_str = issue.get("created")
            if not created_str:
                continue
            created_dt = _parse_iso(created_str)
            if created_dt > cutoff_dt:
                continue

            resolved_str = issue.get("resolved")
            resolved_dt = _parse_iso(resolved_str) if resolved_str else None
            if resolved_dt is not None and resolved_dt <= cutoff_dt:
                # Already closed before the prediction cutoff.
                continue

            state = reconstruct_state_at_cutoff(issue, cutoff_dt)
            if rel not in state["fix_versions"]:
                continue

            # Ground-truth outcome observed strictly after release_date.
            final_versions = set(issue.get("fix_versions") or [])
            if rel not in final_versions:
                slipped = 1
                slip_reason = "deferred_from_release"
            elif resolved_dt is None or resolved_dt > rel_end_dt:
                slipped = 1
                slip_reason = "missed_release_cutoff"
            else:
                slipped = 0
                slip_reason = "shipped_on_time"

            summary = issue.get("summary") or ""
            issue_type = (issue.get("issue_type") or "").lower()
            is_feature = 1.0 if issue_type in {"improvement", "new feature", "task", "wish"} else 0.0
            is_kip = 1.0 if "kip-" in summary.lower() else 0.0
            status_norm = state["status"].lower()

            features = {
                "age_days": state["age_days"],
                "days_since_activity": state["days_since_activity"],
                "is_unassigned": 1.0 if not state["assignee"] else 0.0,
                "status_in_progress": 1.0 if status_norm == "in progress" else 0.0,
                "status_patch_available": 1.0 if status_norm == "patch available" else 0.0,
                "status_reopened": 1.0 if status_norm == "reopened" else 0.0,
                "priority_rank": float(PRIORITY_RANK.get(state["priority"], 2)),
                "prior_deferrals": float(state["prior_deferrals"]),
                "reopen_count": float(state["reopen_count"]),
                "assignee_churn": float(state["assignee_churn"]),
                "status_transitions": float(state["status_transitions"]),
                "has_linked_pr": 1.0 if state["has_linked_pr"] else 0.0,
                "pr_age_days": state["pr_age_days"],
                "component_count": float(len(issue.get("components") or [])),
                "is_feature_or_improvement": is_feature,
                "is_kip": is_kip,
                "horizon_days": float(horizon_days),
            }

            snapshots.append(
                TicketSnapshot(
                    key=issue["key"],
                    release=rel,
                    horizon_days=horizon_days,
                    cutoff_date=cutoff_dt.strftime("%Y-%m-%d"),
                    release_date=rel_date_str,
                    summary=summary,
                    status_at_cutoff=state["status"],
                    assignee_at_cutoff=state["assignee"],
                    priority_at_cutoff=state["priority"],
                    components=issue.get("components") or [],
                    slipped=slipped,
                    slip_reason=slip_reason,
                    features=features,
                )
            )

    return snapshots
