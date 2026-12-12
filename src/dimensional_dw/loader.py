"""Transactional star-schema warehouse loader with SCD Type 1, SCD Type 2, and rollback."""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Sequence

logger = logging.getLogger(__name__)

END_OF_TIME = "9999-12-31"


class WarehouseLoadError(RuntimeError):
    """Raised when a warehouse batch fails validation or transactional loading."""


@dataclass
class BatchLoadResult:
    """Metrics recorded for a single warehouse batch load."""

    batch_id: str
    batch_date: str
    scd2_inserts: int = 0
    scd2_expirations: int = 0
    scd1_upserts: int = 0
    fact_inserts: int = 0


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_hash(payload: Dict[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _read_csv(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        raise WarehouseLoadError(f"Missing batch input file: {path}")
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def initialize_warehouse(db_path: Path, sql_dir: Path | None = None) -> None:
    """Initialize star schema DDL and analytical views in SQLite."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    root_sql = sql_dir or (Path(__file__).resolve().parents[2] / "sql" / "sqlite")
    schema_sql = (root_sql / "01_schema.sql").read_text(encoding="utf-8")
    views_sql = (root_sql / "02_analytics_views.sql").read_text(encoding="utf-8")

    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(schema_sql)
        conn.executescript(views_sql)
        conn.commit()
    finally:
        conn.close()


def _ensure_date(conn: sqlite3.Connection, iso_date: str) -> int:
    dt = date.fromisoformat(iso_date)
    date_sk = int(dt.strftime("%Y%m%d"))
    quarter = (dt.month - 1) // 3 + 1
    is_weekend = 1 if dt.weekday() >= 5 else 0
    conn.execute(
        """
        INSERT OR IGNORE INTO dim_date
        (date_sk, full_date, year_num, quarter_num, month_num, month_name,
         day_of_week, is_weekend)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            date_sk,
            iso_date,
            dt.year,
            quarter,
            dt.month,
            dt.strftime("%B"),
            dt.strftime("%A"),
            is_weekend,
        ),
    )
    return date_sk


def _apply_scd2(
    conn: sqlite3.Connection,
    table: str,
    nk_col: str,
    attr_cols: Sequence[str],
    rows: List[Dict[str, object]],
    batch_date: str,
) -> tuple[int, int]:
    inserts = 0
    expirations = 0
    prev_day = (date.fromisoformat(batch_date) - timedelta(days=1)).isoformat()

    for row in rows:
        nk_val = str(row[nk_col])
        attrs = {col: row[col] for col in attr_cols}
        r_hash = _row_hash(attrs)

        current = conn.execute(
            f"""
            SELECT rowid AS _rowid, row_hash, effective_from
            FROM {table}
            WHERE {nk_col} = ? AND is_current = 1
            """,
            (nk_val,),
        ).fetchone()

        if current is not None:
            if current["row_hash"] == r_hash:
                continue  # Unchanged attribute snapshot -> idempotent no-op
            if batch_date <= current["effective_from"]:
                raise WarehouseLoadError(
                    f"SCD2 batch_date {batch_date} must follow current effective_from "
                    f"{current['effective_from']} for {nk_col}={nk_val}"
                )
            conn.execute(
                f"""
                UPDATE {table}
                SET effective_to = ?, is_current = 0
                WHERE rowid = ?
                """,
                (prev_day, current["_rowid"]),
            )
            expirations += 1

        cols = [nk_col, *attr_cols, "row_hash", "effective_from", "effective_to", "is_current"]
        placeholders = ", ".join(["?"] * len(cols))
        values = [nk_val, *[attrs[c] for c in attr_cols], r_hash, batch_date, END_OF_TIME, 1]
        conn.execute(
            f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})",
            values,
        )
        inserts += 1

    return inserts, expirations


