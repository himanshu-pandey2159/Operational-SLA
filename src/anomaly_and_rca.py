"""SQL execution, Robust MAD anomaly detection, and Root-Cause Attribution (Zero-SciPy)."""

from __future__ import annotations

import json
import math
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd


def _sanitize(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    return obj


def detect_robust_mad_anomalies(daily_df: pd.DataFrame, z_thresh: float = 3.5) -> pd.DataFrame:
    """Detect regional p90 & breach-rate spikes using trailing Median + MAD (Zero-SciPy)."""
    df = daily_df.sort_values(["region_name", "full_date"]).copy()
    records = []

    for region, grp in df.groupby("region_name", sort=False):
        grp = grp.reset_index(drop=True)
        vals = grp["p90_min"].to_numpy(dtype=float)
        breach_vals = grp["breach_rate_pct"].to_numpy(dtype=float)

        # Use global robust baseline excluding top/bottom extremes or trailing 14d window
        for i in range(len(grp)):
            # Trailing 14-day window (fallback to full series median/MAD for first 7 days)
            hist = vals[max(0, i - 14) : i] if i >= 7 else vals
            med = float(np.median(hist))
            mad = float(np.median(np.abs(hist - med)))
            robust_z = 0.6745 * (vals[i] - med) / max(mad, 1.5)

            b_hist = breach_vals[max(0, i - 14) : i] if i >= 7 else breach_vals
            b_med = float(np.median(b_hist))
            b_mad = float(np.median(np.abs(b_hist - b_med)))
            breach_z = 0.6745 * (breach_vals[i] - b_med) / max(b_mad, 0.5)

            is_anom = (robust_z >= z_thresh) and (breach_z >= 3.0)
            row = grp.iloc[i].to_dict()
            row["trailing_median_p90"] = round(med, 1)
            row["robust_z_p90"] = round(robust_z, 2)
            row["robust_z_breach"] = round(breach_z, 2)
            row["is_anomaly"] = bool(is_anom)
            records.append(row)

    return pd.DataFrame(records)


def trace_anomaly_root_cause(conn: sqlite3.Connection, anom_df: pd.DataFrame) -> List[Dict[str, Any]]:
    """Trace exact hub, carrier, and stage behind detected regional anomaly days."""
    flagged = anom_df[anom_df["is_anomaly"]]
    if flagged.empty:
        return []

    traces = []
    for region, grp in flagged.groupby("region_name"):
        dates = sorted(grp["full_date"].tolist())
        placeholders = ",".join(["?"] * len(dates))
        query = f"""
            SELECT
                CASE WHEN d.full_date IN ({placeholders}) THEN 'anomaly_window' ELSE 'baseline' END AS period,
                h.hub_id,
                car.carrier_id,
                COUNT(*) AS orders,
                ROUND(AVG(f.placed_to_packed_min), 1) AS avg_pack_min,
                ROUND(AVG(f.packed_to_dispatched_min), 1) AS avg_dispatch_min,
                ROUND(AVG(f.dispatched_to_delivered_min), 1) AS avg_transit_min,
                ROUND(AVG(f.sla_breached_flag) * 100.0, 2) AS breach_rate_pct,
                ROUND(SUM(f.sla_penalty_usd), 2) AS penalty_usd
            FROM fact_order_sla f
            INNER JOIN dim_date d ON f.date_key = d.date_key
            INNER JOIN dim_region r ON f.region_key = r.region_key
            INNER JOIN dim_hub h ON f.hub_key = h.hub_key
            INNER JOIN dim_carrier car ON f.carrier_key = car.carrier_key
            WHERE r.region_name = ?
            GROUP BY period, h.hub_id, car.carrier_id
        """
        df_sub = pd.read_sql_query(query, conn, params=[*dates, region])
        anom_sub = df_sub[df_sub["period"] == "anomaly_window"]
        base_sub = df_sub[df_sub["period"] == "baseline"]
        merged = anom_sub.merge(base_sub, on=["hub_id", "carrier_id"], suffixes=("_anom", "_base"))
        merged["dispatch_delta_min"] = (merged["avg_dispatch_min_anom"] - merged["avg_dispatch_min_base"]).round(1)
        merged["pack_delta_min"] = (merged["avg_pack_min_anom"] - merged["avg_pack_min_base"]).round(1)
        merged["breach_delta_pp"] = (merged["breach_rate_pct_anom"] - merged["breach_rate_pct_base"]).round(2)
        merged = merged.sort_values("penalty_usd_anom", ascending=False)

        traces.append(
            {
                "region": region,
                "anomaly_dates": dates,
                "peak_p90_min": float(grp["p90_min"].max()),
                "peak_breach_rate_pct": float(grp["breach_rate_pct"].max()),
                "total_anomaly_penalty_usd": round(float(grp["total_penalty_usd"].sum()), 2),
                "top_culprits": merged.head(5)[
                    [
                        "hub_id",
                        "carrier_id",
                        "orders_anom",
                        "avg_dispatch_min_base",
                        "avg_dispatch_min_anom",
                        "dispatch_delta_min",
                        "breach_rate_pct_anom",
                        "breach_delta_pp",
                        "penalty_usd_anom",
                    ]
                ].to_dict(orient="records"),
            }
        )
    return traces


def main() -> None:
    t0 = time.perf_counter()
    root = Path(__file__).resolve().parent.parent
    db_path = root / "data" / "ops_warehouse.db"
    sql_dir = root / "sql"
    tables_dir = root / "outputs" / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(str(db_path)) as conn:
        sla_by_dim = pd.read_sql_query(
            (sql_dir / "02_sla_percentiles_by_dim.sql").read_text(encoding="utf-8"), conn
        )
        stage_bottlenecks = pd.read_sql_query(
            (sql_dir / "03_stage_bottleneck_decomposition.sql").read_text(encoding="utf-8"), conn
        )
        daily_reg = pd.read_sql_query(
            (sql_dir / "04_daily_regional_anomalies.sql").read_text(encoding="utf-8"), conn
        )

        # Category overall summary (Mean vs p50 vs p90 vs p99)
        cat_overall = pd.read_sql_query(
            """
            SELECT
                c.category_name,
                c.sla_threshold_min,
                f.total_turnaround_min,
                f.sla_breached_flag,
                f.sla_penalty_usd
            FROM fact_order_sla f
            INNER JOIN dim_category c ON f.category_key = c.category_key
            """,
            conn,
        )

        # Hourly profile across Peak vs Off-Peak
        hourly_profile = pd.read_sql_query(
            """
            SELECT
                hr.hour_key,
                hr.hour_label,
                hr.peak_bucket,
                h.hub_id,
                f.placed_to_packed_min,
                f.sla_breached_flag,
                f.sla_penalty_usd
            FROM fact_order_sla f
            INNER JOIN dim_hour hr ON f.hour_key = hr.hour_key
            INNER JOIN dim_hub h ON f.hub_key = h.hub_key
            """,
            conn,
        )

        # Electronics weekend vs weekday p99 check
        elec_wknd = pd.read_sql_query(
            """
            SELECT
                d.is_weekend,
                f.placed_to_packed_min,
                f.total_turnaround_min,
                f.sla_breached_flag,
                f.sla_penalty_usd
            FROM fact_order_sla f
            INNER JOIN dim_date d ON f.date_key = d.date_key
            INNER JOIN dim_category c ON f.category_key = c.category_key
            WHERE c.category_name = 'Electronics'
            """,
            conn,
        )

        anom_df = detect_robust_mad_anomalies(daily_reg, z_thresh=3.5)
        anomaly_traces = trace_anomaly_root_cause(conn, anom_df)

    # Compute exact numpy percentiles for Category Overall
    cat_summary = []
    for cat, g in cat_overall.groupby("category_name"):
        arr = g["total_turnaround_min"].to_numpy()
        p50, p90, p99 = np.percentile(arr, [50, 90, 99])
        cat_summary.append(
            {
                "category_name": cat,
                "orders": len(g),
                "sla_threshold_min": float(g["sla_threshold_min"].iloc[0]),
                "mean_min": round(float(np.mean(arr)), 1),
                "p50_min": round(float(p50), 1),
                "p90_min": round(float(p90), 1),
                "p99_min": round(float(p99), 1),
                "breach_rate_pct": round(float(g["sla_breached_flag"].mean() * 100.0), 2),
                "total_penalty_usd": round(float(g["sla_penalty_usd"].sum()), 2),
            }
        )
    cat_summary = sorted(cat_summary, key=lambda x: -x["total_penalty_usd"])

    # Hourly packing p90 profile for Congested Hubs (HUB_NAE_02, HUB_EU_01) vs Normal Hubs
    hourly_rows = []
    for hr_key, g in hourly_profile.groupby("hour_key"):
        cong = g[g["hub_id"].isin(["HUB_NAE_02", "HUB_EU_01"])]
        norm = g[~g["hub_id"].isin(["HUB_NAE_02", "HUB_EU_01"])]
        hourly_rows.append(
            {
                "hour_key": int(hr_key),
                "hour_label": str(g["hour_label"].iloc[0]),
                "peak_bucket": str(g["peak_bucket"].iloc[0]),
                "orders": len(g),
                "congested_hubs_p90_pack_min": round(float(np.percentile(cong["placed_to_packed_min"], 90)), 1),
                "other_hubs_p90_pack_min": round(float(np.percentile(norm["placed_to_packed_min"], 90)), 1),
                "overall_breach_rate_pct": round(float(g["sla_breached_flag"].mean() * 100.0), 2),
                "total_penalty_usd": round(float(g["sla_penalty_usd"].sum()), 2),
            }
        )

    # Electronics Weekend vs Weekday summary
    ew0 = elec_wknd[elec_wknd["is_weekend"] == 0]
    ew1 = elec_wknd[elec_wknd["is_weekend"] == 1]
    electronics_weekend_check = {
        "weekday_p50_min": round(float(np.percentile(ew0["total_turnaround_min"], 50)), 1),
        "weekday_p90_min": round(float(np.percentile(ew0["total_turnaround_min"], 90)), 1),
        "weekday_p99_min": round(float(np.percentile(ew0["total_turnaround_min"], 99)), 1),
        "weekday_breach_pct": round(float(ew0["sla_breached_flag"].mean() * 100.0), 2),
        "weekend_p50_min": round(float(np.percentile(ew1["total_turnaround_min"], 50)), 1),
        "weekend_p90_min": round(float(np.percentile(ew1["total_turnaround_min"], 90)), 1),
        "weekend_p99_min": round(float(np.percentile(ew1["total_turnaround_min"], 99)), 1),
        "weekend_breach_pct": round(float(ew1["sla_breached_flag"].mean() * 100.0), 2),
    }

    dq_df = pd.read_csv(tables_dir / "dq_audit_summary.csv")

    # Save CSV analytical outputs
    sla_by_dim.to_csv(tables_dir / "sla_percentiles_by_dim.csv", index=False)
    stage_bottlenecks.to_csv(tables_dir / "stage_bottlenecks_by_hub_peak.csv", index=False)
    anom_df.to_csv(tables_dir / "daily_regional_anomalies.csv", index=False)
    pd.DataFrame(cat_summary).to_csv(tables_dir / "sla_by_category_summary.csv", index=False)
    pd.DataFrame(hourly_rows).to_csv(tables_dir / "hourly_congestion_profile.csv", index=False)

    total_orders = int(cat_overall.shape[0])
    total_breaches = int(cat_overall["sla_breached_flag"].sum())
    total_penalty = round(float(cat_overall["sla_penalty_usd"].sum()), 2)

    summary = _sanitize(
        {
            "overview": {
                "clean_orders": total_orders,
                "total_sla_breaches": total_breaches,
                "overall_breach_rate_pct": round(total_breaches / total_orders * 100.0, 2),
                "total_penalty_usd_60d": total_penalty,
                "annualized_penalty_runrate_usd": round(total_penalty * (365.0 / 60.0), 2),
            },
            "dq_audit": dq_df.to_dict(orient="records"),
            "category_summary": cat_summary,
            "sla_by_category_region": sla_by_dim.to_dict(orient="records"),
            "stage_bottlenecks": stage_bottlenecks.to_dict(orient="records"),
            "hourly_profile": hourly_rows,
            "electronics_weekend_qa_check": electronics_weekend_check,
            "daily_regional_anomalies": anom_df.to_dict(orient="records"),
            "anomaly_root_causes": anomaly_traces,
        }
    )

    out_json = root / "outputs" / "ops_monitor_summary.json"
    out_json.write_text(json.dumps(summary, indent=2, allow_nan=False), encoding="utf-8")

    print(
        f"Anomaly & RCA complete in {time.perf_counter() - t0:.2f}s | "
        f"Breach rate: {summary['overview']['overall_breach_rate_pct']}% | "
        f"60d Penalty: ${total_penalty:,.2f} | Flagged anomaly days: {int(anom_df['is_anomaly'].sum())}"
    )


if __name__ == "__main__":
    main()
