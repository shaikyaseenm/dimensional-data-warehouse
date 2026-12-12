-- Analytical Views using CTEs, Window Functions, and Point-in-Time Historical Joins

DROP VIEW IF EXISTS vw_claims_point_in_time_risk;
CREATE VIEW vw_claims_point_in_time_risk AS
WITH claims_enriched AS (
    SELECT
        f.claim_id,
        f.claim_date,
        ph.policyholder_id,
        ph.risk_tier AS historical_risk_tier,
        ph.state_code AS historical_state,
        p.product_line,
        p.annual_premium_usd AS historical_annual_premium,
        f.claimed_amount_usd,
        f.approved_amount_usd,
        f.claim_status
    FROM fact_claims f
    JOIN dim_policyholder ph ON f.policyholder_sk = ph.policyholder_sk
    JOIN dim_policy p ON f.policy_sk = p.policy_sk
)
SELECT
    historical_risk_tier,
    COUNT(*) AS claim_count,
    ROUND(SUM(claimed_amount_usd), 2) AS total_claimed_usd,
    ROUND(SUM(approved_amount_usd), 2) AS total_approved_usd,
    ROUND(
        SUM(approved_amount_usd) * 100.0 / NULLIF(SUM(claimed_amount_usd), 0),
        2
    ) AS approval_ratio_pct,
    ROUND(AVG(approved_amount_usd), 2) AS avg_approved_usd
FROM claims_enriched
GROUP BY historical_risk_tier
ORDER BY total_approved_usd DESC;

DROP VIEW IF EXISTS vw_monthly_claims_running_total;
CREATE VIEW vw_monthly_claims_running_total AS
WITH monthly AS (
    SELECT
        d.year_num,
        d.month_num,
        d.month_name,
        COUNT(*) AS claims_filed,
        ROUND(SUM(f.approved_amount_usd), 2) AS monthly_approved_usd
    FROM fact_claims f
    JOIN dim_date d ON f.claim_date_sk = d.date_sk
    GROUP BY d.year_num, d.month_num, d.month_name
)
SELECT
    year_num,
    month_num,
    month_name,
    claims_filed,
    monthly_approved_usd,
    ROUND(
        SUM(monthly_approved_usd) OVER (ORDER BY year_num, month_num),
        2
    ) AS cumulative_approved_usd,
    ROUND(
        monthly_approved_usd - COALESCE(
            LAG(monthly_approved_usd) OVER (ORDER BY year_num, month_num),
            monthly_approved_usd
        ),
        2
    ) AS mom_change_usd
FROM monthly
ORDER BY year_num, month_num;

DROP VIEW IF EXISTS vw_adjuster_workload_rank;
CREATE VIEW vw_adjuster_workload_rank AS
SELECT
    a.adjuster_id,
    a.adjuster_name,
    a.region,
    a.specialty,
    COUNT(f.claim_sk) AS claims_handled,
    ROUND(SUM(f.approved_amount_usd), 2) AS total_approved_usd,
    RANK() OVER (PARTITION BY a.region ORDER BY COUNT(f.claim_sk) DESC) AS region_workload_rank
FROM dim_adjuster a
LEFT JOIN fact_claims f ON a.adjuster_sk = f.adjuster_sk
GROUP BY a.adjuster_id, a.adjuster_name, a.region, a.specialty
ORDER BY a.region, region_workload_rank;
