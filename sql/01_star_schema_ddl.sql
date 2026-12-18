-- 01_star_schema_ddl.sql
-- Star-Schema Dimensional Model for Marketplace Operational SLA Monitoring.
-- Executed by src/etl_clean_and_model.py after cleaning raw logs.

DROP TABLE IF EXISTS fact_order_sla;
DROP TABLE IF EXISTS fact_stage_events;
DROP TABLE IF EXISTS dim_date;
DROP TABLE IF EXISTS dim_hour;
DROP TABLE IF EXISTS dim_region;
DROP TABLE IF EXISTS dim_hub;
DROP TABLE IF EXISTS dim_category;
DROP TABLE IF EXISTS dim_carrier;

CREATE TABLE dim_date (
    date_key        INTEGER PRIMARY KEY,  -- YYYYMMDD
    full_date       TEXT NOT NULL,
    day_of_week     TEXT NOT NULL,
    day_num_of_week INTEGER NOT NULL,
    is_weekend      INTEGER NOT NULL
);

CREATE TABLE dim_hour (
    hour_key        INTEGER PRIMARY KEY,  -- 0..23
    hour_label      TEXT NOT NULL,
    peak_bucket     TEXT NOT NULL         -- 'Peak (17-20h)' vs 'Off-Peak'
);

CREATE TABLE dim_region (
    region_key      INTEGER PRIMARY KEY,
    region_name     TEXT NOT NULL UNIQUE
);

CREATE TABLE dim_hub (
    hub_key         INTEGER PRIMARY KEY,
    hub_id          TEXT NOT NULL UNIQUE,
    region_key      INTEGER NOT NULL REFERENCES dim_region(region_key),
    hub_name        TEXT NOT NULL,
    hourly_capacity INTEGER NOT NULL
);

CREATE TABLE dim_category (
    category_key        INTEGER PRIMARY KEY,
    category_name       TEXT NOT NULL UNIQUE,
    sla_threshold_min   REAL NOT NULL,
    breach_penalty_usd  REAL NOT NULL
);

CREATE TABLE dim_carrier (
    carrier_key     INTEGER PRIMARY KEY,
    carrier_id      TEXT NOT NULL UNIQUE
);

CREATE TABLE fact_order_sla (
    order_id                  TEXT PRIMARY KEY,
    date_key                  INTEGER NOT NULL REFERENCES dim_date(date_key),
    hour_key                  INTEGER NOT NULL REFERENCES dim_hour(hour_key),
    region_key                INTEGER NOT NULL REFERENCES dim_region(region_key),
    hub_key                   INTEGER NOT NULL REFERENCES dim_hub(hub_key),
    category_key              INTEGER NOT NULL REFERENCES dim_category(category_key),
    carrier_key               INTEGER NOT NULL REFERENCES dim_carrier(carrier_key),
    placed_ts_utc             TEXT NOT NULL,
    delivered_ts_utc          TEXT NOT NULL,
    order_value_usd           REAL NOT NULL,
    placed_to_packed_min      REAL NOT NULL,
    packed_to_dispatched_min  REAL NOT NULL,
    dispatched_to_delivered_min REAL NOT NULL,
    total_turnaround_min      REAL NOT NULL,
    sla_threshold_min         REAL NOT NULL,
    sla_breached_flag         INTEGER NOT NULL,
    breach_minutes            REAL NOT NULL,
    sla_penalty_usd           REAL NOT NULL,
    has_late_arriving_event   INTEGER NOT NULL
);

CREATE TABLE fact_stage_events (
    event_id          INTEGER PRIMARY KEY,
    order_id          TEXT NOT NULL REFERENCES fact_order_sla(order_id),
    stage             TEXT NOT NULL,
    event_ts_utc      TEXT NOT NULL,
    ingested_at_utc   TEXT NOT NULL,
    is_late_arriving  INTEGER NOT NULL,
    hub_key           INTEGER NOT NULL REFERENCES dim_hub(hub_key),
    carrier_key       INTEGER NOT NULL REFERENCES dim_carrier(carrier_key)
);

CREATE INDEX idx_fact_sla_date_reg ON fact_order_sla(date_key, region_key);
CREATE INDEX idx_fact_sla_hub_hr ON fact_order_sla(hub_key, hour_key);
CREATE INDEX idx_fact_sla_cat_car ON fact_order_sla(category_key, carrier_key);
CREATE INDEX idx_fact_events_order ON fact_stage_events(order_id, stage);
