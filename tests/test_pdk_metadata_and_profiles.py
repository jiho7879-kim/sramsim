"""Regression tests for user-defined model keys, operating reference points and PDK provenance."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sram_comparison.config import load_config, target_model_key
from sram_comparison.job_generator import generate_jobs
from sram_comparison.models import KPIRecord
from sram_comparison.pdk_metadata import read_pdk_metadata, parse_pdk_version, pair_columns
from sram_comparison.pipeline import plan, report, collect
from sram_comparison.deck_builder import build_job
from sram_comparison.report_writer import write_kpi_csv
from sram_comparison.review_reports import write_review_reports


class PDKMetadataTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.model_a = self.dir / "A.lib"
        self.model_b = self.dir / "B.lib"
        self.model_a.write_text("* (c) test\n* PDK Version: AAA_B-V0.0.0.1\n* remaining header\n.lib x TT\n")
        self.model_b.write_text("* hi\n* PDK Version : NODE_42_PX-V12.3.4\n")
        cfg = yaml.safe_load((ROOT / "config" / "sram_compare.yaml").read_text())
        cfg["comparison"] = {"baseline": "AA", "target": "BB"}
        cfg["models"] = {
            "AA": {"name": "A Display", "spice_lib": str(self.model_a)},
            "BB": {"name": "B Display", "spice_lib": str(self.model_b)},
        }
        cfg["simulator"]["version"] = "2024.09"
        cfg["simulation"]["temperature"] = {"reference": 30, "points": [-40, 30, 125]}
        cfg["simulation"]["vop"] = {"reference": 0.82, "points": [0.60, 0.82, 0.95]}
        cfg["cells"] = {"HD": {
            name: {"spice_model_1": "activeA", "spice_model_2": "activeB", "W": 44, "L": 32, "nfin": 1}
            for name in ("PU", "PG", "PD")
        }}
        cfg["summary_kpi"]["cv_i"]["capacitance_ff"] = {"HD": 8}
        cfg["special_kpi"]["retention"]["cell_vop"] = {}
        self.profile = self.dir / "process.yaml"
        self.profile.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        self.cfg = load_config(self.profile, workspace_root=self.dir, resource_root=ROOT)
        self.output_root = self.dir / "results" / self.cfg["_profile_id"]

    def test_extracts_distinct_node_platform_version(self):
        self.assertEqual(parse_pdk_version("AAA_B-V0.0.0.1"), {
            "pdk_node": "AAA", "pdk_platform": "B", "pdk_version": "V0.0.0.1",
            "pdk_full_version": "AAA_B-V0.0.0.1", "pdk_status": "OK"})
        self.assertEqual(self.cfg["models"]["AA"]["pdk_node"], "AAA")
        self.assertEqual(self.cfg["models"]["BB"]["pdk_node"], "NODE_42")
        self.assertEqual(self.cfg["models"]["BB"]["pdk_platform"], "PX")
        self.assertEqual(self.cfg["models"]["BB"]["pdk_version"], "V12.3.4")
        self.assertEqual(target_model_key(self.cfg), "BB")

    def test_missing_or_malformed_header_is_not_fabricated(self):
        self.assertEqual(read_pdk_metadata(str(self.dir / "absent.lib"))["pdk_status"], "MISSING_FILE")
        self.model_a.write_text("* PDK Version: unexpected\n", encoding="utf-8")
        self.assertEqual(read_pdk_metadata(str(self.model_a))["pdk_status"], "INVALID_FORMAT")

    def test_custom_keys_and_ref_points_generate_expected_jobs(self):
        jobs = generate_jobs(self.cfg, scope="device")
        self.assertEqual(set(job.model_key for job in jobs), {"AA", "BB"})
        self.assertTrue(all(job.pdk_node for job in jobs))
        self.assertTrue(any(job.temp == 125 and job.vop == 0.82 for job in jobs))
        self.assertTrue(any(job.temp == 30 and job.vop == 0.95 for job in jobs))
        self.assertFalse(any(job.temp == -40 and job.vop == 0.95 for job in jobs))
        self.assertEqual(pair_columns(self.cfg)["Target PDK Version"], "V12.3.4")

    def test_job_plan_metadata_and_rendered_deck_version(self):
        jobs = plan(self.cfg, scope="device")
        with (self.output_root / "device" / "diagnostics/run_plan.csv").open(newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertTrue(rows)
        self.assertEqual(next(row["pdk_node"] for row in rows if row["model_key"] == "AA"), "AAA")
        self.assertEqual(next(row["pdk_platform"] for row in rows if row["model_key"] == "BB"), "PX")
        job = next(job for job in jobs if job.model_key == "AA" and job.deck == "tr")
        run_dir = build_job(self.cfg, job, self.dir / "runs" / "process", ROOT / "templates")
        metadata = json.loads((run_dir / "run_metadata.json").read_text())
        self.assertEqual(metadata["pdk_full_version"], "AAA_B-V0.0.0.1")
        deck = (run_dir / metadata["shared_deck"]).read_text()
        self.assertTrue(deck.startswith("* PDK Version: AAA_B-V0.0.0.1\n"))
        old_fp = metadata["simulation_fingerprint"]["fingerprint"]
        self.model_a.write_text("* PDK Version: AAA_B-V0.0.0.2\n")
        updated_cfg = load_config(self.profile, workspace_root=self.dir, resource_root=ROOT)
        updated_job = next(j for j in generate_jobs(updated_cfg, scope="device") if j.run_id == job.run_id)
        new_dir = build_job(updated_cfg, updated_job, self.dir / "runs2", ROOT / "templates")
        new_fp = json.loads((new_dir / "run_metadata.json").read_text())["simulation_fingerprint"]["fingerprint"]
        self.assertNotEqual(old_fp, new_fp)

    def test_reports_output_pdk_columns(self):
        records = [
            KPIRecord(model_key=key, model_name=f"{key} Display", cell="HD", item="SNMR",
                      device="CELL", category="Global", statistic="mean", corner="TT", temp=30,
                      vop=0.82, value_si=0.08 if key == "AA" else 0.09, unit_si="V",
                      source_measure="snmr_diagonal", purpose="dependency",
                      pdk_node=self.cfg["models"][key]["pdk_node"],
                      pdk_platform=self.cfg["models"][key]["pdk_platform"],
                      pdk_version=self.cfg["models"][key]["pdk_version"])
            for key in ("AA", "BB")
        ]
        out = self.dir / "output"
        out.mkdir()
        write_kpi_csv(out / "kpi_results.csv", records)
        report(self.cfg, kpis=records, scope="all")
        for name in ("kpi_results.csv",):
            with (out / name).open(newline="", encoding="utf-8-sig") as f:
                row = next(csv.DictReader(f))
            self.assertEqual(row["pdk_node"], "AAA")
        files = ("reports/dependency_temperature.csv", "reports/dependency_vdd.csv", "reports/special_points.csv", "reports/kpi_summary.csv",
                 "review/model_gap_ranking.csv", "review/trend_alerts.csv")
        for name in files:
            with (self.output_root / "all" / name).open(newline="", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                if name == "review/trend_alerts.csv":
                    self.assertIn("PDK Node", reader.fieldnames, name)
                    self.assertIn("PDK Version", reader.fieldnames, name)
                    continue
                self.assertIn("Baseline PDK Node", reader.fieldnames, name)
                self.assertIn("Target PDK Version", reader.fieldnames, name)
                if name in ("reports/dependency_temperature.csv", "reports/dependency_vdd.csv", "review/model_gap_ranking.csv"):
                    first = next(reader)
                    self.assertEqual(first["Baseline PDK Node"], "AAA", name)
                    self.assertEqual(first["Target PDK Version"], "V12.3.4", name)


if __name__ == "__main__":
    unittest.main()
