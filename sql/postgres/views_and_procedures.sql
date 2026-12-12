-- Reference PostgreSQL Materialized View & Stored Procedure Pattern
-- NOTE: RDBMS reference template illustrating PostgreSQL analytics objects.
-- Not executed by the local SQLite test suite.

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_actuarial_loss_summary AS
SELECT
    ph.risk_tier,
    p.product_line,
    DATE_TRUNC('month', f.claim_date::DATE) AS claim_month,
    COUNT(*) AS claim_count,
    SUM(f.claimed_amount_usd) AS total_claimed_usd,
    SUM(f.approved_amount_usd) AS total_approved_usd,
    ROUND(SUM(f.approved_amount_usd) / NULLIF(SUM(p.annual_premium_usd), 0), 4) AS loss_ratio
FROM fact_claims f
JOIN dim_policyholder ph ON f.policyholder_sk = ph.policyholder_sk
JOIN dim_policy p ON f.policy_sk = p.policy_sk
GROUP BY ph.risk_tier, p.product_line, DATE_TRUNC('month', f.claim_date::DATE)
WITH DATA;

CREATE OR REPLACE PROCEDURE sp_refresh_actuarial_views()
LANGUAGE plpgsql
AS $$
BEGIN
    REFRESH MATERIALIZED VIEW mv_actuarial_loss_summary;
EXCEPTION
    WHEN OTHERS THEN
        INSERT INTO etl_error_log (batch_id, batch_date, stage, error_message, logged_at)
        VALUES ('PG_REFRESH', CURRENT_DATE::TEXT, 'MATERIALIZED_VIEW', SQLERRM, NOW()::TEXT);
        RAISE;
END;
$$;