def _apply_scd1_adjusters(
    conn: sqlite3.Connection,
    rows: List[Dict[str, str]],
) -> int:
    upserts = 0
    now = _utc_now_iso()
    for row in rows:
        adj_id = row["adjuster_id"].strip()
        if not adj_id:
            raise WarehouseLoadError("Missing adjuster_id in adjusters batch")
        conn.execute(
            """
            INSERT INTO dim_adjuster (adjuster_id, adjuster_name, region, specialty, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(adjuster_id) DO UPDATE SET
                adjuster_name = excluded.adjuster_name,
                region = excluded.region,
                specialty = excluded.specialty,
                updated_at = excluded.updated_at
            """,
            (
                adj_id,
                row["adjuster_name"].strip(),
                row["region"].strip(),
                row["specialty"].strip(),
                now,
            ),
        )
        upserts += 1
    return upserts


def _resolve_scd2_sk(
    conn: sqlite3.Connection,
    table: str,
    sk_col: str,
    nk_col: str,
    nk_val: str,
    claim_date: str,
) -> int:
    row = conn.execute(
        f"""
        SELECT {sk_col}
        FROM {table}
        WHERE {nk_col} = ?
          AND ? BETWEEN effective_from AND effective_to
        ORDER BY effective_from DESC
        LIMIT 1
        """,
        (nk_val, claim_date),
    ).fetchone()
    if row is None:
        raise WarehouseLoadError(
            f"No point-in-time dimension match in {table} for {nk_col}={nk_val} "
            f"on claim_date={claim_date}"
        )
    return int(row[sk_col])


