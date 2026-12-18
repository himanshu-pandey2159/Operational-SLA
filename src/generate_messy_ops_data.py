"""Generates realistic, intentionally messy marketplace fulfillment logs (~120k orders, ~500k+ events).

Simulates a 60-day multi-stage fulfillment pipeline (order_placed -> hub_picked_packed ->
carrier_dispatched -> delivered) with authentic data-engineering defects:
  - 4 messy timestamp formats (ISO-Z, US MM/DD/YYYY hh:mm AM/PM, Unix epoch, tz-offset)
  - Retry duplicate stage events (~3.2%)
  - Missing hub/carrier fields (~1.5%) and missing intermediate scans (~0.8%)
  - Late-arriving telemetry (ingested_at lagging 12-72h) and negative clock-skew rows (~0.4%)

Also embeds realistic operational bottlenecks and anomalies:
  1. Peak-hour (17:00-20:00) packing queue congestion at HUB_NAE_02 & HUB_EU_01
  2. Oct 19-23 regional carrier dispatch outage in NA_West (HUB_NAW_01 / CARRIER_APEX)
  3. Electronics weekend high-value fraud/QA hold creating a heavy p99 tail
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 31415
N_ORDERS = 120_000
START_DATE = pd.Timestamp("2026-09-15")
N_DAYS = 60

REGIONS = ["NA_East", "NA_West", "EU_Central", "APAC_South"]
HUBS = [
    ("HUB_NAE_01", "NA_East", "New York Metro", 4500),
    ("HUB_NAE_02", "NA_East", "Newark MegaHub", 5200),
    ("HUB_NAW_01", "NA_West", "Oakland Hub", 4800),
    ("HUB_NAW_02", "NA_West", "LA South Hub", 4100),
    ("HUB_EU_01", "EU_Central", "Frankfurt Hub", 4600),
    ("HUB_AP_01", "APAC_South", "Singapore Hub", 4000),
]
CATEGORIES = {
    "Urgent_Pharmacy": {"share": 0.14, "sla_min": 60.0, "penalty_usd": 18.0},
    "Fresh_Grocery": {"share": 0.34, "sla_min": 90.0, "penalty_usd": 12.0},
    "Electronics": {"share": 0.24, "sla_min": 240.0, "penalty_usd": 25.0},
    "Apparel": {"share": 0.28, "sla_min": 360.0, "penalty_usd": 8.0},
}
CARRIERS = ["CARRIER_SWIFT", "CARRIER_APEX", "CARRIER_METRO", "CARRIER_PRIME"]


def _format_messy_timestamps(ts_series: pd.Series, rng: np.random.Generator) -> np.ndarray:
    """Inject 4 real-world timestamp format inconsistencies across the log."""
    n = len(ts_series)
    dt = pd.to_datetime(ts_series)
    fmt_choice = rng.choice([0, 1, 2, 3], size=n, p=[0.62, 0.16, 0.12, 0.10])

    out = np.empty(n, dtype=object)
    m0 = fmt_choice == 0
    m1 = fmt_choice == 1
    m2 = fmt_choice == 2
    m3 = fmt_choice == 3

    out[m0] = dt[m0].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    out[m1] = dt[m1].dt.strftime("%m/%d/%Y %I:%M %p")
    # Unix epoch seconds as string
    epoch_s = (dt[m2].astype("int64") // 10**9).astype(str)
    out[m2] = epoch_s.to_numpy()
    # Explicit +05:30 offset (5.5h ahead of UTC so parser must convert back to UTC)
    out[m3] = (dt[m3] + pd.Timedelta(hours=5, minutes=30)).dt.strftime("%Y-%m-%d %H:%M:%S+05:30")
    return out


def main() -> None:
    t0 = time.perf_counter()
    root = Path(__file__).resolve().parent.parent
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)

    order_ids = np.array([f"ORD_{i:06d}" for i in range(1, N_ORDERS + 1)])
    hub_ids_all = np.array([h[0] for h in HUBS])
    hub_probs = np.array([0.18, 0.22, 0.19, 0.13, 0.16, 0.12])
    hub_id = rng.choice(hub_ids_all, size=N_ORDERS, p=hub_probs)
    hub_region_map = {h[0]: h[1] for h in HUBS}
    region = np.array([hub_region_map[h] for h in hub_id])

    cat_names = list(CATEGORIES.keys())
    cat_probs = [CATEGORIES[c]["share"] for c in cat_names]
    category = rng.choice(cat_names, size=N_ORDERS, p=cat_probs)
    carrier_id = rng.choice(CARRIERS, size=N_ORDERS, p=[0.32, 0.28, 0.22, 0.18])

    # Realistic order timestamps with evening peak volume (17:00-20:00)
    day_idx = rng.integers(0, N_DAYS, size=N_ORDERS)
    hour_probs = np.array(
        [0.01, 0.01, 0.01, 0.01, 0.01, 0.02, 0.03, 0.04, 0.05, 0.05, 0.06, 0.06,
         0.06, 0.05, 0.05, 0.05, 0.06, 0.09, 0.10, 0.08, 0.04, 0.03, 0.02, 0.01]
    )
    hour_probs = hour_probs / hour_probs.sum()
    hour = rng.choice(np.arange(24), size=N_ORDERS, p=hour_probs)
    minute = rng.integers(0, 60, size=N_ORDERS)
    second = rng.integers(0, 60, size=N_ORDERS)

    placed_dt = (
        START_DATE
        + pd.to_timedelta(day_idx, unit="D")
        + pd.to_timedelta(hour, unit="h")
        + pd.to_timedelta(minute, unit="m")
        + pd.to_timedelta(second, unit="s")
    )
    is_weekend = np.asarray(placed_dt.dayofweek >= 5)
    is_peak_evening = (hour >= 17) & (hour <= 20)

    # --- Simulate realistic stage durations (minutes) ---
    # Stage 1: order_placed -> hub_picked_packed
    base_pack = np.where(
        category == "Urgent_Pharmacy", 12.0,
        np.where(category == "Fresh_Grocery", 18.0, 32.0)
    )
    pack_min = rng.lognormal(mean=np.log(base_pack), sigma=0.38, size=N_ORDERS)

    # Bottleneck 1: Peak-hour (17-20h) packing congestion at HUB_NAE_02 & HUB_EU_01
    peak_hub_congestion = is_peak_evening & np.isin(hub_id, ["HUB_NAE_02", "HUB_EU_01"])
    pack_min += np.where(
        peak_hub_congestion,
        rng.gamma(shape=3.2, scale=18.5, size=N_ORDERS),  # heavy right-tail (+59 min avg, +100+ p90)
        0.0,
    )
    # Bottleneck 3: Electronics weekend QA/fraud review hold (affects ~18% of weekend Electronics -> huge p99)
    elec_hold = (category == "Electronics") & is_weekend & (rng.random(N_ORDERS) < 0.18)
    pack_min += np.where(elec_hold, rng.uniform(140.0, 320.0, size=N_ORDERS), 0.0)

    # Stage 2: hub_picked_packed -> carrier_dispatched
    base_disp = np.where(
        category == "Urgent_Pharmacy", 8.0,
        np.where(category == "Fresh_Grocery", 12.0, 28.0)
    )
    disp_min = rng.lognormal(mean=np.log(base_disp), sigma=0.40, size=N_ORDERS)

    # Bottleneck 2: Oct 19-23 regional anomaly in NA_West (HUB_NAW_01 + CARRIER_APEX)
    # Days 34..38 correspond to 2026-10-19..2026-10-23 (Start=2026-09-15 -> +34d = Oct 19)
    oct_spike = (day_idx >= 34) & (day_idx <= 38) & (region == "NA_West")
    apex_hub_spike = oct_spike & ((hub_id == "HUB_NAW_01") | (carrier_id == "CARRIER_APEX"))
    disp_min += np.where(
        apex_hub_spike,
        rng.gamma(shape=4.0, scale=28.0, size=N_ORDERS),  # +112 min mean spike!
        np.where(oct_spike, rng.gamma(shape=2.0, scale=12.0, size=N_ORDERS), 0.0),
    )

    # Stage 3: carrier_dispatched -> delivered
    base_transit = np.where(
        category == "Urgent_Pharmacy", 18.0,
        np.where(category == "Fresh_Grocery", 26.0, np.where(category == "Electronics", 75.0, 110.0))
    )
    transit_min = rng.lognormal(mean=np.log(base_transit), sigma=0.35, size=N_ORDERS)

    packed_dt = placed_dt + pd.to_timedelta(np.round(pack_min * 60).astype(int), unit="s")
    dispatched_dt = packed_dt + pd.to_timedelta(np.round(disp_min * 60).astype(int), unit="s")
    delivered_dt = dispatched_dt + pd.to_timedelta(np.round(transit_min * 60).astype(int), unit="s")

    # Build clean metadata table (with 1.5% missing hub_id/carrier_id in raw logs)
    raw_meta = pd.DataFrame(
        {
            "order_id": order_ids,
            "true_hub_id": hub_id,
            "region": region,
            "category": category,
            "carrier_id": carrier_id,
            "order_value_usd": np.round(rng.lognormal(mean=4.0, sigma=0.6, size=N_ORDERS), 2),
        }
    )

    # Build multi-stage events table
    stages = [
        ("order_placed", placed_dt),
        ("hub_picked_packed", packed_dt),
        ("carrier_dispatched", dispatched_dt),
        ("delivered", delivered_dt),
    ]
    event_chunks = []
    for st_name, st_dt in stages:
        # Late-arriving ingestion delay: 98.8% within 5 min, 1.2% delayed 12-72h
        late_mask = rng.random(N_ORDERS) < 0.012
        ingest_lag_sec = np.where(
            late_mask,
            rng.integers(12 * 3600, 72 * 3600, size=N_ORDERS),
            rng.integers(5, 300, size=N_ORDERS),
        )
        ingested_dt = st_dt + pd.to_timedelta(ingest_lag_sec, unit="s")

        # Introduce 0.4% clock-skew negative duration on carrier_dispatched
        eff_dt = st_dt.copy()
        if st_name == "carrier_dispatched":
            skew_mask = rng.random(N_ORDERS) < 0.004
            eff_dt = eff_dt.where(~skew_mask, eff_dt - pd.Timedelta(minutes=95))

        chunk = pd.DataFrame(
            {
                "order_id": order_ids,
                "stage": st_name,
                "event_ts_dt": eff_dt,
                "ingested_at": ingested_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "hub_id": hub_id.copy(),
                "carrier_id": carrier_id.copy(),
            }
        )
        # Drop ~0.8% intermediate hub_picked_packed scans (missing intermediate event)
        if st_name == "hub_picked_packed":
            keep_mask = rng.random(N_ORDERS) >= 0.008
            chunk = chunk[keep_mask].reset_index(drop=True)
        event_chunks.append(chunk)

    raw_events = pd.concat(event_chunks, ignore_index=True)

    # Inject 1.5% missing hub_id and 1.2% missing carrier_id
    miss_hub = rng.random(len(raw_events)) < 0.015
    miss_car = rng.random(len(raw_events)) < 0.012
    raw_events.loc[miss_hub, "hub_id"] = None
    raw_events.loc[miss_car, "carrier_id"] = None

    # Inject ~3.2% retry duplicate events (slightly later ingested_at or +15s timestamp)
    n_dups = int(0.032 * len(raw_events))
    dup_rows = raw_events.sample(n=n_dups, random_state=SEED).copy()
    dup_rows["event_ts_dt"] = dup_rows["event_ts_dt"] + pd.to_timedelta(
        rng.integers(2, 45, size=n_dups), unit="s"
    )
    raw_events = pd.concat([raw_events, dup_rows], ignore_index=True)

    # Format timestamps into 4 messy formats and shuffle rows
    raw_events["event_ts_raw"] = _format_messy_timestamps(raw_events["event_ts_dt"], rng)
    raw_events = raw_events.drop(columns=["event_ts_dt"]).sample(frac=1.0, random_state=SEED).reset_index(drop=True)
    raw_events.insert(0, "raw_event_id", [f"EVT_{i:07d}" for i in range(1, len(raw_events) + 1)])

    # Reference tables for ETL & Dimensional Modeling
    dim_hub_ref = pd.DataFrame(
        [
            {"hub_id": h[0], "region": h[1], "hub_name": h[2], "hourly_capacity": h[3]}
            for h in HUBS
        ]
    )
    dim_cat_ref = pd.DataFrame(
        [
            {"category": k, "sla_threshold_min": v["sla_min"], "breach_penalty_usd": v["penalty_usd"]}
            for k, v in CATEGORIES.items()
        ]
    )

    raw_events.to_csv(data_dir / "raw_ops_events.csv", index=False)
    raw_meta.to_csv(data_dir / "raw_orders_meta.csv", index=False)
    dim_hub_ref.to_csv(data_dir / "ref_hubs.csv", index=False)
    dim_cat_ref.to_csv(data_dir / "ref_categories.csv", index=False)

    print(
        f"Generated messy ops logs in {time.perf_counter() - t0:.2f}s | "
        f"Orders: {len(raw_meta):,} | Raw Events: {len(raw_events):,}"
    )


if __name__ == "__main__":
    main()
