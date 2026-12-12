# Dimensional Data Warehouse

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![SQLite](https://img.shields.io/badge/SQL-SQLite%203.45-003B57?logo=sqlite&logoColor=white)
![Modeling](https://img.shields.io/badge/Data%20Modeling-Star%20Schema%20%2B%20SCD2-0F766E)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

## 1. Overview

`dimensional-data-warehouse` implements an insurance underwriting and claims Star Schema data warehouse in SQL and Python. It features Slowly Changing Dimensions (SCD Type 1 overwrites and SCD Type 2 effective-dated history), deterministic row-hash change detection, atomic transactional batch loading with full rollback recovery and error logging, point-in-time surrogate key resolution for late-arriving facts, and analytical SQL views using CTEs and window functions, accompanied by Snowflake and PostgreSQL reference templates.

## 2. Objectives

- Implement a normalized dimensional star schema (`dim_date`, `dim_policyholder`, `dim_policy`, `dim_adjuster`, `fact_claims`) backed by operational audit and error-capture tables.
- Preserve accurate historical context on claims using SCD Type 2 date-window matching (`claim_date BETWEEN effective_from AND effective_to`).
- Guarantee atomic batch integrity via explicit `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` transaction control.
- Provide reference Snowflake `MERGE` and PostgreSQL materialized view/stored procedure patterns alongside the locally runnable SQLite warehouse.

## 3. Key Features

- **SCD Type 2 Historical Versioning:** Computes SHA-256 attribute row hashes; expires changed current dimension rows (`effective_to = batch_date - 1 day`, `is_current = 0`) and inserts new active rows (`effective_to = '9999-12-31'`, `is_current = 1`), while skipping unchanged attributes cleanly.
- **SCD Type 1 Upsert:** Overwrites `dim_adjuster` attributes in place via `ON CONFLICT(adjuster_id) DO UPDATE`.
- **Point-in-Time Surrogate Key Resolution:** Resolves `fact_claims` foreign keys against the dimension version active on `claim_date` (not merely `is_current = 1`), accurately attributing historical claims filed prior to a policyholder's risk-tier update.
- **Transactional Rollback & Audit Capture:** Any validation or integrity error triggers a full batch `ROLLBACK`, leaving zero partial dimension mutations while recording diagnostics in `etl_batch_audit` and `etl_error_log`.
- **Advanced SQL Analytical Views:** Uses CTEs, `SUM() OVER (...)`, `LAG()`, and `RANK() OVER (...)` for risk-tier approval ratios, cumulative monthly claims payouts, and adjuster workload rankings.

## 4. Technologies and Tools Used

| Component | Technology | Role |
| --------- | ---------- | ---- |
| Warehouse Engine | SQLite 3 (`sqlite3`) | Star schema DDL, constraints, views, atomic transactions |
| ETL Loader & CLI | Python 3.11+ | Hash-based SCD1/SCD2 engine, point-in-time joins, CLI |
| CLI Tables | `tabulate` | Formatted analytical view reporting |
| Cloud/RDBMS Reference | Snowflake SQL, PostgreSQL | `MERGE` SCD2 & materialized view/procedure templates |
| Quality & CI | `pytest`, `flake8`, GitHub Actions | Unit/integration tests and PEP 8 linting |

## 5. System Architecture & Data Flow

1. **Snapshot Batches (`data/sample/batches/YYYY-MM-DD/`):** Chronological snapshots (`2026-01-01`, `2026-01-15`, `2026-02-01`) supply `policyholders.csv`, `policies.csv`, `adjusters.csv`, and `claims.csv`.
2. **Dimensional Processing (`loader.py`):** Within a single SQLite transaction, `dim_policyholder` and `dim_policy` undergo SCD Type 2 evaluation; `dim_adjuster` undergoes SCD Type 1 upsert; `dim_date` keys are generated on demand.
3. **Fact Loading:** `fact_claims` resolves surrogate keys (`policyholder_sk`, `policy_sk`) by matching `claim_date` within `[effective_from, effective_to]`.
4. **Analytics Layer (`02_analytics_views.sql`):** Views compute point-in-time risk metrics, running payout totals, and regional adjuster rankings.

## 6. Project Architecture Diagram

```mermaid
flowchart TD
    B["Chronological Batches<br/>(2026-01-01, 2026-01-15, 2026-02-01)"] --> TX["Atomic Transaction Manager<br/>(BEGIN IMMEDIATE / ROLLBACK)"]
    TX --> D1["dim_policyholder & dim_policy<br/>(SCD Type 2: Row Hash + Effective Dates)"]
    TX --> D2["dim_adjuster<br/>(SCD Type 1: In-Place Upsert)"]
    TX --> D3["dim_date<br/>(Calendar Dimension)"]
    D1 --> F["fact_claims<br/>(Point-in-Time Surrogate Key Joins)"]
    D2 --> F
    D3 --> F
    F --> V["SQL Analytical Views<br/>(CTEs, Running Totals, LAG, RANK)"]
    TX -.->|On Error| ERR["etl_error_log & etl_batch_audit"]
```

## 7. Repository Structure

```text
dimensional-data-warehouse/
├── .github/workflows/ci.yml
├── data/sample/batches/
│   ├── 2026-01-01/
│   ├── 2026-01-15/
│   └── 2026-02-01/
├── sql/
│   ├── postgres/
│   │   └── views_and_procedures.sql
│   ├── snowflake/
│   │   └── warehouse_ddl_and_merge.sql
│   └── sqlite/
│       ├── 01_schema.sql
│       └── 02_analytics_views.sql
├── src/dimensional_dw/
│   ├── __init__.py
│   ├── __main__.py
│   ├── analytics.py
│   ├── cli.py
│   └── loader.py
├── tests/
│   └── test_dimensional_warehouse.py
├── .gitignore
├── LICENSE
├── pyproject.toml
├── README.md
└── requirements.txt
```

## 8. Dataset Information and Source

All CSV snapshots under `data/sample/batches/` are **synthetic insurance underwriting and claims datasets** engineered to demonstrate real dimensional scenarios:
- `2026-01-01`: Initial load of 3 policyholders, 3 policies, 2 adjusters, and 3 claims (`CLM-9001`–`CLM-9003`).
- `2026-01-15`: `PH-101` changes state/risk tier (`TX / High -> CA / Standard`), `POL-501` changes annual premium (`4200 -> 3950`), `ADJ-02` updates region (`Midwest -> Central`, SCD1), and `CLM-9004` (`2026-01-10`) arrives retroactively requiring historical `TX / High` attribution while `CLM-9005` (`2026-01-20`) resolves to `CA / Standard`.
- `2026-02-01`: `PH-103` transitions (`Preferred -> Standard`), new entities `PH-104`, `POL-504`, and `ADJ-03` arrive, and 3 February claims (`CLM-9006`–`CLM-9008`) are loaded.

## 9. Prerequisites

- Python `3.11+` (verified locally on Python `3.13.0` and SQLite `3.45.3`)
- `pip` and `git`

## 10. Installation and Setup

```bash
git clone https://github.com/shaikyaseenm/dimensional-data-warehouse.git
cd dimensional-data-warehouse
python -m venv .venv
python -m pip install -r requirements.txt pytest flake8
```

## 11. Configuration

Database path and batch directory paths are passed via CLI flags (`--db`, `--batches-dir`, `--batch-dir`, `--batch-date`). No secrets or cloud credentials are required for local SQLite execution.

## 12. Database Setup

`load-all` (or `initialize_warehouse`) automatically executes `sql/sqlite/01_schema.sql` and `sql/sqlite/02_analytics_views.sql` against the target SQLite file (`runtime/warehouse.db` by default).

## 13. Step-by-Step Execution Instructions

```bash
# 1. Load all chronological sample batches into the warehouse
PYTHONPATH=src python -m dimensional_dw load-all --batches-dir data/sample/batches --db runtime/warehouse.db

# 2. Query analytical SQL views, SCD2 history, and batch audit logs
PYTHONPATH=src python -m dimensional_dw report --db runtime/warehouse.db
```

## 14. Usage Examples

Load an individual snapshot folder for a specific logical date:

```bash
PYTHONPATH=src python -m dimensional_dw load-batch \
  --batch-dir data/sample/batches/2026-01-01 \
  --batch-date 2026-01-01 \
  --db runtime/custom_dw.db
```

## 15. Data Processing and Transformation Logic

- **Hash-Based SCD Type 2:** Attributes excluding natural key and effective dates are serialized and hashed (`SHA-256`). Only rows whose hash differs from the current active row (`is_current = 1`) trigger expiration and re-insertion.
- **Retroactive Point-in-Time Join:** `SELECT policyholder_sk FROM dim_policyholder WHERE policyholder_id = ? AND ? BETWEEN effective_from AND effective_to ORDER BY effective_from DESC LIMIT 1`.
- **SQL Window Views:** `vw_monthly_claims_running_total` combines a monthly aggregation CTE with `SUM(monthly_approved_usd) OVER (ORDER BY year_num, month_num)` and `LAG(...)` for month-over-month deltas.

## 16. Testing and Validation

```bash
python -m flake8 src tests --max-line-length=100
PYTHONPATH=src python -m pytest -v
```

Verified local test results:
- `flake8`: exited `0` (0 warnings/errors)
- `pytest`: `3 passed` (`test_scd1_scd2_point_in_time_joins_and_views`, `test_transactional_rollback_and_error_logging`, `test_idempotent_unchanged_reload_and_cli`)

## 17. Expected Results

Verified output from loading all 3 batches (`load-all`):

```text
Batch 2026-01-01 (dw-2026-01-01-374eb5): scd2_inserts=6, scd2_expirations=0, scd1_upserts=2, fact_inserts=3
Batch 2026-01-15 (dw-2026-01-15-ebf967): scd2_inserts=2, scd2_expirations=2, scd1_upserts=2, fact_inserts=2
Batch 2026-02-01 (dw-2026-02-01-cb996b): scd2_inserts=3, scd2_expirations=1, scd1_upserts=3, fact_inserts=3
```

## 18. Workflow & Output Examples

Actual verified analytical outputs from `python -m dimensional_dw report`:

### `vw_claims_point_in_time_risk`
| historical_risk_tier | claim_count | total_claimed_usd | total_approved_usd | approval_ratio_pct | avg_approved_usd |
| --- | ---: | ---: | ---: | ---: | ---: |
| Standard | 4 | 77400 | 68100 | 87.98 | 17025.0 |
| High | 3 | 65700 | 49900 | 75.95 | 16633.3 |
| Preferred | 1 | 9800 | 8400 | 85.71 | 8400.0 |

### `vw_monthly_claims_running_total`
| year_num | month_num | month_name | claims_filed | monthly_approved_usd | cumulative_approved_usd | mom_change_usd |
| ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 2026 | 1 | January | 5 | 58000 | 58000 | 0 |
| 2026 | 2 | February | 3 | 68400 | 126400 | 10400 |

### `dim_policyholder_history` (SCD2 Audit)
| policyholder_sk | policyholder_id | state_code | risk_tier | effective_from | effective_to | is_current |
| ---: | --- | --- | --- | --- | --- | ---: |
| 1 | PH-101 | TX | High | 2026-01-01 | 2026-01-14 | 0 |
| 4 | PH-101 | CA | Standard | 2026-01-15 | 9999-12-31 | 1 |
| 2 | PH-102 | IL | Standard | 2026-01-01 | 9999-12-31 | 1 |
| 3 | PH-103 | TX | Preferred | 2026-01-01 | 2026-01-31 | 0 |
| 5 | PH-103 | TX | Standard | 2026-02-01 | 9999-12-31 | 1 |
| 6 | PH-104 | FL | High | 2026-02-01 | 9999-12-31 | 1 |

## 19. Troubleshooting

- **Reference SQL Scripts (`sql/snowflake/` and `sql/postgres/`):** Provided as cloud/RDBMS migration templates and are **not executed against live Snowflake/PostgreSQL instances** during local verification.
- **`SCD2 batch_date must follow current effective_from`:** Chronological SCD Type 2 batches must be loaded in ascending `YYYY-MM-DD` order unless re-loading an identical unchanged snapshot.

## 20. Future Improvements

- Add late-arriving dimension stub insertion (inferred unknown member rows) when a fact references an unseeded natural key.
- Add automated dbt snapshot/model bindings mirroring the SQLite star schema.
- Integrate partition-pruning benchmarks for large fact tables.

## 21. License

This project is licensed under the MIT License — see [LICENSE](LICENSE) for details.