def load_batch(db_path: Path, batch_dir: Path, batch_date: str) -> BatchLoadResult:
    """Load one chronological snapshot batch inside an atomic SQLite transaction."""
    batch_id = f"dw-{batch_date}-{uuid.uuid4().hex[:6]}"
    started_at = _utc_now_iso()
    result = BatchLoadResult(batch_id=batch_id, batch_date=batch_date)

    ph_raw = _read_csv(batch_dir / "policyholders.csv")
    pol_raw = _read_csv(batch_dir / "policies.csv")
    adj_raw = _read_csv(batch_dir / "adjusters.csv")
    clm_raw = _read_csv(batch_dir / "claims.csv")

    ph_rows: List[Dict[str, object]] = [
        {
            "policyholder_id": r["policyholder_id"].strip(),
            "full_name": r["full_name"].strip(),
            "state_code": r["state_code"].strip().upper(),
            "risk_tier": r["risk_tier"].strip(),
            "credit_band": r["credit_band"].strip(),
        }
        for r in ph_raw
    ]
    pol_rows: List[Dict[str, object]] = [
        {
            "policy_id": r["policy_id"].strip(),
            "product_line": r["product_line"].strip(),
            "coverage_limit_usd": float(r["coverage_limit_usd"]),
            "annual_premium_usd": float(r["annual_premium_usd"]),
            "underwriting_status": r["underwriting_status"].strip(),
        }
        for r in pol_raw
    ]

    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    try:
        conn.execute("BEGIN IMMEDIATE")

        ph_ins, ph_exp = _apply_scd2(
            conn,
            "dim_policyholder",
            "policyholder_id",
            ("full_name", "state_code", "risk_tier", "credit_band"),
            ph_rows,
            batch_date,
        )
        pol_ins, pol_exp = _apply_scd2(
            conn,
            "dim_policy",
            "policy_id",
            ("product_line", "coverage_limit_usd", "annual_premium_usd", "underwriting_status"),
            pol_rows,
            batch_date,
        )
        adj_ups = _apply_scd1_adjusters(conn, adj_raw)

        fact_inserts = 0
        loaded_at = _utc_now_iso()
        for clm in clm_raw:
            claim_id = clm["claim_id"].strip()
            claim_date = clm["claim_date"].strip()
            claimed_amt = float(clm["claimed_amount_usd"])
            approved_amt = float(clm["approved_amount_usd"])
            if claimed_amt < 0 or approved_amt < 0:
                raise WarehouseLoadError(
                    f"Negative claim amount in {claim_id}: claimed={claimed_amt}, "
                    f"approved={approved_amt}"
                )

            date_sk = _ensure_date(conn, claim_date)
            ph_sk = _resolve_scd2_sk(
                conn,
                "dim_policyholder",
                "policyholder_sk",
                "policyholder_id",
                clm["policyholder_id"].strip(),
                claim_date,
            )
            pol_sk = _resolve_scd2_sk(
                conn,
                "dim_policy",
                "policy_sk",
                "policy_id",
                clm["policy_id"].strip(),
                claim_date,
            )
            adj_row = conn.execute(
                "SELECT adjuster_sk FROM dim_adjuster WHERE adjuster_id = ?",
                (clm["adjuster_id"].strip(),),
            ).fetchone()
            if adj_row is None:
                raise WarehouseLoadError(f"Unknown adjuster_id: {clm['adjuster_id']}")

            conn.execute(
                """
                INSERT INTO fact_claims (
                    claim_id, claim_date_sk, claim_date, policyholder_sk, policy_sk,
                    adjuster_sk, claim_type, claim_status, claimed_amount_usd,
                    approved_amount_usd, batch_date, loaded_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(claim_id) DO UPDATE SET
                    claim_status = excluded.claim_status,
                    approved_amount_usd = excluded.approved_amount_usd,
                    loaded_at = excluded.loaded_at
                """,
                (
                    claim_id,
                    date_sk,
                    claim_date,
                    ph_sk,
                    pol_sk,
                    int(adj_row["adjuster_sk"]),
                    clm["claim_type"].strip(),
                    clm["claim_status"].strip(),
                    claimed_amt,
                    approved_amt,
                    batch_date,
                    loaded_at,
                ),
            )
            fact_inserts += 1

        result.scd2_inserts = ph_ins + pol_ins
        result.scd2_expirations = ph_exp + pol_exp
        result.scd1_upserts = adj_ups
        result.fact_inserts = fact_inserts

        conn.execute(
            """
            INSERT INTO etl_batch_audit (
                batch_id, batch_date, status, started_at, finished_at,
                scd2_inserts, scd2_expirations, scd1_upserts, fact_inserts
            )
            VALUES (?, ?, 'SUCCESS', ?, ?, ?, ?, ?, ?)
            """,
            (
                batch_id,
                batch_date,
                started_at,
                _utc_now_iso(),
                result.scd2_inserts,
                result.scd2_expirations,
                result.scd1_upserts,
                result.fact_inserts,
            ),
        )
        conn.execute("COMMIT")
        logger.info("Committed warehouse batch %s (%s)", batch_id, batch_date)
        return result
    except Exception as exc:
        conn.execute("ROLLBACK")
        err_msg = str(exc)
        logger.error("Rolled back batch %s (%s): %s", batch_id, batch_date, err_msg)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            INSERT INTO etl_batch_audit (
                batch_id, batch_date, status, started_at, finished_at, error_message
            )
            VALUES (?, ?, 'FAILED', ?, ?, ?)
            """,
            (batch_id, batch_date, started_at, _utc_now_iso(), err_msg),
        )
        conn.execute(
            """
            INSERT INTO etl_error_log (batch_id, batch_date, stage, error_message, logged_at)
            VALUES (?, ?, 'BATCH_LOAD', ?, ?)
            """,
            (batch_id, batch_date, err_msg, _utc_now_iso()),
        )
        conn.execute("COMMIT")
        if isinstance(exc, WarehouseLoadError):
            raise
        raise WarehouseLoadError(err_msg) from exc
    finally:
        conn.close()


def load_all_batches(db_path: Path, batches_dir: Path) -> List[BatchLoadResult]:
    """Initialize schema and load chronological YYYY-MM-DD batch folders."""
    initialize_warehouse(db_path)
    batch_dirs = sorted([d for d in batches_dir.iterdir() if d.is_dir()])
    results: List[BatchLoadResult] = []
    for b_dir in batch_dirs:
        results.append(load_batch(db_path, b_dir, b_dir.name))
    return results
