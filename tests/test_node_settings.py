"""Tests that the CLI, templates, and simplified YAML share the same Delta-L setting."""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sram_comparison.config import load_config, unconfigured_fields
from sram_comparison.job_generator import generate_jobs
from sram_comparison.deck_builder import build_job
from sram_comparison.pipeline import precheck


class SharedNodeConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.raw = yaml.safe_load((ROOT / "config" / "sram_compare.yaml").read_text())
        self.path = self.home / "node.yaml"

    def write(self):
        self.path.write_text(yaml.safe_dump(self.raw), encoding="utf-8")
        return load_config(self.path, workspace_root=self.home, resource_root=ROOT)

    def test_defaults_legacy_yaml_2nm_all_three(self):
        self.raw.pop("tr")
        cfg = self.write()
        self.assertEqual(cfg["tr"]["deltal_nm"], {"PU": 2.0, "PG": 2.0, "PD": 2.0})

    def test_node_global_delta_render(self):
        self.raw["tr"]["deltal_nm"] = {"PU": 1.2, "PG": 3.4, "PD": 0.6}
        cfg = self.write()
        jobs = generate_jobs(cfg, scope="device")
        assert jobs
        trjob = next(j for j in jobs if j.deck == "tr" and j.cell == "HD")
        trjob_hc = next(j for j in jobs if j.deck == "tr" and j.cell == "HC")
        for j in (trjob, trjob_hc):
            run_dir = build_job(cfg, j, self.home / "runs", ROOT / "templates")
            import json
            metadata = json.loads((run_dir / "run_metadata.json").read_text())
            text = (run_dir / metadata["shared_deck"]).read_text()
            for dev, nm in (("PU", 1.2), ("PG", 3.4), ("PD", 0.6)):
                self.assertIn(f".param {dev}_deltal='{nm:g}*1n'", text)
            self.assertNotIn("#TR_DELTAL_", text)

    def test_invalid_delta_rejected(self):
        self.raw["tr"]["deltal_nm"]["PD"] = -0.1
        with self.assertRaisesRegex(ValueError, "tr.deltal_nm.PD"):
            self.write()

    def test_length_must_exceed_node_delta(self):
        self.raw["cells"]["HD"]["PU"]["L"] = 1.0
        with self.assertRaisesRegex(ValueError, "cells.HD.PU.L"):
            self.write()

    def test_masked_inputs_not_runnable(self):
        cfg = self.write()
        issues = unconfigured_fields(cfg)
        self.assertIn("simulator.version", issues)
        self.assertIn("models.model_A.spice_lib", issues)
        self.assertIn("cells.HD.PU.W", issues)

    def test_deltal_input_changes_fingerprint(self):
        cfg1 = self.write()
        job1 = next(j for j in generate_jobs(cfg1, scope="device") if j.deck == "tr")
        dir1 = build_job(cfg1, job1, self.home / "runs1", ROOT / "templates")
        import json
        fp1 = json.loads((dir1 / "run_metadata.json").read_text())["simulation_fingerprint"]["fingerprint"]
        self.raw["tr"]["deltal_nm"]["PG"] = 4.5
        cfg2 = self.write()
        job2 = next(j for j in generate_jobs(cfg2, scope="device") if j.deck == "tr")
        dir2 = build_job(cfg2, job2, self.home / "runs2", ROOT / "templates")
        fp2 = json.loads((dir2 / "run_metadata.json").read_text())["simulation_fingerprint"]["fingerprint"]
        self.assertNotEqual(fp1, fp2)

    def test_precheck_template_resolution(self):
        cfg = self.write()
        result = precheck(cfg, scope="device")
        render = [r for r in result["rows"] if r["Section"] == "Deck render"]
        self.assertTrue(render)
        self.assertEqual(render[0]["Status"], "PASS")
        self.assertGreater(result["error"], 0)  # Redacted PDK details must block execution.


if __name__ == "__main__":
    unittest.main()
