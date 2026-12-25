"""Fetch Apache Kafka Jira release metadata and compact issue changelogs.

Uses a two-stage strategy to stay reliable against Apache Jira Server limits:
1. Paginate lightweight `/search` pages (without changelog expansion) across
   releases 3.4.0-4.2.0.
2. Enrich unique issues concurrently via `/issue/{key}?expand=changelog`
   with bounded concurrency so oversized umbrella issues cannot fail a page.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

JIRA_BASE_URL = "https://issues.apache.org/jira"
TRAIN_RELEASES = ["3.4.0", "3.5.0", "3.6.0"]
TEST_RELEASES = ["3.7.0", "3.8.0", "3.9.0", "4.0.0", "4.1.0", "4.2.0"]
ALL_RELEASES = TRAIN_RELEASES + TEST_RELEASES

TRACKED_FIELDS = {
    "status",
    "Fix Version",
    "assignee",
    "priority",
    "resolution",
    "RemoteIssueLink",
}

PR_PATTERN = re.compile(r"(?:pull\s*request\s*#(\d+)|github\.com/apache/kafka/pull/(\d+))", re.I)


def _compact_history(raw_histories: list[dict[str, Any]]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for entry in raw_histories:
        ts = entry.get("created", "")
        if not ts:
            continue
        for item in entry.get("items", []):
            field = item.get("field", "")
            if field not in TRACKED_FIELDS:
                continue
            from_val = item.get("fromString")
            to_val = item.get("toString")
            if field == "RemoteIssueLink":
                match = PR_PATTERN.search(to_val or "")
                if not match:
                    continue
                pr_num = match.group(1) or match.group(2)
                events.append({"ts": ts[:19], "field": "pr_link", "from": None, "to": f"PR#{pr_num}"})
            else:
                events.append({"ts": ts[:19], "field": field, "from": from_val, "to": to_val})
    events.sort(key=lambda e: e["ts"])
    return events


def _compact_issue(raw: dict[str, Any], raw_histories: list[dict[str, Any]]) -> dict[str, Any]:
    fields = raw.get("fields", {})
    assignee = fields.get("assignee")
    priority = fields.get("priority")
    status = fields.get("status")
    issuetype = fields.get("issuetype")

    return {
        "key": raw["key"],
        "summary": (fields.get("summary") or "")[:180],
        "created": (fields.get("created") or "")[:19],
        "resolved": (fields.get("resolutiondate") or "")[:19] or None,
        "status": status.get("name") if isinstance(status, dict) else None,
        "priority": priority.get("name") if isinstance(priority, dict) else None,
        "issue_type": issuetype.get("name") if isinstance(issuetype, dict) else None,
        "assignee": assignee.get("displayName") if isinstance(assignee, dict) else None,
        "components": [c.get("name") for c in (fields.get("components") or []) if c.get("name")],
        "fix_versions": [v.get("name") for v in (fields.get("fixVersions") or []) if v.get("name")],
        "changelog": _compact_history(raw_histories),
    }


async def _fetch_all_async(
    target_releases: list[str],
    page_size: int,
    max_per_release: int,
    base_url: str,
    concurrency: int = 16,
) -> dict[str, Any]:
    fields = "summary,status,priority,issuetype,components,assignee,created,resolutiondate,fixVersions"
    limits = httpx.Limits(max_connections=concurrency + 4, max_keepalive_connections=concurrency)

    async with httpx.AsyncClient(timeout=30.0, limits=limits) as client:
        ver_resp = await client.get(f"{base_url}/rest/api/2/project/KAFKA/versions")
        ver_resp.raise_for_status()
        release_dates: dict[str, str] = {}
        for ver in ver_resp.json():
            name = ver.get("name")
            if name in target_releases and ver.get("releaseDate"):
                release_dates[name] = ver["releaseDate"]

        raw_by_key: dict[str, dict[str, Any]] = {}
        release_counts: dict[str, int] = {}

        for rel in target_releases:
            jql = (
                f'project = KAFKA AND (fixVersion = "{rel}" OR fixVersion WAS "{rel}") '
                f"ORDER BY created ASC"
            )
            start_at = 0
            fetched = 0
            while fetched < max_per_release:
                batch = min(page_size, max_per_release - fetched)
                resp = None
                for attempt in range(4):
                    try:
                        resp = await client.get(
                            f"{base_url}/rest/api/2/search",
                            params={
                                "jql": jql,
                                "startAt": start_at,
                                "maxResults": batch,
                                "fields": fields,
                            },
                        )
                        if resp.status_code < 500:
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(0.5 * (attempt + 1))

                if resp is None or resp.status_code >= 500:
                    # Skip pathological slice without aborting the entire harvest.
                    start_at += batch
                    fetched += batch
                    continue

                resp.raise_for_status()
                payload = resp.json()
                raw_issues = payload.get("issues", [])
                if not raw_issues:
                    break
                for raw in raw_issues:
                    raw_by_key.setdefault(raw["key"], raw)
                fetched += len(raw_issues)
                start_at += len(raw_issues)
                if start_at >= int(payload.get("total", 0)):
                    break
            release_counts[rel] = fetched

        sem = asyncio.Semaphore(concurrency)
        histories_by_key: dict[str, list[dict[str, Any]]] = {}

        async def _load_changelog(issue_key: str) -> None:
            async with sem:
                for attempt in range(2):
                    try:
                        r = await client.get(
                            f"{base_url}/rest/api/2/issue/{issue_key}",
                            params={"expand": "changelog", "fields": "key"},
                        )
                        if r.status_code == 200:
                            histories_by_key[issue_key] = (
                                (r.json().get("changelog") or {}).get("histories") or []
                            )
                            return
                        if r.status_code >= 500:
                            await asyncio.sleep(0.25 * (attempt + 1))
                            continue
                        break
                    except httpx.HTTPError:
                        await asyncio.sleep(0.25 * (attempt + 1))
                histories_by_key[issue_key] = []

        await asyncio.gather(*(_load_changelog(k) for k in raw_by_key))

    issues = [
        _compact_issue(raw_by_key[k], histories_by_key.get(k, []))
        for k in sorted(raw_by_key.keys())
    ]

    return {
        "source": f"{base_url}/projects/KAFKA",
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "train_releases": [r for r in TRAIN_RELEASES if r in release_dates],
        "test_releases": [r for r in TEST_RELEASES if r in release_dates],
        "release_dates": release_dates,
        "release_fetch_counts": release_counts,
        "total_unique_issues": len(issues),
        "issues": issues,
    }


def fetch_kafka_releases(
    output_path: Path,
    releases: list[str] | None = None,
    page_size: int = 100,
    max_per_release: int = 450,
    base_url: str = JIRA_BASE_URL,
) -> dict[str, Any]:
    """Pull release dates and compact issue histories from Apache Jira."""
    target_releases = releases or ALL_RELEASES
    dataset = asyncio.run(
        _fetch_all_async(
            target_releases=target_releases,
            page_size=page_size,
            max_per_release=max_per_release,
            base_url=base_url,
        )
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(dataset, separators=(",", ":")))
    return dataset
