-- Star Schema DDL for Insurance Underwriting & Claims Analytics Warehouse

CREATE TABLE IF NOT EXISTS dim_date (
    date_sk INTEGER PRIMARY KEY, -- YYYYMMDD
    full_date TEXT NOT NULL UNIQUE,
    year_num INTEGER NOT NULL,
    quarter_num INTEGER NOT NULL,
    month_num INTEGER NOT NULL,
    month_name TEXT NOT NULL,
    day_of_week TEXT NOT NULL,
    is_weekend INTEGER NOT NULL CHECK (is_weekend IN (0, 1))
);

-- SCD Type 2 Dimension: Policyholders
CREATE TABLE IF NOT EXISTS dim_policyholder (
    policyholder_sk INTEGER PRIMARY KEY AUTOINCREMENT,
    policyholder_id TEXT NOT NULL,
    full_name TEXT NOT NULL,
    state_code TEXT NOT NULL,
    risk_tier TEXT NOT NULL,
    credit_band TEXT NOT NULL,
    row_hash TEXT NOT NULL,
    effective_from TEXT NOT NULL,
    effective_to TEXT NOT NULL,
    is_current INTEGER NOT NULL CHECK (is_current IN (0, 1))
);
CREATE INDEX IF NOT EXISTS idx_dim_ph_lookup
    ON dim_policyholder (policyholder_id, effective_from, effective_to);

-- SCD Type 2 Dimension: Insurance Policies
CREATE TABLE IF NOT EXISTS dim_policy (
    policy_sk INTEGER PRIMARY KEY AUTOINCREMENT,
    policy_id TEXT NOT NULL,
    product_line TEXT NOT NULL,
    coverage_limit_usd REAL NOT NULL,
    annual_premium_usd REAL NOT NULL,
    underwriting_status TEXT NOT NULL,
    row_hash TEXT NOT NULL,
    effective_from TEXT NOT NULL,
    effective_to TEXT NOT NULL,
    is_current INTEGER NOT NULL CHECK (is_current IN (0, 1))
);
CREATE INDEX IF NOT EXISTS idx_dim_policy_lookup
    ON dim_policy (policy_id, effective_from, effective_to);

-- SCD Type 1 Dimension: Claims Adjusters (overwrite in place)
CREATE TABLE IF NOT EXISTS dim_adjuster (
    adjuster_sk INTEGER PRIMARY KEY AUTOINCREMENT,
    adjuster_id TEXT NOT NULL UNIQUE,
    adjuster_name TEXT NOT NULL,
    region TEXT NOT NULL,
    specialty TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Fact Table: Insurance Claims (point-in-time surrogate keys)
CREATE TABLE IF NOT EXISTS fact_claims (
    claim_sk INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL UNIQUE,
    claim_date_sk INTEGER NOT NULL REFERENCES dim_date(date_sk),
    claim_date TEXT NOT NULL,
    policyholder_sk INTEGER NOT NULL REFERENCES dim_policyholder(policyholder_sk),
    policy_sk INTEGER NOT NULL REFERENCES dim_policy(policy_sk),
    adjuster_sk INTEGER NOT NULL REFERENCES dim_adjuster(adjuster_sk),
    claim_type TEXT NOT NULL,
    claim_status TEXT NOT NULL,
    claimed_amount_usd REAL NOT NULL CHECK (claimed_amount_usd >= 0),
    approved_amount_usd REAL NOT NULL CHECK (approved_amount_usd >= 0),
    batch_date TEXT NOT NULL,
    loaded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fact_claims_date ON fact_claims (claim_date_sk);

-- Operational Audit & Error Capture Tables
CREATE TABLE IF NOT EXISTS etl_batch_audit (
    batch_id TEXT PRIMARY KEY,
    batch_date TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    scd2_inserts INTEGER DEFAULT 0,
    scd2_expirations INTEGER DEFAULT 0,
    scd1_upserts INTEGER DEFAULT 0,
    fact_inserts INTEGER DEFAULT 0,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS etl_error_log (
    error_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    batch_date TEXT NOT NULL,
    stage TEXT NOT NULL,
    error_message TEXT NOT NULL,
    logged_at TEXT NOT NULL
);
