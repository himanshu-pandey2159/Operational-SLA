# Operational Root-Cause Analysis & Action Plan

**Scope:** 494,397 raw fulfillment stage logs → **118,586 clean orders** across 60 days (`2026-09-15` to `2026-11-13`)  
**Current SLA Performance:** **9.18% overall breach rate** (`10,882` breached orders) | **\$177,970 in 60-day SLA penalties** (**\$1.08M annualized run-rate**)

---

## 1. Data Quality & Ingestion Audit Findings
Before computing SLAs, the ETL pipeline ([etl_clean_and_model.py](file:///C:/Users/hp/.gemini/antigravity/scratch/operational-sla-anomaly-monitor/src/etl_clean_and_model.py)) resolved four telemetry defects:
- **Timestamp Normalization (`494,397` rows):** Standardized ISO-Z (`306,449`), US 12-hour (`79,147`), Unix epoch (`59,166`), and `+05:30` offset strings (`49,635`) to UTC.
- **Deduplication & Imputation:** Removed **15,330 duplicate retry events** and imputed **7,430 missing `hub_id`** + **5,990 missing `carrier_id`** fields from order metadata.
- **Quarantine & Late Telemetry:** Flagged **5,597 late-arriving events** (`>6h` ingestion lag) and quarantined **1,414 corrupted orders** (`933` missing `hub_picked_packed` scans; `481` negative clock-skew durations).

---

## 2. Why Averages Lie: `p50` vs `p90` vs `p99`

| Category | SLA Threshold | Mean | p50 | p90 | p99 | Breach % | 60d Penalty |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Fresh_Grocery** | 90 min | 69.2m | 61.1m | **102.2m** | **190.9m** | 13.65% | **\$65,340** |
| **Electronics** | 240 min | 164.7m | 148.7m | 233.5m | **436.7m** | 9.06% | **\$63,800** |
| **Urgent_Pharmacy** | 60 min | 49.8m | 41.5m | **78.7m** | **172.9m** | 15.28% | **\$46,350** |
| **Apparel** | 360 min | 191.1m | 182.6m | 261.1m | 356.9m | 0.92% | \$2,480 |

Every breaching category passes SLA at both **mean** and **p50**, proving that SLA monitoring on averages masks severe tail failures (`p90` / `p99`).

---

## 3. Top 3 Root Causes & Quantified Action Plan

### Root Cause #1: Peak-Hour (`17:00–20:00`) Packing Queue Congestion at Newark (`HUB_NAE_02`) & Frankfurt (`HUB_EU_01`)
- **Evidence:** Only **11.77%** of total order volume (`13,954` orders) occurs during `17:00–20:00` at these two hubs, yet they drive **\$96,044 (53.97% of all company penalties!)**:
  - `HUB_NAE_02` Peak: `p90` pack time jumps from `45.9m` (off-peak) to **`134.6m`**, driving a **44.90% breach rate** (**\$55,185**).
  - `HUB_EU_01` Peak: `p90` pack time jumps from `46.6m` (off-peak) to **`137.6m`**, driving a **45.63% breach rate** (**\$40,859**).
- **Action Plan:**
  1. Introduce a staggered `16:30–21:00` flex packing shift (+25% headcount during peak) at `HUB_NAE_02` and `HUB_EU_01`.
  2. Route `Urgent_Pharmacy` and `Fresh_Grocery` to fast-lane pick queues ahead of `Apparel` during `17:00–20:00` (Apparel has a 360m SLA and only 0.92% breach rate).
- **Expected Impact:** Eliminates ~70% of peak packing delay → **~\$67,200 saved per 60 days (~\$409k/yr)**.

### Root Cause #2: Weekend Electronics Fraud/QA Hold (`p99` Tail Spike)
- **Evidence:** `Electronics` stays healthy Mon–Fri (`p90 = 211.2m`, `p99 = 300.5m`, **4.76% breach**), but on weekends (`Sat–Sun`) `p90` spikes to **`368.4m`** and `p99` to **`484.8m`** (**20.81% breach** — 4.4x weekday rate).
- **Action Plan:** Shift weekend manual QA review to automated risk-scoring for repeat buyers and add dedicated weekend QA coverage for high-value orders (`> \$200`).
- **Expected Impact:** Cuts weekend Electronics breaches by ~60% → **~\$28,000 saved per 60 days (~\$170k/yr)**.

### Root Cause #3: `NA_West` Regional Dispatch Outage (`Oct 19–23`) at `HUB_NAW_01` & `CARRIER_APEX`
- **Evidence:** Trailing Robust MAD anomaly detection (`|Z| >= 3.5`) flagged `NA_West` hitting **`332.4m` p90** and **53.03% breach rate** (**\$28,409** in anomaly-window penalties). Stage trace isolated `packed_to_dispatched` jumping **+59 to +64 min** (`~21.4m → 80.5–85.2m`) at `HUB_NAW_01` and on `CARRIER_APEX` (including `HUB_NAW_02 × CARRIER_APEX`).
- **Action Plan:** Wire the Robust MAD `p90` alert (`Z >= 3.5` on hourly/4-hour `packed_to_dispatched`) directly to automated carrier overflow routing (`CARRIER_APEX → CARRIER_PRIME` / `CARRIER_SWIFT` fallback) and add hub-level dock-scan SLA alerts at `HUB_NAW_01`.
- **Expected Impact:** Caps multi-day carrier outages to <4 hours → prevents **~\$22,000+ per outage event**.
