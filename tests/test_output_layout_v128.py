"""v1.2.8: grouped output file names and per-mode report selection."""
import tempfile
import unittest
from pathlib import Path

from sram_comparison.config import load_config
from sram_comparison.job_generator import generate_jobs
from sram_comparison.output_layout import OUTPUT_FILES
from sram_comparison.pipeline import reports_for_jobs

ROOT = Path(__file__).resolve().parents[1]


class OutputLayoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cfg = load_config(ROOT / 'config/sram_compare.yaml', workspace_root=self.temp.name, resource_root=ROOT)
        self.cfg['cells'] = {'HD': self.cfg['cells']['HD']}

    def test_layout_groups(self):
        self.assertEqual(OUTPUT_FILES['kpi_results'], 'kpi_results.csv')
        for key, rel in OUTPUT_FILES.items():
            if key != 'kpi_results':
                self.assertIn(rel.split('/')[0], {'reports', 'review', 'diagnostics'})
        self.assertEqual(len(set(OUTPUT_FILES.values())), len(OUTPUT_FILES))

    def test_reports_only_for_modes_with_jobs(self):
        expected = {
            'all': {'temperature', 'vdd', 'special', 'kpi_summary'},
            'device': {'temperature', 'vdd'},
            'margin': {'temperature', 'vdd', 'special', 'kpi_summary'},
            'special': {'temperature', 'special', 'kpi_summary'},
            'corner_spec': {'corner_spec'},
            'corner_spec_full_temp': {'corner_spec'},
        }
        for scope, wanted in expected.items():
            self.assertEqual(reports_for_jobs(generate_jobs(self.cfg, scope), self.cfg), wanted, scope)


if __name__ == '__main__':
    unittest.main()
