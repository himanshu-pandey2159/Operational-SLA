-- 03_stage_bottleneck_decomposition.sql
-- Decomposes turnaround time across the 3 fulfillment stages by Hub and Peak-Hour
-- bucket (Peak 17-20h vs Off-Peak) to pinpoint congestion bottlenecks.

WITH stage_joined AS (
    SELECT
        h.hub_id,
        h.hub_name,
        r.region_name,
        hr.peak_bucket,
        f.placed_to_packed_min,
        f.packed_to_dispatched_min,
        f.dispatched_to_delivered_min,
        f.total_turnaround_min,
        f.sla_breached_flag,
        f.sla_penalty_usd,
        ROW_NUMBER() OVER (PARTITION BY h.hub_id, hr.peak_bucket ORDER BY f.placed_to_packed_min ASC) AS rn_pack,
        ROW_NUMBER() OVER (PARTITION BY h.hub_id, hr.peak_bucket ORDER BY f.packed_to_dispatched_min ASC) AS rn_disp,
        ROW_NUMBER() OVER (PARTITION BY h.hub_id, hr.peak_bucket ORDER BY f.total_turnaround_min ASC) AS rn_tot,
        COUNT(*) OVER (PARTITION BY h.hub_id, hr.peak_bucket) AS grp_n
    FROM fact_order_sla f
    INNER JOIN dim_hub h ON f.hub_key = h.hub_key
    INNER JOIN dim_region r ON f.region_key = r.region_key
    INNER JOIN dim_hour hr ON f.hour_key = hr.hour_key
)
SELECT
    hub_id,
    hub_name,
    region_name,
    peak_bucket,
    MAX(grp_n) AS orders,
    ROUND(AVG(placed_to_packed_min), 1) AS avg_pack_min,
    ROUND(MAX(CASE WHEN rn_pack = CAST(0.90 * grp_n AS INTEGER) THEN placed_to_packed_min END), 1) AS p90_pack_min,
    ROUND(AVG(packed_to_dispatched_min), 1) AS avg_dispatch_min,
    ROUND(MAX(CASE WHEN rn_disp = CAST(0.90 * grp_n AS INTEGER) THEN packed_to_dispatched_min END), 1) AS p90_dispatch_min,
    ROUND(AVG(dispatched_to_delivered_min), 1) AS avg_transit_min,
    ROUND(MAX(CASE WHEN rn_tot = CAST(0.90 * grp_n AS INTEGER) THEN total_turnaround_min END), 1) AS p90_total_min,
    ROUND(AVG(sla_breached_flag) * 100.0, 2) AS breach_rate_pct,
    ROUND(SUM(sla_penalty_usd), 2) AS total_penalty_usd
FROM stage_joined
GROUP BY hub_id, hub_name, region_name, peak_bucket
ORDER BY total_penalty_usd DESC;
