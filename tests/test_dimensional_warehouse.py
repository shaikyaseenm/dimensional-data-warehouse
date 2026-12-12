"""Tests for SCD1, SCD2, point-in-time joins, analytics views, and rollback."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from dimensional_dw.analytics import fetch_analytics_report
from dimensional_dw.cli import main
from dimensional_dw.loader import (
    WarehouseLoadError,
    initialize_warehouse,
    load_all_batches,
    load_batch,
)


def test_scd1_scd2_point_in_time_joins_and_views(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    db_path = tmp_path / "dw.db"
    batches_dir = repo_root / "data" / "sample" / "batches"

    results = load_all_batches(db_path, batches_dir)
    assert [r.batch_date for r in results] == ["2026-01-01", "2026-01-15", "2026-02-01"]
    assert results[0].scd2_inserts == 6  # 3 policyholders + 3 policies
    assert results[1].scd2_expirations == 2  # PH-101 and POL-501 expired
    assert results[1].scd2_inserts == 2  # PH-101 and POL-501 new versions

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        # Verify SCD2 history for PH-101
        ph101_versions = conn.execute(
            """
            SELECT state_code, risk_tier, effective_from, effective_to, is_current
            FROM dim_policyholder
            WHERE policyholder_id = 'PH-101'
            ORDER BY effective_from
            """
        ).fetchall()
        assert len(ph101_versions) == 2
        assert ph101_versions[0]["state_code"] == "TX"
        assert ph101_versions[0]["risk_tier"] == "High"
        assert ph101_versions[0]["effective_to"] == "2026-01-14"
        assert ph101_versions[0]["is_current"] == 0
        assert ph101_versions[1]["state_code"] == "CA"
        assert ph101_versions[1]["risk_tier"] == "Standard"
        assert ph101_versions[1]["effective_to"] == "9999-12-31"
        assert ph101_versions[1]["is_current"] == 1

        # Verify point-in-time surrogate key join:
        # CLM-9004 (2026-01-10, loaded in 2026-01-15 batch) must match TX/High!
        # CLM-9005 (2026-01-20) must match CA/Standard!
        c9004 = conn.execute(
            """
            SELECT ph.state_code, ph.risk_tier, p.annual_premium_usd
            FROM fact_claims f
            JOIN dim_policyholder ph ON f.policyholder_sk = ph.policyholder_sk
            JOIN dim_policy p ON f.policy_sk = p.policy_sk
            WHERE f.claim_id = 'CLM-9004'
            """
        ).fetchone()
        assert c9004["state_code"] == "TX"
        assert c9004["risk_tier"] == "High"
        assert c9004["annual_premium_usd"] == 4200.0

        c9005 = conn.execute(
            """
            SELECT ph.state_code, ph.risk_tier, p.annual_premium_usd
            FROM fact_claims f
            JOIN dim_policyholder ph ON f.policyholder_sk = ph.policyholder_sk
            JOIN dim_policy p ON f.policy_sk = p.policy_sk
            WHERE f.claim_id = 'CLM-9005'
            """
        ).fetchone()
        assert c9005["state_code"] == "CA"
        assert c9005["risk_tier"] == "Standard"
        assert c9005["annual_premium_usd"] == 3950.0

        # Verify SCD1 overwrite on ADJ-02 (single row, updated region Central)
        adj02 = conn.execute(
            "SELECT region FROM dim_adjuster WHERE adjuster_id = 'ADJ-02'"
        ).fetchall()
        assert len(adj02) == 1
        assert adj02[0]["region"] == "Central"
    finally:
        conn.close()

    report = fetch_analytics_report(db_path)
    assert len(report["vw_claims_point_in_time_risk"]) == 3
    assert len(report["vw_monthly_claims_running_total"]) == 2
    assert len(report["vw_adjuster_workload_rank"]) == 3


def test_transactional_rollback_and_error_logging(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    db_path = tmp_path / "dw_rollback.db"
    initialize_warehouse(db_path)

    good_batch = repo_root / "data" / "sample" / "batches" / "2026-01-01"
    load_batch(db_path, good_batch, "2026-01-01")

    # Stage a corrupted batch introducing a new policyholder + negative claim amount
    bad_dir = tmp_path / "bad_batch"
    shutil.copytree(repo_root / "data" / "sample" / "batches" / "2026-02-01", bad_dir)
    claims_file = bad_dir / "claims.csv"
    claims_file.write_text(
        "claim_id,claim_date,policyholder_id,policy_id,adjuster_id,claim_type,"
        "claim_status,claimed_amount_usd,approved_amount_usd\n"
        "CLM-BAD,2026-02-10,PH-104,POL-504,ADJ-03,Cyber,Open,-500,0\n",
        encoding="utf-8",
    )

    with pytest.raises(WarehouseLoadError, match="Negative claim amount"):
        load_batch(db_path, bad_dir, "2026-02-01")

    # Confirm PH-104 was NOT partially committed due to full transaction rollback
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        ph104 = conn.execute(
            "SELECT * FROM dim_policyholder WHERE policyholder_id = 'PH-104'"
        ).fetchall()
        assert len(ph104) == 0

        err = conn.execute("SELECT * FROM etl_error_log").fetchall()
        assert len(err) == 1
        assert "Negative claim amount" in err[0]["error_message"]

        failed_audit = conn.execute(
            "SELECT status FROM etl_batch_audit WHERE batch_date = '2026-02-01'"
        ).fetchone()
        assert failed_audit["status"] == "FAILED"
    finally:
        conn.close()


def test_idempotent_unchanged_reload_and_cli(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    db_path = tmp_path / "cli_dw.db"
    batches_dir = repo_root / "data" / "sample" / "batches"

    assert main(["load-all", "--batches-dir", str(batches_dir), "--db", str(db_path)]) == 0
    assert main(["report", "--db", str(db_path)]) == 0

    # Re-loading the final unchanged snapshot on a later effective date emits 0 SCD2 changes
    res = load_batch(db_path, batches_dir / "2026-02-01", "2026-02-15")
    assert res.scd2_inserts == 0
    assert res.scd2_expirations == 0
