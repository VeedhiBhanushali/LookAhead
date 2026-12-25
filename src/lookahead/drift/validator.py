"""DuckDB SQL schema-drift, null-SLA, and DORA KPI anomaly validator.

Loads actual Apache Kafka release histories (4.1.0 baseline vs 4.2.0 current)
into DuckDB and runs deterministic SQL checks before weekly leadership KPI
briefs publish. Also supports a fault-injection batch to test schema-drift
and null-spike blocking end-to-end.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

DEFAULT_KAFKA_PATH = Path("data/kafka_releases.json")

EXPECTED_SCHEMA: dict[str, str] = {
    "event_date": "DATE",
    "release_version": "VARCHAR",
    "service_team": "VARCHAR",
    "ticket_key": "VARCHAR",
    "pr_review_hours": "DOUBLE",
    "lead_time_hours": "DOUBLE",
    "rework_flag": "INTEGER",
    "change_failed_flag": "INTEGER",
    "owner_handle": "VARCHAR",
}

NULL_SLA_THRESHOLDS: dict[str, float] = {
    "ticket_key": 0.0,
    "release_version": 0.0,
    "owner_handle": 0.03,
    "pr_review_hours": 0.25,
}

PRIMARY_COMPONENTS = {"core", "streams", "clients", "connect", "group-coordinator"}


@dataclass(frozen=True)
class DriftCheck:
    id: str
    category: str
    title: str
    severity: str  # "pass" | "warning" | "critical"
    observed: str
    expected: str
    impact: str
    diagnostic_sql: str


def _parse_dt(ts: str) -> datetime:
    cleaned = ts.strip()
    if len(cleaned) == 10:
        return datetime.strptime(cleaned, "%Y-%m-%d")
    return datetime.strptime(cleaned[:19], "%Y-%m-%dT%H:%M:%S")


def _ver_tuple(ver: str) -> tuple[int, ...]:
    out = []
    for tok in ver.split("."):
        try:
            out.append(int(tok))
        except ValueError:
            break
    return tuple(out)


def _extract_release_rows(dataset: dict[str, Any], release: str) -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    rel_t = _ver_tuple(release)

    for issue in dataset.get("issues") or []:
        if release not in (issue.get("fix_versions") or []):
            continue
        created_str = issue.get("created")
        resolved_str = issue.get("resolved")
        created = _parse_dt(created_str) if created_str else None
        resolved = _parse_dt(resolved_str) if resolved_str else None
        changelog = issue.get("changelog") or []

        pr_events = [e for e in changelog if e["field"] == "pr_link"]
        pr_review_hrs: float | None = None
        if pr_events and resolved:
            delta_h = (resolved - _parse_dt(pr_events[0]["ts"])).total_seconds() / 3600.0
            if 0.0 <= delta_h <= 24.0 * 365.0:
                pr_review_hrs = round(delta_h, 1)

        lead_time_hrs: float | None = None
        if created and resolved and resolved >= created:
            delta_h = (resolved - created).total_seconds() / 3600.0
            if delta_h <= 24.0 * 730.0:
                lead_time_hrs = round(delta_h, 1)

        reopened = any(e["field"] == "status" and e.get("to") == "Reopened" for e in changelog)
        deferred = any(
            e["field"] == "Fix Version" and e.get("from") and _ver_tuple(e["from"]) < rel_t
            for e in changelog
        )
        unique_prs = {e.get("to") for e in pr_events if e.get("to")}
        rework_flag = 1 if (reopened or deferred or len(unique_prs) >= 2) else 0

        raw_comp = (issue.get("components") or ["core"])[0]
        team = raw_comp if raw_comp in PRIMARY_COMPONENTS else "other"

        rows.append(
            (
                (created_str or "2025-01-01")[:10],
                release,
                team,
                issue["key"],
                pr_review_hrs,
                lead_time_hrs,
                rework_flag,
                1 if reopened else 0,
                issue.get("assignee"),
            )
        )
    return rows


def load_kafka_telemetry_db(
    con: duckdb.DuckDBPyConnection,
    kafka_path: Path = DEFAULT_KAFKA_PATH,
    baseline_release: str = "4.1.0",
    current_release: str = "4.2.0",
) -> None:
    """Load real Apache Kafka release rows into DuckDB baseline and current tables."""
    dataset = json.loads(kafka_path.read_text())
    ddl = """
        (
            event_date DATE,
            release_version VARCHAR,
            service_team VARCHAR,
            ticket_key VARCHAR,
            pr_review_hours DOUBLE,
            lead_time_hours DOUBLE,
            rework_flag INTEGER,
            change_failed_flag INTEGER,
            owner_handle VARCHAR
        )
    """
    con.execute(f"CREATE OR REPLACE TABLE release_telemetry_baseline {ddl};")
    con.execute(f"CREATE OR REPLACE TABLE release_telemetry_current {ddl};")

    base_rows = _extract_release_rows(dataset, baseline_release)
    cur_rows = _extract_release_rows(dataset, current_release)

    con.executemany(
        "INSERT INTO release_telemetry_baseline VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        base_rows,
    )
    con.executemany(
        "INSERT INTO release_telemetry_current VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        cur_rows,
    )


def create_fault_injected_table(
    con: duckdb.DuckDBPyConnection,
    source_table: str = "release_telemetry_current",
    target_table: str = "release_telemetry_fault_drill",
) -> None:
    """Create a fault-injected copy simulating upstream ETL schema drift & dropped owners."""
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {target_table} AS
        SELECT
            event_date,
            release_version,
            service_team,
            ticket_key,
            pr_review_hours,
            lead_time_hours,
            rework_flag,
            change_failed_flag,
            CASE
                WHEN service_team = 'clients' THEN NULL
                ELSE owner_handle
            END AS owner_handle,
            'unmapped_etl_field' AS jira_epic_raw
        FROM {source_table};
        """
    )


