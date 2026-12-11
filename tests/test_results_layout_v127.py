"""v1.2.7: every mode writes to results/<profile>/<mode>/; legacy CSVs stay importable."""
import tempfile
import unittest
from pathlib import Path

from sram_comparison.config import load_config
from sram_comparison.job_generator import JOB_SCOPES
from sram_comparison.pipeline import plan, report_archive_dir, results_root
from sram_comparison.result_sources import discover_kpi_sources, scope_from_csv

ROOT = Path(__file__).resolve().parents[1]
HEADER = 'model_key,cell,item,value_si\nmodel_A,HD,SNMR,0.1\n'


class ResultsLayoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.cfg = load_config(ROOT / 'config/sram_compare.yaml', workspace_root=self.work, resource_root=ROOT)
        self.cfg['cells'] = {'HD': self.cfg['cells']['HD']}
        self.base = self.work / 'results' / self.cfg['_profile_id']

    def test_every_mode_same_depth(self):
        for scope in JOB_SCOPES:
            self.assertEqual(results_root(self.cfg, scope), self.base / scope)
            self.assertEqual(report_archive_dir(self.cfg, scope).parent, self.base / scope / '_archive')
        plan(self.cfg, scope='all')
        self.assertTrue((self.base / 'all' / 'diagnostics/run_plan.csv').is_file())
        self.assertFalse((self.base / 'diagnostics/run_plan.csv').exists())

    def test_scope_from_new_and_legacy_paths(self):
        for scope in JOB_SCOPES:
            self.assertEqual(scope_from_csv(self.base / scope / 'kpi_results.csv'), scope)
        self.assertEqual(scope_from_csv(self.base / 'kpi_results.csv'), 'all')
        self.assertEqual(scope_from_csv(self.base / 'modes' / 'margin' / 'kpi_results.csv'), 'margin')

    def test_discover_new_and_legacy(self):
        for rel in ('all', 'margin', '.', 'modes/special'):
            d = self.base / rel
            d.mkdir(parents=True, exist_ok=True)
            (d / 'kpi_results.csv').write_text(HEADER)
        found = {(Path(r['path']).relative_to(self.base.resolve()).as_posix(), r['scope'])
                 for r in discover_kpi_sources(self.work, self.cfg['_profile_id'])}
        self.assertEqual(found, {('all/kpi_results.csv', 'all'), ('margin/kpi_results.csv', 'margin'),
                                 ('kpi_results.csv', 'all'), ('modes/special/kpi_results.csv', 'special')})


if __name__ == '__main__':
    unittest.main()
