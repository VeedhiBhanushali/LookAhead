"""Expanded 5-metric DORA release telemetry computed from Jira & PR histories.

Tracks Deployment Frequency, Lead Time for Changes, Change Failure Rate,
Time to Restore/Unblock, and the fifth DORA metric: Deployment Rework Rate
(deferrals, reopened regressions, and multi-PR rework cycles).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np


def _parse_iso(ts: str) -> datetime:
    cleaned = ts.strip()
    if len(cleaned) == 10:
        return datetime.strptime(cleaned, "%Y-%m-%d")
    return datetime.strptime(cleaned[:19], "%Y-%m-%dT%H:%M:%S")


def _ver_tuple(ver: str) -> tuple[int, ...]:
    parts = []
    for tok in ver.split("."):
        try:
            parts.append(int(tok))
        except ValueError:
            break
    return tuple(parts)


def compute_dora_metrics(dataset_path: Path) -> dict[str, Any]:
    """Compute per-release 5-metric DORA indicators and PR review latency."""
    dataset = json.loads(dataset_path.read_text())
    release_dates: dict[str, str] = dataset["release_dates"]
    issues: list[dict[str, Any]] = dataset["issues"]
    ordered_releases = sorted(release_dates.keys(), key=lambda r: release_dates[r])

    per_release: list[dict[str, Any]] = []
    prev_release_dt: datetime | None = None

    for rel in ordered_releases:
        rel_dt = _parse_iso(release_dates[rel])
        cadence_days = (rel_dt - prev_release_dt).days if prev_release_dt else 120
        prev_release_dt = rel_dt

        shipped = [i for i in issues if rel in (i.get("fix_versions") or [])]
        if not shipped:
            continue

        lead_times: list[float] = []
        pr_review_latencies: list[float] = []
        blocker_restore_days: list[float] = []
        rework_tickets = 0
        failed_or_reopened = 0

        for issue in shipped:
            created = _parse_iso(issue["created"]) if issue.get("created") else None
            resolved = _parse_iso(issue["resolved"]) if issue.get("resolved") else None
            changelog = issue.get("changelog") or []

            if created and resolved and resolved >= created:
                lt = (resolved - created).total_seconds() / 86400.0
                if lt <= 730:
                    lead_times.append(lt)

            reopened_events = [
                ev for ev in changelog if ev["field"] == "status" and ev.get("to") == "Reopened"
            ]
            # Count genuine forward deferrals (moved from an earlier minor version into `rel`),
            # not routine backports to maintenance patch branches.
            rel_t = _ver_tuple(rel)
            prior_removals = [
                ev
                for ev in changelog
                if ev["field"] == "Fix Version"
                and ev.get("from")
                and _ver_tuple(ev["from"]) < rel_t
            ]
            pr_events = [ev for ev in changelog if ev["field"] == "pr_link"]
            unique_prs = {ev.get("to") for ev in pr_events if ev.get("to")}

            if reopened_events:
                failed_or_reopened += 1
            if reopened_events or prior_removals or len(unique_prs) >= 2:
                rework_tickets += 1

            if pr_events and resolved:
                first_pr = _parse_iso(pr_events[0]["ts"])
                if resolved >= first_pr:
                    pr_review_latencies.append((resolved - first_pr).total_seconds() / 86400.0)

            if (issue.get("priority") in {"Blocker", "Critical"} or reopened_events) and resolved:
                start = _parse_iso(reopened_events[0]["ts"]) if reopened_events else created
                if start and resolved >= start:
                    blocker_restore_days.append((resolved - start).total_seconds() / 86400.0)

        n = len(shipped)
        weeks = max(cadence_days / 7.0, 1.0)
        per_release.append(
            {
                "release": rel,
                "release_date": release_dates[rel],
                "shipped_tickets": n,
                "release_cadence_days": cadence_days,
                "deployment_throughput_per_week": round(n / weeks, 1),
                "lead_time_p50_days": round(float(np.median(lead_times)), 1) if lead_times else 0.0,
                "lead_time_p90_days": round(float(np.percentile(lead_times, 90)), 1) if lead_times else 0.0,
                "change_failure_rate": round(failed_or_reopened / n, 4),
                "deployment_rework_rate": round(rework_tickets / n, 4),
                "time_to_restore_p50_days": (
                    round(float(np.median(blocker_restore_days)), 1) if blocker_restore_days else 0.0
                ),
                "pr_review_latency_p50_days": (
                    round(float(np.median(pr_review_latencies)), 1) if pr_review_latencies else 0.0
                ),
                "pr_review_latency_p90_days": (
                    round(float(np.percentile(pr_review_latencies, 90)), 1)
                    if pr_review_latencies
                    else 0.0
                ),
            }
        )

    latest = per_release[-1] if per_release else {}
    previous = per_release[-2] if len(per_release) >= 2 else latest

    return {
        "releases": per_release,
        "summary": {
            "latest_release": latest.get("release"),
            "previous_release": previous.get("release"),
            "lead_time_p50_days": latest.get("lead_time_p50_days", 0.0),
            "lead_time_delta_days": round(
                latest.get("lead_time_p50_days", 0.0) - previous.get("lead_time_p50_days", 0.0), 1
            ),
            "rework_rate": latest.get("deployment_rework_rate", 0.0),
            "rework_delta_pp": round(
                (latest.get("deployment_rework_rate", 0.0) - previous.get("deployment_rework_rate", 0.0))
                * 100.0,
                1,
            ),
            "change_failure_rate": latest.get("change_failure_rate", 0.0),
            "restore_p50_days": latest.get("time_to_restore_p50_days", 0.0),
            "pr_review_p50_days": latest.get("pr_review_latency_p50_days", 0.0),
            "throughput_per_week": latest.get("deployment_throughput_per_week", 0.0),
        },
    }
