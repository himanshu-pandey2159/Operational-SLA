-- 02_sla_percentiles_by_dim.sql
-- Tracks Mean, p50, p90, p99 turnaround times vs SLA thresholds, breach %,
-- and penalty cost by Category and Region using SQL window functions.

WITH base AS (
    SELECT
        r.region_name,
        c.category_name,
        c.sla_threshold_min,
        f.total_turnaround_min,
        f.sla_breached_flag,
        f.sla_penalty_usd
    FROM fact_order_sla f
    INNER JOIN dim_region r ON f.region_key = r.region_key
    INNER JOIN dim_category c ON f.category_key = c.category_key
),
ranked AS (
    SELECT
        region_name,
        category_name,
        sla_threshold_min,
        total_turnaround_min,
        sla_breached_flag,
        sla_penalty_usd,
        ROW_NUMBER() OVER (
            PARTITION BY category_name, region_name
            ORDER BY total_turnaround_min ASC
        ) AS rn,
        COUNT(*) OVER (PARTITION BY category_name, region_name) AS grp_n
    FROM base
)
SELECT
    category_name,
    region_name,
    MAX(grp_n) AS orders,
    MAX(sla_threshold_min) AS sla_threshold_min,
    ROUND(AVG(total_turnaround_min), 1) AS mean_min,
    ROUND(MAX(CASE WHEN rn = CAST(0.50 * grp_n AS INTEGER) THEN total_turnaround_min END), 1) AS p50_min,
    ROUND(MAX(CASE WHEN rn = CAST(0.90 * grp_n AS INTEGER) THEN total_turnaround_min END), 1) AS p90_min,
    ROUND(MAX(CASE WHEN rn = CAST(0.99 * grp_n AS INTEGER) THEN total_turnaround_min END), 1) AS p99_min,
    ROUND(AVG(sla_breached_flag) * 100.0, 2) AS breach_rate_pct,
    ROUND(SUM(sla_penalty_usd), 2) AS total_penalty_usd
FROM ranked
GROUP BY category_name, region_name
ORDER BY total_penalty_usd DESC;
