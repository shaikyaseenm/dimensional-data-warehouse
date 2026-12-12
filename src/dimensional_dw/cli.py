"""CLI entrypoint for the Dimensional Data Warehouse."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from tabulate import tabulate

from dimensional_dw.analytics import fetch_analytics_report
from dimensional_dw.loader import initialize_warehouse, load_all_batches, load_batch


def build_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser."""
    parser = argparse.ArgumentParser(description="Insurance Dimensional Warehouse CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_all = sub.add_parser("load-all")
    p_all.add_argument("--batches-dir", default="data/sample/batches")
    p_all.add_argument("--db", default="runtime/warehouse.db")

    p_one = sub.add_parser("load-batch")
    p_one.add_argument("--batch-dir", required=True)
    p_one.add_argument("--batch-date", required=True)
    p_one.add_argument("--db", default="runtime/warehouse.db")

    p_rep = sub.add_parser("report")
    p_rep.add_argument("--db", default="runtime/warehouse.db")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI main function."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    args = build_parser().parse_args(argv)
    db_path = Path(args.db)

    if args.command == "load-all":
        results = load_all_batches(db_path, Path(args.batches_dir))
        for r in results:
            print(
                f"Batch {r.batch_date} ({r.batch_id}): scd2_inserts={r.scd2_inserts}, "
                f"scd2_expirations={r.scd2_expirations}, scd1_upserts={r.scd1_upserts}, "
                f"fact_inserts={r.fact_inserts}"
            )
        return 0

    if args.command == "load-batch":
        initialize_warehouse(db_path)
        r = load_batch(db_path, Path(args.batch_dir), args.batch_date)
        print(f"Loaded {r.batch_date}: {r}")
        return 0

    if args.command == "report":
        report = fetch_analytics_report(db_path)
        for section, rows in report.items():
            print(f"\n=== {section} ({len(rows)} rows) ===")
            print(tabulate(rows, headers="keys", tablefmt="github") if rows else "Empty")
        return 0

    return 1
