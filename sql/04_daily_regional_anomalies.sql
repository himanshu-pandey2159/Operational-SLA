-- 04_daily_regional_anomalies.sql
-- Daily regional turnaround p50/p90/p99, stage averages, breach %, and trailing
-- 7-day rolling baseline via SQL window frames for anomaly monitoring.

WITH daily_ranked AS (
    SELECT
        d.full_date,
        d.day_of_week,
        d.is_weekend,
        r.region_name,
        f.total_turnaround_min,
        f.placed_to_packed_min,
        f.packed_to_dispatched_min,
        f.dispatched_to_delivered_min,
        f.sla_breached_flag,
        f.sla_penalty_usd,
        ROW_NUMBER() OVER (PARTITION BY d.full_date, r.region_name ORDER BY f.total_turnaround_min ASC) AS rn,
        COUNT(*) OVER (PARTITION BY d.full_date, r.region_name) AS grp_n
    FROM fact_order_sla f
    INNER JOIN dim_date d ON f.date_key = d.date_key
    INNER JOIN dim_region r ON f.region_key = r.region_key
),
daily_agg AS (
    SELECT
        full_date,
        day_of_week,
        is_weekend,
        region_name,
        MAX(grp_n) AS orders,
        ROUND(AVG(total_turnaround_min), 1) AS mean_min,
        ROUND(MAX(CASE WHEN rn = CAST(0.50 * grp_n AS INTEGER) THEN total_turnaround_min END), 1) AS p50_min,
        ROUND(MAX(CASE WHEN rn = CAST(0.90 * grp_n AS INTEGER) THEN total_turnaround_min END), 1) AS p90_min,
        ROUND(MAX(CASE WHEN rn = CAST(0.99 * grp_n AS INTEGER) THEN total_turnaround_min END), 1) AS p99_min,
        ROUND(AVG(placed_to_packed_min), 1) AS avg_pack_min,
        ROUND(AVG(packed_to_dispatched_min), 1) AS avg_dispatch_min,
        ROUND(AVG(dispatched_to_delivered_min), 1) AS avg_transit_min,
        ROUND(AVG(sla_breached_flag) * 100.0, 2) AS breach_rate_pct,
        ROUND(SUM(sla_penalty_usd), 2) AS total_penalty_usd
    FROM daily_ranked
    GROUP BY full_date, day_of_week, is_weekend, region_name
)
SELECT
    *,
    ROUND(AVG(p90_min) OVER (
        PARTITION BY region_name
        ORDER BY full_date ASC
        ROWS BETWEEN 7 PRECEDING AND 1 PRECEDING
    ), 1) AS trailing_7d_avg_p90
FROM daily_agg
ORDER BY full_date, region_name;
