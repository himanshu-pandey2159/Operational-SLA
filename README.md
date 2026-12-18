# Operational SLA, Bottleneck & Anomaly Monitor (SwiftCart)

An end-to-end **Marketplace Operations Analytics & Dimensional Modeling** system that ingests **494,397 messy fulfillment stage events**, cleans 4 timestamp formats, deduplicates retries, flags late-arriving telemetry, quarantines clock-skew records, builds a **7-table Star Schema** in SQLite + Power BI, tracks **`p50` / `p90` / `p99`** SLAs in SQL, and runs **Robust MAD anomaly detection & root-cause tracing** (Zero-`scipy`).

## Project Structure

```text
operational-sla-anomaly-monitor/
├── data/
│   ├── raw_ops_events.csv               # 494,397 messy multi-stage logs
│   ├── raw_orders_meta.csv              # 120,000 order metadata records
│   └── ops_warehouse.db                 # Star-schema SQLite warehouse (FK-checked)
├── sql/
│   ├── 01_star_schema_ddl.sql           # 6 dimensions + 2 fact tables + indexes
│   ├── 02_sla_percentiles_by_dim.sql    # Exact SQL p50/p90/p99 via ROW_NUMBER
│   ├── 03_stage_bottleneck_decomposition.sql # Hub x Peak-hour stage breakdown
│   └── 04_daily_regional_anomalies.sql  # Daily p90 + 7d trailing SQL rolling window
├── src/
│   ├── generate_messy_ops_data.py       # Simulates dirty logs + embedded ops spikes
│   ├── etl_clean_and_model.py           # Timestamp/dedup/impute/quarantine ETL + Star load
│   ├── anomaly_and_rca.py               # Robust MAD anomaly detector + Root-Cause tracer
│   └── build_ops_dashboard.py           # Interactive HTML5/SVG Operations Command Center
├── outputs/
│   ├── dashboard/ops_sla_monitor.html   # Interactive SLA & anomaly monitor
│   ├── powerbi/*.csv                    # Star-schema fact & dimension CSVs for Power BI
│   ├── tables/*.csv                     # DQ audit, percentiles, bottlenecks, anomalies
│   └── ops_monitor_summary.json         # Full analytical JSON summary
├── powerbi/
│   └── POWERBI_SLA_MODEL_AND_DAX.md     # Star-schema relationships & DAX measures
├── docs/
│   └── OPERATIONAL_RCA_ACTION_PLAN.md   # Quantified Root-Cause & Action Plan
└── tests/
    └── test_ops_pipeline.py             # Data quality, FK, percentile & anomaly tests
```

## How to Run End-to-End

```bash
python src/generate_messy_ops_data.py
python src/etl_clean_and_model.py
python src/anomaly_and_rca.py
python src/build_ops_dashboard.py
python -m unittest discover -s tests -v
```
