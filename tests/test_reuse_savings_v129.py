"""v1.2.9 reuse savings: same-batch dedup, Corner Spec and Special fixed from Grand."""
import os
import stat
import tempfile
import unittest
from pathlib import Path

from sram_comparison.calculator import add_derived_special, calculate_run_kpis
from sram_comparison.config import load_config
from sram_comparison.deck_builder import build_all
from sram_comparison.job_generator import generate_jobs
from sram_comparison.matrix_planner import estimate_matrix
from sram_comparison.models import ParsedRun
from sram_comparison.reuse import read_metadata, resolved_result_dir
from sram_comparison.runner import run_all

ROOT = Path(__file__).resolve().parents[1]


class ReuseSavingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.work = Path(self._tmp.name)
        self.cfg = load_config(ROOT / "config" / "sram_compare.yaml",
                               workspace_root=self.work, resource_root=ROOT)

    def tearDown(self):
        self._tmp.cleanup()

    # --- Corner Spec ---------------------------------------------------------
    def test_corner_spec_has_no_fixed_tr_or_snmr_jobs(self):
        for scope in ("corner_spec", "corner_spec_full_temp"):
            jobs = generate_jobs(self.cfg, scope)
            self.assertFalse([j for j in jobs if j.deck in {"tr", "snmr_iread"} and not j.mc_enabled])
            # The Grand job that supplies the fixed values exists for every corner/temp.
            for deck in ("tr", "snmr_iread"):
                grand = {(j.model_key, j.cell, j.corner, j.temp) for j in jobs
                         if j.deck == deck and j.variation == "grand"}
                iwrite = {(j.model_key, j.cell, j.corner, j.temp) for j in jobs if j.deck == "iwrite"}
                self.assertEqual(grand, iwrite)

    def test_corner_spec_fixed_values_from_grand_first_sample(self):
        jobs = generate_jobs(self.cfg, "corner_spec")
        tr = next(j for j in jobs if j.deck == "tr" and j.variation == "grand" and j.corner == "SSG")
        recs = calculate_run_kpis(ParsedRun(tr, {"vtsat1_pg": [0.31, 0.35, 0.29]}, {}, []), self.cfg)
        fixed = [r for r in recs if r.statistic == "Fixed" and r.source_measure == "vtsat1_pg@mc_first"]
        self.assertEqual(len(fixed), 1)
        self.assertAlmostEqual(fixed[0].value_si, 0.31)
        self.assertEqual(fixed[0].purpose, "corner_spec")

        snmr = next(j for j in jobs if j.deck == "snmr_iread" and j.variation == "grand" and j.corner == "FFG")
        recs = calculate_run_kpis(ParsedRun(snmr, {"snmr_iread": [-2e-5, -3e-5, -1e-5]}, {}, []), self.cfg)
        fixed = [r for r in recs if r.item == "Iread" and r.statistic == "Fixed"]
        self.assertEqual(len(fixed), 1)
        self.assertAlmostEqual(fixed[0].value_si, 2e-5)

    # --- Special Iread summary ----------------------------------------------
    def test_iread_center_fixed_jobs_replaced_by_worst_grand(self):
        for scope in ("all", "margin", "special"):
            jobs = generate_jobs(self.cfg, scope)
            self.assertFalse([j for j in jobs if j.purpose == "iread_summary_center"], scope)
            self.assertTrue([j for j in jobs if j.purpose == "iread_summary_sigma"], scope)
        # TT nominal: Grand dependency exists only in all/margin; Special keeps the fixed job.
        has_nominal = lambda s: any(j.purpose == "iread_summary_nominal" for j in generate_jobs(self.cfg, s))
        self.assertFalse(has_nominal("all"))
        self.assertFalse(has_nominal("margin"))
        self.assertTrue(has_nominal("special"))

    def test_iread_summary_from_grand_first_sample_pairs_with_sigma(self):
        jobs = generate_jobs(self.cfg, "special")
        grand = next(j for j in jobs if j.deck == "snmr_iread" and j.purpose == "worst_margin_temp_low_v"
                     and j.corner == "SSG" and j.temp == -40)
        sigma = next(j for j in jobs if j.purpose == "iread_summary_sigma" and j.corner == "SSG"
                     and j.model_key == grand.model_key and j.cell == grand.cell)
        recs = calculate_run_kpis(ParsedRun(grand, {"snmr_iread": [-20e-6, -21e-6, -19e-6]}, {}, []), self.cfg)
        recs += calculate_run_kpis(ParsedRun(sigma, {"snmr_iread": [-20e-6, -22e-6, -18e-6]}, {}, []), self.cfg)
        center = [r for r in recs if r.item == "Iread_Fixed"]
        self.assertEqual(len(center), 1)
        self.assertEqual(center[0].purpose, "iread_summary_center")
        self.assertAlmostEqual(center[0].value_si, 20e-6)
        derived = add_derived_special(recs, self.cfg)
        self.assertTrue([r for r in derived if r.item == "Iread_Minus6Sigma"])
        self.assertTrue([r for r in derived if r.item == "Iread_Worst"])

        # All mode: TT nominal from the dependency Grand at TT/25C/VOP.
        dep = next(j for j in generate_jobs(self.cfg, "all") if j.deck == "snmr_iread"
                   and j.purpose == "dependency" and j.variation == "grand" and j.corner == "TT"
                   and j.temp == 25 and j.vop == 0.75)
        recs = calculate_run_kpis(ParsedRun(dep, {"snmr_iread": [-30e-6, -31e-6]}, {}, []), self.cfg)
        nominal = [r for r in recs if r.item == "Iread_Fixed"]
        self.assertEqual([r.purpose for r in nominal], ["iread_summary_nominal"])

    # --- Same-batch dedup ----------------------------------------------------
    def _fake_simulator(self):
        script = self.work / "fake_primesim.sh"
        count = self.work / "calls.txt"
        script.write_text(f"#!/bin/sh\necho call >> '{count}'\nprintf 'isb temper\\n1e-12 25\\n' > out.md0\n", encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        self.cfg["simulator"]["executable"] = str(script)
        self.cfg["simulator"]["version"] = "T-2026"
        return count

    def test_same_input_jobs_in_one_batch_run_once(self):
        count = self._fake_simulator()
        jobs = [j for j in generate_jobs(self.cfg, "all")
                if j.deck == "isb" and j.corner == "TT" and j.temp == 25 and j.vop == 0.75
                and j.model_key == "model_A" and j.cell == "HD"]
        self.assertEqual(sorted(j.purpose for j in jobs), ["fixed_dependency", "isb_summary"])
        runs = self.work / "runs"
        build_all(self.cfg, jobs, runs, ROOT)
        plan = estimate_matrix(jobs, runs)
        self.assertEqual(plan["counts"], {"SUBMIT_AFTER_BUILD": 1, "SAME_BATCH_DUPLICATE": 1})

        results = run_all(self.cfg, jobs, runs)
        self.assertEqual(len(count.read_text().splitlines()), 1)
        self.assertEqual([r["state"] for r in results], ["COMPLETED", "COMPLETED"])
        follower = next(r for r in results if r.get("completed_via") == "same-batch-reuse")
        leader_id = follower["reused_from"]
        follower_dir = runs / follower["run_id"]
        self.assertEqual(resolved_result_dir(follower_dir), runs / leader_id)
        self.assertEqual(read_metadata(follower_dir)["reuse"]["source_run_id"], leader_id)

        # A second invocation reuses everything without calling the simulator.
        run_all(self.cfg, jobs, runs)
        self.assertEqual(len(count.read_text().splitlines()), 1)

    def test_force_submits_every_job(self):
        count = self._fake_simulator()
        jobs = [j for j in generate_jobs(self.cfg, "all")
                if j.deck == "isb" and j.corner == "TT" and j.temp == 25 and j.vop == 0.75
                and j.model_key == "model_A" and j.cell == "HD"]
        runs = self.work / "runs"
        build_all(self.cfg, jobs, runs, ROOT)
        run_all(self.cfg, jobs, runs, force=True)
        self.assertEqual(len(count.read_text().splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
