"""ETL cleaning & Star-Schema Dimensional Modeling pipeline.

Cleans raw messy operational logs:
  1. Parses 4 mixed timestamp formats into UTC ISO-8601
  2. Imputes missing hub_id & carrier_id from order metadata
  3. Deduplicates retry stage events deterministically
  4. Flags late-arriving telemetry (ingested_at - event_ts > 6h)
  5. Quarantines missing intermediate stages and clock-skew negative durations
  6. Builds and populates the Star Schema in SQLite + Power BI CSV exports
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import pandas as pd


def parse_mixed_timestamps(raw_ts: pd.Series) -> Tuple[pd.Series, Dict[str, int]]:
    """Vectorized parser normalizing ISO-Z, US 12h, Unix epoch, and +05:30 tz strings to UTC."""
    s = raw_ts.astype(str).str.strip()
    parsed = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")

    m_epoch = s.str.fullmatch(r"\d{10}")
    m_tz = s.str.contains(r"\+\d{2}:\d{2}$", regex=True) & ~m_epoch
    m_us = s.str.contains(r"^\d{2}/\d{2}/\d{4}", regex=True)
    m_iso = ~(m_epoch | m_tz | m_us)

    parsed.loc[m_iso] = pd.to_datetime(s.loc[m_iso], format="%Y-%m-%dT%H:%M:%SZ", errors="coerce")
    parsed.loc[m_us] = pd.to_datetime(s.loc[m_us], format="%m/%d/%Y %I:%M %p", errors="coerce")
    parsed.loc[m_epoch] = pd.to_datetime(s.loc[m_epoch].astype("int64"), unit="s", errors="coerce")
    # Parse +05:30 offset and convert to naive UTC
    tz_dt = pd.to_datetime(s.loc[m_tz], format="%Y-%m-%d %H:%M:%S%z", errors="coerce")
    parsed.loc[m_tz] = tz_dt.dt.tz_convert("UTC").dt.tz_localize(None)

    fmt_counts = {
        "fmt_iso_z": int(m_iso.sum()),
        "fmt_us_12h": int(m_us.sum()),
        "fmt_unix_epoch": int(m_epoch.sum()),
        "fmt_tz_offset": int(m_tz.sum()),
        "unparseable_timestamps": int(parsed.isna().sum()),
    }
    return parsed, fmt_counts


def main() -> None:
    t0 = time.perf_counter()
    root = Path(__file__).resolve().parent.parent
    data_dir = root / "data"
    sql_dir = root / "sql"
    tables_dir = root / "outputs" / "tables"
    powerbi_dir = root / "outputs" / "powerbi"
    tables_dir.mkdir(parents=True, exist_ok=True)
    powerbi_dir.mkdir(parents=True, exist_ok=True)

    raw_events = pd.read_csv(data_dir / "raw_ops_events.csv")
    raw_meta = pd.read_csv(data_dir / "raw_orders_meta.csv")
    ref_hubs = pd.read_csv(data_dir / "ref_hubs.csv")
    ref_cats = pd.read_csv(data_dir / "ref_categories.csv")

    n_raw_events = len(raw_events)

    # 1. Normalize messy timestamps
    event_ts_utc, fmt_counts = parse_mixed_timestamps(raw_events["event_ts_raw"])
    raw_events["event_ts_utc"] = event_ts_utc
    raw_events["ingested_at_utc"] = pd.to_datetime(raw_events["ingested_at"])
    raw_events = raw_events.dropna(subset=["event_ts_utc"]).copy()

    # 2. Impute missing hub_id & carrier_id from order metadata
    missing_hub_cnt = int(raw_events["hub_id"].isna().sum())
    missing_car_cnt = int(raw_events["carrier_id"].isna().sum())
    meta_lookup = raw_meta.set_index("order_id")
    raw_events["hub_id"] = raw_events["hub_id"].fillna(raw_events["order_id"].map(meta_lookup["true_hub_id"]))
    raw_events["carrier_id"] = raw_events["carrier_id"].fillna(raw_events["order_id"].map(meta_lookup["carrier_id"]))

    # 3. Deduplicate retry events: keep earliest event_ts_utc per (order_id, stage)
    raw_events.sort_values(["order_id", "stage", "event_ts_utc", "ingested_at_utc"], inplace=True)
    dedup_events = raw_events.drop_duplicates(subset=["order_id", "stage"], keep="first").copy()
    duplicates_removed = n_raw_events - len(dedup_events)

    # 4. Flag late-arriving telemetry (> 6 hours ingestion lag)
    lag_hours = (dedup_events["ingested_at_utc"] - dedup_events["event_ts_utc"]).dt.total_seconds() / 3600.0
    dedup_events["is_late_arriving"] = (lag_hours > 6.0).astype(int)
    late_events_flagged = int(dedup_events["is_late_arriving"].sum())

    # 5. Pivot stages per order and validate stage completeness & monotonicity
    piv = dedup_events.pivot(index="order_id", columns="stage", values="event_ts_utc")
    late_by_order = dedup_events.groupby("order_id")["is_late_arriving"].max()

    orders = raw_meta.set_index("order_id").join(piv)
    orders["has_late_arriving_event"] = orders.index.map(late_by_order).fillna(0).astype(int)

    required_stages = ["order_placed", "hub_picked_packed", "carrier_dispatched", "delivered"]
    missing_stage_mask = orders[required_stages].isna().any(axis=1)
    quarantined_missing_stage = int(missing_stage_mask.sum())

    valid_stage_orders = orders[~missing_stage_mask].copy()
    valid_stage_orders["placed_to_packed_min"] = (
        (valid_stage_orders["hub_picked_packed"] - valid_stage_orders["order_placed"]).dt.total_seconds() / 60.0
    )
    valid_stage_orders["packed_to_dispatched_min"] = (
        (valid_stage_orders["carrier_dispatched"] - valid_stage_orders["hub_picked_packed"]).dt.total_seconds() / 60.0
    )
    valid_stage_orders["dispatched_to_delivered_min"] = (
        (valid_stage_orders["delivered"] - valid_stage_orders["carrier_dispatched"]).dt.total_seconds() / 60.0
    )

    neg_mask = (
        (valid_stage_orders["placed_to_packed_min"] < 0)
        | (valid_stage_orders["packed_to_dispatched_min"] < 0)
        | (valid_stage_orders["dispatched_to_delivered_min"] < 0)
    )
    quarantined_neg_dur = int(neg_mask.sum())

    clean_orders = valid_stage_orders[~neg_mask].reset_index()
    clean_orders["total_turnaround_min"] = (
        clean_orders["placed_to_packed_min"]
        + clean_orders["packed_to_dispatched_min"]
        + clean_orders["dispatched_to_delivered_min"]
    )

    # Join category SLA thresholds & penalty
    clean_orders = clean_orders.merge(ref_cats, on="category", how="left")
    clean_orders["sla_breached_flag"] = (
        clean_orders["total_turnaround_min"] > clean_orders["sla_threshold_min"]
    ).astype(int)
    clean_orders["breach_minutes"] = np.maximum(
        0.0, clean_orders["total_turnaround_min"] - clean_orders["sla_threshold_min"]
    )
    clean_orders["sla_penalty_usd"] = np.where(
        clean_orders["sla_breached_flag"] == 1, clean_orders["breach_penalty_usd"], 0.0
    )

    # 6. Build Dimension Tables
    placed = clean_orders["order_placed"]
    dates_unique = pd.DataFrame({"dt": placed.dt.normalize().unique()}).sort_values("dt")
    dim_date = pd.DataFrame(
        {
            "date_key": dates_unique["dt"].dt.strftime("%Y%m%d").astype(int),
            "full_date": dates_unique["dt"].dt.strftime("%Y-%m-%d"),
            "day_of_week": dates_unique["dt"].dt.day_name(),
            "day_num_of_week": dates_unique["dt"].dt.dayofweek + 1,
            "is_weekend": (dates_unique["dt"].dt.dayofweek >= 5).astype(int),
        }
    )

    dim_hour = pd.DataFrame(
        {
            "hour_key": np.arange(24, dtype=int),
            "hour_label": [f"{h:02d}:00" for h in range(24)],
            "peak_bucket": ["Peak (17-20h)" if 17 <= h <= 20 else "Off-Peak" for h in range(24)],
        }
    )

    regions_sorted = sorted(ref_hubs["region"].unique())
    dim_region = pd.DataFrame(
        {"region_key": np.arange(1, len(regions_sorted) + 1), "region_name": regions_sorted}
    )
    region_key_map = dict(zip(dim_region["region_name"], dim_region["region_key"]))

    dim_hub = ref_hubs.sort_values("hub_id").reset_index(drop=True)
    dim_hub.insert(0, "hub_key", np.arange(1, len(dim_hub) + 1))
    dim_hub["region_key"] = dim_hub["region"].map(region_key_map)
    dim_hub_db = dim_hub[["hub_key", "hub_id", "region_key", "hub_name", "hourly_capacity"]]
    hub_key_map = dict(zip(dim_hub_db["hub_id"], dim_hub_db["hub_key"]))

    dim_category = ref_cats.sort_values("sla_threshold_min").reset_index(drop=True)
    dim_category.insert(0, "category_key", np.arange(1, len(dim_category) + 1))
    dim_category = dim_category.rename(columns={"category": "category_name"})
    cat_key_map = dict(zip(dim_category["category_name"], dim_category["category_key"]))

    carriers_sorted = sorted(clean_orders["carrier_id"].unique())
    dim_carrier = pd.DataFrame(
        {"carrier_key": np.arange(1, len(carriers_sorted) + 1), "carrier_id": carriers_sorted}
    )
    carrier_key_map = dict(zip(dim_carrier["carrier_id"], dim_carrier["carrier_key"]))

    # Fact: fact_order_sla
    fact_order_sla = pd.DataFrame(
        {
            "order_id": clean_orders["order_id"],
            "date_key": clean_orders["order_placed"].dt.strftime("%Y%m%d").astype(int),
            "hour_key": clean_orders["order_placed"].dt.hour.astype(int),
            "region_key": clean_orders["region"].map(region_key_map).astype(int),
            "hub_key": clean_orders["true_hub_id"].map(hub_key_map).astype(int),
            "category_key": clean_orders["category"].map(cat_key_map).astype(int),
            "carrier_key": clean_orders["carrier_id"].map(carrier_key_map).astype(int),
            "placed_ts_utc": clean_orders["order_placed"].dt.strftime("%Y-%m-%d %H:%M:%S"),
            "delivered_ts_utc": clean_orders["delivered"].dt.strftime("%Y-%m-%d %H:%M:%S"),
            "order_value_usd": clean_orders["order_value_usd"].round(2),
            "placed_to_packed_min": clean_orders["placed_to_packed_min"].round(2),
            "packed_to_dispatched_min": clean_orders["packed_to_dispatched_min"].round(2),
            "dispatched_to_delivered_min": clean_orders["dispatched_to_delivered_min"].round(2),
            "total_turnaround_min": clean_orders["total_turnaround_min"].round(2),
            "sla_threshold_min": clean_orders["sla_threshold_min"],
            "sla_breached_flag": clean_orders["sla_breached_flag"],
            "breach_minutes": clean_orders["breach_minutes"].round(2),
            "sla_penalty_usd": clean_orders["sla_penalty_usd"].round(2),
            "has_late_arriving_event": clean_orders["has_late_arriving_event"],
        }
    )

    # Fact: fact_stage_events (only for clean orders to respect FK)
    clean_order_set = set(fact_order_sla["order_id"])
    clean_events = dedup_events[dedup_events["order_id"].isin(clean_order_set)].copy()
    fact_stage_events = pd.DataFrame(
        {
            "event_id": np.arange(1, len(clean_events) + 1, dtype=np.int64),
            "order_id": clean_events["order_id"].to_numpy(),
            "stage": clean_events["stage"].to_numpy(),
            "event_ts_utc": clean_events["event_ts_utc"].dt.strftime("%Y-%m-%d %H:%M:%S").to_numpy(),
            "ingested_at_utc": clean_events["ingested_at_utc"].dt.strftime("%Y-%m-%d %H:%M:%S").to_numpy(),
            "is_late_arriving": clean_events["is_late_arriving"].to_numpy(),
            "hub_key": clean_events["hub_id"].map(hub_key_map).to_numpy(),
            "carrier_key": clean_events["carrier_id"].map(carrier_key_map).to_numpy(),
        }
    )

    # 7. Load Star Schema into SQLite
    db_path = data_dir / "ops_warehouse.db"
    if db_path.exists():
        db_path.unlink()

    ddl_sql = (sql_dir / "01_star_schema_ddl.sql").read_text(encoding="utf-8")
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.executescript(ddl_sql)
        dim_date.to_sql("dim_date", conn, if_exists="append", index=False)
        dim_hour.to_sql("dim_hour", conn, if_exists="append", index=False)
        dim_region.to_sql("dim_region", conn, if_exists="append", index=False)
        dim_hub_db.to_sql("dim_hub", conn, if_exists="append", index=False)
        dim_category.to_sql("dim_category", conn, if_exists="append", index=False)
        dim_carrier.to_sql("dim_carrier", conn, if_exists="append", index=False)
        fact_order_sla.to_sql("fact_order_sla", conn, if_exists="append", index=False, chunksize=30000)
        fact_stage_events.to_sql("fact_stage_events", conn, if_exists="append", index=False, chunksize=50000)
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("ANALYZE;")

    # 8. Export Power BI Star Schema CSVs
    for name, df_out in [
        ("dim_date.csv", dim_date),
        ("dim_hour.csv", dim_hour),
        ("dim_region.csv", dim_region),
        ("dim_hub.csv", dim_hub_db),
        ("dim_category.csv", dim_category),
        ("dim_carrier.csv", dim_carrier),
        ("fact_order_sla.csv", fact_order_sla),
    ]:
        df_out.to_csv(powerbi_dir / name, index=False)

    # 9. Export Data Quality Audit Summary
    dq_rows = [
        {"metric": "raw_event_rows_ingested", "count": n_raw_events},
        {"metric": "timestamps_iso_z_parsed", "count": fmt_counts["fmt_iso_z"]},
        {"metric": "timestamps_us_12h_normalized", "count": fmt_counts["fmt_us_12h"]},
        {"metric": "timestamps_unix_epoch_normalized", "count": fmt_counts["fmt_unix_epoch"]},
        {"metric": "timestamps_tz_offset_converted_utc", "count": fmt_counts["fmt_tz_offset"]},
        {"metric": "missing_hub_id_imputed", "count": missing_hub_cnt},
        {"metric": "missing_carrier_id_imputed", "count": missing_car_cnt},
        {"metric": "duplicate_retry_events_removed", "count": duplicates_removed},
        {"metric": "late_arriving_events_flagged_gt6h", "count": late_events_flagged},
        {"metric": "raw_orders_total", "count": len(raw_meta)},
        {"metric": "orders_quarantined_missing_stage", "count": quarantined_missing_stage},
        {"metric": "orders_quarantined_negative_duration", "count": quarantined_neg_dur},
        {"metric": "clean_orders_loaded_to_star_schema", "count": len(fact_order_sla)},
        {"metric": "clean_stage_events_loaded", "count": len(fact_stage_events)},
    ]
    pd.DataFrame(dq_rows).to_csv(tables_dir / "dq_audit_summary.csv", index=False)

    print(
        f"ETL & Star Schema complete in {time.perf_counter() - t0:.2f}s | "
        f"Raw events: {n_raw_events:,} -> Dedup clean events: {len(fact_stage_events):,} | "
        f"Clean orders: {len(fact_order_sla):,} (Quarantined: {quarantined_missing_stage + quarantined_neg_dur:,})"
    )


if __name__ == "__main__":
    main()
