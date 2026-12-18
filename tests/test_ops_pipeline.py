"""Automated verification tests for the Operational SLA & Anomaly Monitor."""

from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestOpsSlaPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db_path = PROJECT_ROOT / "data" / "ops_warehouse.db"
        cls.tables_dir = PROJECT_ROOT / "outputs" / "tables"
        cls.powerbi_dir = PROJECT_ROOT / "outputs" / "powerbi"
        cls.summary = json.loads(
            (cls.PROJECT_ROOT if hasattr(cls, "PROJECT_ROOT") else PROJECT_ROOT / "outputs" / "ops_monitor_summary.json").read_text(encoding="utf-8")
        )

    def test_zero_scipy_used(self) -> None:
        for p in (PROJECT_ROOT / "src").glob("*.py"):
            txt = p.read_text(encoding="utf-8")
            self.assertNotIn("import scipy", txt)
            self.assertNotIn("from scipy", txt)

    def test_dq_cleaning_and_star_schema_fk_integrity(self) -> None:
        dq = dict(zip(
            pd.read_csv(self.tables_dir / "dq_audit_summary.csv")["metric"],
            pd.read_csv(self.tables_dir / "dq_audit_summary.csv")["count"],
        ))
        self.assertGreater(dq["duplicate_retry_events_removed"], 10_000)
        self.assertGreater(dq["orders_quarantined_missing_stage"], 0)
        self.assertGreater(dq["orders_quarantined_negative_duration"], 0)

        with sqlite3.connect(str(self.db_path)) as conn:
            fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
            self.assertEqual(fk_errors, [], f"Foreign key violations: {fk_errors}")
            neg_dur = conn.execute(
                "SELECT COUNT(*) FROM fact_order_sla WHERE placed_to_packed_min < 0 OR packed_to_dispatched_min < 0 OR dispatched_to_delivered_min < 0"
            ).fetchone()[0]
            self.assertEqual(neg_dur, 0)

    def test_percentiles_monotonicity(self) -> None:
        for row in self.summary["sla_by_category_region"]:
            self.assertLessEqual(row["p50_min"], row["p90_min"])
            self.assertLessEqual(row["p90_min"], row["p99_min"])

    def test_anomaly_and_peak_bottleneck_detected(self) -> None:
        naw = [a for a in self.summary["anomaly_root_causes"] if a["region"] == "NA_West"][0]
        for dt in ["2026-10-19", "2026-10-20", "2026-10-21", "2026-10-22", "2026-10-23"]:
            self.assertIn(dt, naw["anomaly_dates"])

        peak_rows = {
            (r["hub_id"], r["peak_bucket"]): r
            for r in self.summary["stage_bottlenecks"]
        }
        self.assertGreater(
            peak_rows[("HUB_NAE_02", "Peak (17-20h)")]["p90_pack_min"],
            peak_rows[("HUB_NAE_02", "Off-Peak")]["p90_pack_min"] * 2.0,
        )

    def test_powerbi_and_dashboard_artifacts_exist(self) -> None:
        html_path = PROJECT_ROOT / "outputs" / "dashboard" / "ops_sla_monitor.html"
        self.assertTrue(html_path.exists())
        self.assertNotIn("__OPS_JSON__", html_path.read_text(encoding="utf-8"))
        for fname in [
            "dim_date.csv", "dim_hour.csv", "dim_region.csv", "dim_hub.csv",
            "dim_category.csv", "dim_carrier.csv", "fact_order_sla.csv",
        ]:
            self.assertTrue((self.powerbi_dir / fname).exists(), f"Missing {fname}")


if __name__ == "__main__":
    unittest.main()
