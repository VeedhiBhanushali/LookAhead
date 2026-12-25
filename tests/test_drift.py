"""Tests for DuckDB SQL schema-drift, null-spike, and KPI anomaly validation."""

from __future__ import annotations

import duckdb

from lookahead.drift.validator import (
    build_sample_telemetry_db,
    run_default_drift_check,
    validate_telemetry_tables,
)


def test_default_drift_check_blocks_broken_batch() -> None:
    report = run_default_drift_check()
    assert report["engine"] == "duckdb"
    assert report["publish_gate"] == "BLOCKED"
    assert report["summary"]["critical"] >= 2

    by_id = {c["id"]: c for c in report["checks"]}
    assert by_id["schema_contract"]["severity"] == "warning"
    assert by_id["null_sla_owner_handle"]["severity"] == "critical"
    assert by_id["kpi_pr_review_latency"]["severity"] == "critical"
    assert "SELECT service_team" in by_id["kpi_pr_review_latency"]["diagnostic_sql"]
    assert len(report["team_breakdown"]) == 4


def test_clean_telemetry_batch_passes_publish_gate() -> None:
    con = duckdb.connect(":memory:")
    build_sample_telemetry_db(con)
    # Validating baseline against itself must clear the publish gate cleanly.
    report = validate_telemetry_tables(
        con,
        baseline_table="release_telemetry_baseline",
        current_table="release_telemetry_baseline",
    )
    assert report["publish_gate"] == "CLEAR"
    assert report["summary"]["critical"] == 0
    assert report["summary"]["warning"] == 0
