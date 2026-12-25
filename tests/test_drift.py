"""Tests for DuckDB SQL schema-drift, null-SLA, and KPI anomaly checks on real Kafka data."""

from __future__ import annotations

from pathlib import Path

import duckdb

from lookahead.drift.validator import (
    create_fault_injected_table,
    load_kafka_telemetry_db,
    run_default_drift_check,
    validate_telemetry_tables,
)

ROOT = Path(__file__).resolve().parents[1]
KAFKA_PATH = ROOT / "data/kafka_releases.json"


def test_real_kafka_420_vs_410_drift_report_and_fault_drill() -> None:
    report = run_default_drift_check(kafka_path=KAFKA_PATH)
    assert report["engine"] == "duckdb"
    assert report["rows_validated"] > 200
    assert len(report["team_breakdown"]) >= 4

    by_id = {c["id"]: c for c in report["checks"]}
    assert by_id["schema_contract"]["severity"] == "pass"
    assert by_id["kpi_pr_review_latency"]["severity"] in {"warning", "critical"}
    assert "SELECT service_team" in by_id["kpi_pr_review_latency"]["diagnostic_sql"]

    # Fault-injection drill must trip critical null-owner gate and additive schema warning.
    drill = report["fault_drill"]
    drill_by_id = {c["id"]: c for c in drill["checks"]}
    assert drill["publish_gate"] == "BLOCKED"
    assert drill_by_id["schema_contract"]["severity"] == "warning"
    assert drill_by_id["null_sla_owner_handle"]["severity"] == "critical"


def test_baseline_against_itself_clears_publish_gate() -> None:
    con = duckdb.connect(":memory:")
    load_kafka_telemetry_db(con, kafka_path=KAFKA_PATH)
    report = validate_telemetry_tables(
        con,
        baseline_table="release_telemetry_baseline",
        current_table="release_telemetry_baseline",
    )
    assert report["summary"]["critical"] == 0

    create_fault_injected_table(con, source_table="release_telemetry_baseline")
    fault = validate_telemetry_tables(
        con,
        baseline_table="release_telemetry_baseline",
        current_table="release_telemetry_fault_drill",
    )
    assert fault["publish_gate"] == "BLOCKED"
