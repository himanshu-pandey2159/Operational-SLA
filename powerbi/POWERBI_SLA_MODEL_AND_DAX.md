# Power BI Star-Schema Model & DAX Measures (Operational SLA Monitor)

Import the cleaned star-schema CSV tables from `outputs/powerbi/` into Power BI Desktop (**Get Data → Text/CSV**).

## 1. Star-Schema Relationships

| Table | Role | Key | Cardinality |
| --- | --- | --- | --- |
| `fact_order_sla` | Fact (`118,586` clean orders) | `date_key`, `hour_key`, `region_key`, `hub_key`, `category_key`, `carrier_key` | Many (`*`) |
| `dim_date` | Date Dimension (`60` days) | `date_key` | `1:*` → `fact_order_sla` |
| `dim_hour` | Hour / Peak Dimension (`24` hrs) | `hour_key` | `1:*` → `fact_order_sla` |
| `dim_region` | Region Dimension (`4` regions) | `region_key` | `1:*` → `fact_order_sla` |
| `dim_hub` | Hub Dimension (`6` hubs) | `hub_key` | `1:*` → `fact_order_sla` |
| `dim_category` | Category & SLA Thresholds (`4` cats) | `category_key` | `1:*` → `fact_order_sla` |
| `dim_carrier` | Carrier Dimension (`4` carriers) | `carrier_key` | `1:*` → `fact_order_sla` |

## 2. Production DAX Measures

```dax
Clean Orders = COUNTROWS(fact_order_sla)

SLA Breaches = SUM(fact_order_sla[sla_breached_flag])

SLA Breach % = DIVIDE([SLA Breaches], [Clean Orders], 0)

Total SLA Penalty (USD) = SUM(fact_order_sla[sla_penalty_usd])

Annualized Penalty Run-Rate (USD) =
[Total SLA Penalty (USD)] * DIVIDE(365, DISTINCTCOUNT(dim_date[full_date]), 1)

Turnaround Mean (min) = AVERAGE(fact_order_sla[total_turnaround_min])

Turnaround p50 (min) = PERCENTILE.INC(fact_order_sla[total_turnaround_min], 0.50)

Turnaround p90 (min) = PERCENTILE.INC(fact_order_sla[total_turnaround_min], 0.90)

Turnaround p99 (min) = PERCENTILE.INC(fact_order_sla[total_turnaround_min], 0.99)

Pack p90 (min) = PERCENTILE.INC(fact_order_sla[placed_to_packed_min], 0.90)

Dispatch p90 (min) = PERCENTILE.INC(fact_order_sla[packed_to_dispatched_min], 0.90)

Peak vs Off-Peak Pack p90 Delta (min) =
VAR PeakP90 =
    CALCULATE([Pack p90 (min)], dim_hour[peak_bucket] = "Peak (17-20h)")
VAR OffPeakP90 =
    CALCULATE([Pack p90 (min)], dim_hour[peak_bucket] = "Off-Peak")
RETURN PeakP90 - OffPeakP90
```
