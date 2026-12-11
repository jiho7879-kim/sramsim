"""GUI back-end checks (deliberately independent of PySide6/display server)."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from gui.background_io import (find_reports, preview_csv, save_yaml_profile,
                               scan_job_status, update_model_mapping)


class BackgroundIOTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.profile = self.root / "node.yaml"
        self.profile.write_text((ROOT / "config" / "sram_compare.yaml").read_text(encoding="utf-8"), encoding="utf-8")

    def test_job_status_scanning_counts_all_jobs_but_limits_visible_rows(self):
        args = (str(self.profile), str(self.root), str(ROOT), "special")
        before = scan_job_status(*args, 5)
        self.assertGreater(before["total"], 5)
        self.assertEqual(len(before["rows"]), 5)
        self.assertEqual(before["counts"]["NOT RUN"], before["total"])
        from sram_comparison.config import load_config
        cfg = load_config(self.profile, workspace_root=self.root, resource_root=ROOT)
        runs = self.root / "runs" / cfg["_profile_id"]
        first = before["rows"][0][0]
        run = runs / first
        run.mkdir(parents=True)
        (run / "run_status.json").write_text(json.dumps({"state":"SUBMITTED"}), encoding="utf-8")
        after = scan_job_status(*args, 5)
        self.assertEqual(after["counts"]["SUBMITTED"], 1)
        self.assertEqual(after["counts"]["NOT RUN"], after["total"] - 1)
        self.assertEqual(after["rows"][0][-1], "SUBMITTED")

    def test_gui_model_keys_are_customizable_without_ghost_entries(self):
        old = yaml.safe_load(self.profile.read_text())
        old["models"]["OTHER"] = {"name": "Unrelated model", "spice_lib": "x"}
        new = update_model_mapping(old, {
            "baseline": {"key": "AA", "name": "Revision A", "spice_lib": "/tmp/a.lib"},
            "target": {"key": "BB", "name": "Revision B", "spice_lib": "/tmp/b.lib"},
        })
        self.assertEqual(new["comparison"], {"baseline": "AA", "target": "BB"})
        self.assertEqual(set(new["models"]), {"AA", "BB", "OTHER"})
        self.assertEqual(new["models"]["AA"]["spice_lib"], "/tmp/a.lib")
        with self.assertRaisesRegex(ValueError, "must differ"):
            update_model_mapping(old, {"baseline": {"key": "AA"}, "target": {"key": "AA"}})
        single = update_model_mapping(new, {
            "baseline": {"key": "AA", "name": "Revision A", "spice_lib": "/tmp/a.lib"},
            "target": {"key": "", "name": "", "spice_lib": ""},
        })
        self.assertEqual(single["comparison"]["target"], "")
        self.assertNotIn("BB", single["models"])

    def test_report_list_and_limited_preview(self):
        from sram_comparison.config import load_config
        cfg = load_config(self.profile, workspace_root=self.root, resource_root=ROOT)
        output = self.root / "results" / cfg["_profile_id"]
        output.mkdir(parents=True)
        report = output / "report.csv"
        with report.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "value"])
            writer.writerows([[i, "x"] for i in range(700)])
        listed = find_reports(str(self.profile), str(self.root), str(ROOT))
        self.assertEqual(len(listed["files"]), 1)
        shown = preview_csv(str(report), 250)
        self.assertEqual(shown["headers"], ["id", "value"])
        self.assertEqual(len(shown["rows"]), 250)

    def test_save_profile_validates_and_preserves_backup_on_error(self):
        current = self.profile.read_text(encoding="utf-8")
        config = yaml.safe_load(current)
        config["tr"]["deltal_nm"]["PD"] = 3.0
        new_yaml = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
        save_yaml_profile(str(self.profile), str(self.root), str(ROOT), new_yaml)
        self.assertEqual(self.profile.read_text(encoding="utf-8"), new_yaml)
        self.assertEqual(self.profile.with_suffix(".yaml.bak").read_text(encoding="utf-8"), current)
        with self.assertRaises(Exception):
            save_yaml_profile(str(self.profile), str(self.root), str(ROOT), "invalid: [\n")
        self.assertEqual(self.profile.read_text(encoding="utf-8"), new_yaml)


if __name__ == "__main__":
    unittest.main()
