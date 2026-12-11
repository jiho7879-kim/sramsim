"""Regression tests for Fixed Corner variation switches (v1.2.3)."""
import tempfile
import unittest
from pathlib import Path

from sram_comparison.config import load_config
from sram_comparison.deck_builder import _placeholder_values
from sram_comparison.job_generator import generate_jobs
from sram_comparison.utils import render_placeholders

ROOT = Path(__file__).resolve().parents[1]
GLOBAL_FIXED_CORNERS = {"FFG", "SSG", "SFG", "FSG"}


class FixedCornerVariationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.cfg = load_config(
            ROOT / "config" / "sram_compare.yaml",
            workspace_root=cls._tmp.name,
            resource_root=ROOT,
        )
        cls.corner_jobs = generate_jobs(cls.cfg, "corner_spec")
        cls.device_jobs = generate_jobs(cls.cfg, "device")
        cls.tr_template = (ROOT / "templates" / "tr.in.tpl").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _job(self, jobs, *, corner, variation=None, mc_enabled=None, deck="tr"):
        return next(
            job for job in jobs
            if job.deck == deck
            and job.corner == corner
            and (variation is None or job.variation == variation)
            and (mc_enabled is None or job.mc_enabled is mc_enabled)
        )

    def _rendered_switch_line(self, job):
        values = _placeholder_values(self.cfg, job)
        rendered = render_placeholders(self.tr_template, values)
        line = next(line for line in rendered.splitlines() if ".param mc_global=" in line)
        return values, line.strip()

    def test_fixed_functional_corners_use_local_switches(self):
        for corner in ("TT", "FF", "SS", "FS", "SF", "FFPG", "SSPG"):
            with self.subTest(corner=corner):
                job = self._job(self.corner_jobs, corner=corner, variation="fixed", mc_enabled=False, deck="isb")
                values, line = self._rendered_switch_line(job)
                self.assertEqual((values["GLOBAL"], values["LOCAL_RDF"], values["LOCAL_GEO"]), (0, 1, 1))
                self.assertEqual(line, ".param mc_global=0 fet_dop_mm=1 fet_geo_mm=1")
                self.assertEqual(values["ARE_YOU_MONTE"], 0)

    def test_fixed_global_corners_use_global_switch(self):
        for corner in sorted(GLOBAL_FIXED_CORNERS):
            with self.subTest(corner=corner):
                job = self._job(self.corner_jobs, corner=corner, variation="fixed", mc_enabled=False, deck="isb")
                values, line = self._rendered_switch_line(job)
                self.assertEqual((values["GLOBAL"], values["LOCAL_RDF"], values["LOCAL_GEO"]), (1, 0, 0))
                self.assertEqual(line, ".param mc_global=1 fet_dop_mm=0 fet_geo_mm=0")
                self.assertEqual(values["ARE_YOU_MONTE"], 0)

    def test_monte_carlo_variations_remain_yaml_driven(self):
        global_job = self._job(self.device_jobs, corner="TT", variation="global", mc_enabled=True)
        values, line = self._rendered_switch_line(global_job)
        expected = self.cfg["variation"]["global"]
        self.assertEqual(
            (values["GLOBAL"], values["LOCAL_RDF"], values["LOCAL_GEO"]),
            (expected["mc_global"], expected["local_rdf"], expected["local_geo"]),
        )
        self.assertEqual(values["ARE_YOU_MONTE"], 1)
        self.assertEqual(line, ".param mc_global=1 fet_dop_mm=0 fet_geo_mm=0")

        grand_job = self._job(self.corner_jobs, corner="FFG", variation="grand", mc_enabled=True)
        values, line = self._rendered_switch_line(grand_job)
        expected = self.cfg["variation"]["grand"]
        self.assertEqual(
            (values["GLOBAL"], values["LOCAL_RDF"], values["LOCAL_GEO"]),
            (expected["mc_global"], expected["local_rdf"], expected["local_geo"]),
        )
        self.assertEqual(values["ARE_YOU_MONTE"], 1)
        self.assertEqual(line, ".param mc_global=1 fet_dop_mm=1 fet_geo_mm=1")


if __name__ == "__main__":
    unittest.main()
