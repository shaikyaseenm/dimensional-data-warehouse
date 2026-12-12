"""Warehouse analytical query helpers."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List


def fetch_analytics_report(db_path: Path) -> Dict[str, List[Dict[str, Any]]]:
    """Query analytical views and SCD2 audit summaries from SQLite."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        views = [
            "vw_claims_point_in_time_risk",
            "vw_monthly_claims_running_total",
            "vw_adjuster_workload_rank",
        ]
        report: Dict[str, List[Dict[str, Any]]] = {}
        for view in views:
            rows = conn.execute(f"SELECT * FROM {view}").fetchall()
            report[view] = [dict(r) for r in rows]

        scd2_history = conn.execute(
            """
            SELECT policyholder_sk, policyholder_id, state_code, risk_tier,
                   effective_from, effective_to, is_current
            FROM dim_policyholder
            ORDER BY policyholder_id, effective_from
            """
        ).fetchall()
        report["dim_policyholder_history"] = [dict(r) for r in scd2_history]

        batches = conn.execute(
            """
            SELECT batch_id, batch_date, status, scd2_inserts, scd2_expirations,
                   scd1_upserts, fact_inserts
            FROM etl_batch_audit
            ORDER BY started_at
            """
        ).fetchall()
        report["etl_batch_audit"] = [dict(r) for r in batches]
        return report
    finally:
        conn.close()