def validate_telemetry_tables(
    con: duckdb.DuckDBPyConnection,
    baseline_table: str = "release_telemetry_baseline",
    current_table: str = "release_telemetry_current",
    label: str = "Apache Kafka 4.2.0 vs 4.1.0 (Live Jira Corpus)",
) -> dict[str, Any]:
    """Run schema-drift, null-SLA, and team-localized DORA anomaly assertions in DuckDB."""
    checks: list[DriftCheck] = []

    # 1. Schema contract check
    cur_schema_rows = con.execute(
        f"""
        SELECT column_name, data_type
        FROM information_schema.columns
        WHERE table_name = '{current_table}'
        ORDER BY ordinal_position
        """
    ).fetchall()
    cur_schema = {row[0]: row[1].upper() for row in cur_schema_rows}

    missing_cols = [c for c in EXPECTED_SCHEMA if c not in cur_schema]
    type_mismatches = [
        f"{c} ({cur_schema[c]} != {t})"
        for c, t in EXPECTED_SCHEMA.items()
        if c in cur_schema and cur_schema[c] != t
    ]
    extra_cols = [c for c in cur_schema if c not in EXPECTED_SCHEMA]

    if missing_cols or type_mismatches:
        schema_sev = "critical"
        observed = f"missing={missing_cols or 'none'}, type_mismatch={type_mismatches or 'none'}"
        impact = "Downstream KPI brief SQL will fail or cast metrics silently."
    elif extra_cols:
        schema_sev = "warning"
        observed = f"additive unmapped columns: {', '.join(extra_cols)}"
        impact = "Upstream ETL emitted unmapped columns; verify projection contract."
    else:
        schema_sev = "pass"
        observed = f"{len(cur_schema)}/{len(EXPECTED_SCHEMA)} columns match contract"
        impact = "All typed columns match release telemetry contract."

    checks.append(
        DriftCheck(
            id="schema_contract",
            category="schema_drift",
            title="Release telemetry column contract",
            severity=schema_sev,
            observed=observed,
            expected=f"{len(EXPECTED_SCHEMA)} typed columns (strict match)",
            impact=impact,
            diagnostic_sql=(
                f"SELECT column_name, data_type\n"
                f"FROM information_schema.columns\n"
                f"WHERE table_name = '{current_table}'\n"
                f"ORDER BY ordinal_position;"
            ),
        )
    )

    row_count = int(con.execute(f"SELECT COUNT(*) FROM {current_table}").fetchone()[0])

    # 2. Null-rate SLA checks (both org-wide and per-team localized attribution check)
    for col, max_null_rate in NULL_SLA_THRESHOLDS.items():
        if col not in cur_schema:
            continue
        null_cnt = int(
            con.execute(f"SELECT COUNT(*) FROM {current_table} WHERE {col} IS NULL").fetchone()[0]
        )
        null_rate = null_cnt / row_count if row_count > 0 else 0.0

        worst_team_null = 0.0
        worst_team_name = ""
        if col == "owner_handle" and "service_team" in cur_schema:
            wt = con.execute(
                f"""
                SELECT service_team, AVG(CASE WHEN owner_handle IS NULL THEN 1.0 ELSE 0.0 END) AS r
                FROM {current_table}
                GROUP BY service_team
                HAVING COUNT(*) >= 5
                ORDER BY r DESC
                LIMIT 1
                """
            ).fetchone()
            if wt:
                worst_team_name = str(wt[0])
                worst_team_null = float(wt[1] or 0.0)

        if null_rate > max_null_rate * 2.5 and null_rate > 0.05:
            sev = "critical"
            impact = f"Blocks owner attribution in weekly brief ({null_cnt}/{row_count} rows missing {col})."
        elif col == "owner_handle" and worst_team_null >= 0.08:
            sev = "warning"
            impact = (
                f"Localized unassigned spike on {worst_team_name} ({worst_team_null * 100:.1f}% null); "
                "verify DRI coverage before freeze."
            )
        elif null_rate > max_null_rate:
            sev = "warning"
            impact = f"Null rate on {col} exceeds SLA ({null_rate * 100:.1f}% > {max_null_rate * 100:.1f}%)."
        else:
            sev = "pass"
            impact = "Within SLA."

        if sev != "pass" or col in {"ticket_key", "owner_handle"}:
            obs = f"{null_rate * 100:.1f}% ({null_cnt}/{row_count} rows)"
            if col == "owner_handle" and worst_team_null >= 0.08:
                obs += f" · {worst_team_name}: {worst_team_null * 100:.1f}%"
            checks.append(
                DriftCheck(
                    id=f"null_sla_{col}",
                    category="null_spike",
                    title=f"Null rate on {col}",
                    severity=sev,
                    observed=obs,
                    expected=f"<= {max_null_rate * 100:.1f}% (team cap < 8%)",
                    impact=impact,
                    diagnostic_sql=(
                        f"SELECT service_team,\n"
                        f"       COUNT(*) AS rows,\n"
                        f"       SUM(CASE WHEN {col} IS NULL THEN 1 ELSE 0 END) AS null_rows,\n"
                        f"       ROUND(100.0 * AVG(CASE WHEN {col} IS NULL THEN 1.0 ELSE 0.0 END), 1) AS null_pct\n"
                        f"FROM {current_table}\n"
                        f"GROUP BY service_team\n"
                        f"ORDER BY null_pct DESC;"
                    ),
                )
            )

    # 3. Team-localized PR review latency & DORA checks against real baseline release
    team_breakdown: list[dict[str, Any]] = []
    if not missing_cols:
        team_rows = con.execute(
            f"""
            WITH cur AS (
                SELECT
                    service_team,
                    COUNT(*) AS tickets,
                    ROUND(MEDIAN(pr_review_hours), 1) AS p50_review_hrs,
                    ROUND(100.0 * AVG(rework_flag), 1) AS rework_pct,
                    ROUND(100.0 * AVG(CASE WHEN owner_handle IS NULL THEN 1.0 ELSE 0.0 END), 1) AS null_owner_pct
                FROM {current_table}
                GROUP BY service_team
            ),
            base AS (
                SELECT
                    service_team,
                    ROUND(MEDIAN(pr_review_hours), 1) AS base_p50_hrs
                FROM {baseline_table}
                GROUP BY service_team
            )
            SELECT
                cur.service_team,
                cur.tickets,
                COALESCE(cur.p50_review_hrs, 0.0),
                COALESCE(base.base_p50_hrs, 0.0),
                cur.rework_pct,
                cur.null_owner_pct
            FROM cur
            LEFT JOIN base ON cur.service_team = base.service_team
            WHERE cur.tickets >= 5
            ORDER BY cur.p50_review_hrs DESC
            """
        ).fetchall()

        team_breakdown = [
            {
                "team": str(r[0]),
                "tickets": int(r[1]),
                "p50_review_hrs": float(r[2]),
                "baseline_p50_hrs": float(r[3]),
                "rework_pct": float(r[4]),
                "null_owner_pct": float(r[5]),
            }
            for r in team_rows
        ]

        base_stats = con.execute(
            f"""
            SELECT
                MEDIAN(pr_review_hours),
                AVG(rework_flag),
                AVG(change_failed_flag)
            FROM {baseline_table}
            """
        ).fetchone()
        cur_stats = con.execute(
            f"""
            SELECT
                MEDIAN(pr_review_hours),
                AVG(rework_flag),
                AVG(change_failed_flag)
            FROM {current_table}
            """
        ).fetchone()

        base_pr_p50, base_rework, base_cfr = [float(v or 0.0) for v in base_stats]
        cur_pr_p50, cur_rework, cur_cfr = [float(v or 0.0) for v in cur_stats]

        # Find worst relative team-localized latency regression (min 5 tickets)
        worst_team = None
        worst_jump_pct = -999.0
        for row in team_breakdown:
            if row["baseline_p50_hrs"] > 0:
                jump = ((row["p50_review_hrs"] - row["baseline_p50_hrs"]) / row["baseline_p50_hrs"]) * 100.0
                if jump > worst_jump_pct:
                    worst_jump_pct = jump
                    worst_team = row

        org_delta_pct = ((cur_pr_p50 - base_pr_p50) / base_pr_p50 * 100.0) if base_pr_p50 > 0 else 0.0
        if org_delta_pct >= 50.0 or worst_jump_pct >= 120.0:
            pr_sev = "critical"
        elif org_delta_pct >= 20.0 or worst_jump_pct >= 50.0:
            pr_sev = "warning"
        else:
            pr_sev = "pass"

        worst_desc = (
            f"{worst_team['team']}: {worst_team['p50_review_hrs']:.0f}h vs {worst_team['baseline_p50_hrs']:.0f}h ({worst_jump_pct:+.0f}%)"
            if worst_team and worst_jump_pct > 25.0
            else f"{cur_pr_p50:.1f}h vs {base_pr_p50:.1f}h"
        )

        checks.append(
            DriftCheck(
                id="kpi_pr_review_latency",
                category="metric_anomaly",
                title="PR review latency p50 vs prior release",
                severity=pr_sev,
                observed=f"{cur_pr_p50:.1f}h org ({worst_desc})",
                expected=f"{base_pr_p50:.1f}h org (+/- 20%, team cap +120%)",
                impact=(
                    f"Localized review bottleneck in {worst_team['team']} masked by org-wide median."
                    if pr_sev != "pass" and worst_team
                    else "PR review turnaround healthy across all component teams."
                ),
                diagnostic_sql=(
                    f"SELECT service_team,\n"
                    f"       COUNT(*) AS tickets,\n"
                    f"       ROUND(MEDIAN(pr_review_hours), 1) AS p50_review_hrs,\n"
                    f"       ROUND(QUANTILE_CONT(pr_review_hours, 0.90), 1) AS p90_review_hrs\n"
                    f"FROM {current_table}\n"
                    f"GROUP BY service_team\n"
                    f"HAVING COUNT(*) >= 5\n"
                    f"ORDER BY p50_review_hrs DESC;"
                ),
            )
        )

        rework_delta_pp = (cur_rework - base_rework) * 100.0
        rework_sev = "critical" if rework_delta_pp >= 10.0 else ("warning" if rework_delta_pp >= 5.0 else "pass")
        checks.append(
            DriftCheck(
                id="kpi_deployment_rework",
                category="metric_anomaly",
                title="Deployment rework rate (5th DORA metric)",
                severity=rework_sev,
                observed=f"{cur_rework * 100:.1f}% ({rework_delta_pp:+.1f} pp)",
                expected=f"{base_rework * 100:.1f}% (<= +5.0 pp)",
                impact=(
                    "Elevated patch churn and release deferrals threaten freeze readiness."
                    if rework_sev != "pass"
                    else "Rework rate improved or stayed within normal release band."
                ),
                diagnostic_sql=(
                    f"SELECT service_team,\n"
                    f"       COUNT(*) AS tickets,\n"
                    f"       SUM(rework_flag) AS reworked,\n"
                    f"       ROUND(100.0 * AVG(rework_flag), 1) AS rework_pct\n"
                    f"FROM {current_table}\n"
                    f"GROUP BY service_team\n"
                    f"ORDER BY rework_pct DESC;"
                ),
            )
        )

        cfr_delta_pp = (cur_cfr - base_cfr) * 100.0
        cfr_sev = "warning" if cfr_delta_pp >= 4.0 else "pass"
        checks.append(
            DriftCheck(
                id="kpi_change_failure_rate",
                category="metric_anomaly",
                title="Change failure rate (reopened regressions)",
                severity=cfr_sev,
                observed=f"{cur_cfr * 100:.1f}% ({cfr_delta_pp:+.1f} pp)",
                expected=f"{base_cfr * 100:.1f}% (<= +4.0 pp)",
                impact="Post-resolution reopen rate stable across release train."
                if cfr_sev == "pass"
                else "Investigate elevated post-merge regressions.",
                diagnostic_sql=(
                    f"SELECT service_team, ROUND(100.0 * AVG(change_failed_flag), 1) AS cfr_pct\n"
                    f"FROM {current_table}\n"
                    f"GROUP BY service_team\n"
                    f"ORDER BY cfr_pct DESC;"
                ),
            )
        )

    critical_count = sum(1 for c in checks if c.severity == "critical")
    warning_count = sum(1 for c in checks if c.severity == "warning")
    pass_count = sum(1 for c in checks if c.severity == "pass")

    return {
        "engine": "duckdb",
        "dataset_label": label,
        "baseline_table": baseline_table,
        "current_table": current_table,
        "rows_validated": row_count,
        "publish_gate": "BLOCKED" if critical_count > 0 else ("WARN" if warning_count > 0 else "CLEAR"),
        "summary": {
            "critical": critical_count,
            "warning": warning_count,
            "passed": pass_count,
        },
        "checks": [asdict(c) for c in checks],
        "team_breakdown": team_breakdown,
    }


def run_default_drift_check(kafka_path: Path = DEFAULT_KAFKA_PATH) -> dict[str, Any]:
    """Validate real Apache Kafka 4.2.0 telemetry against 4.1.0 baseline plus ETL fault drill."""
    con = duckdb.connect(":memory:")
    load_kafka_telemetry_db(con, kafka_path=kafka_path)
    live_report = validate_telemetry_tables(
        con,
        baseline_table="release_telemetry_baseline",
        current_table="release_telemetry_current",
        label="Real Apache Kafka 4.2.0 vs 4.1.0",
    )

    create_fault_injected_table(con)
    fault_report = validate_telemetry_tables(
        con,
        baseline_table="release_telemetry_baseline",
        current_table="release_telemetry_fault_drill",
        label="Fault-Injection Drill (ETL Schema Drift + Dropped Owners)",
    )
    live_report["fault_drill"] = fault_report
    return live_report
