"""v1.2.11: a profile may list any subset of cells (HD only, HD+HC, ...).

Per-cell settings for cells that are not under `cells` (e.g. the ULL
retention cell_vop in an HD/HC profile) are ignored instead of failing
config validation, and precheck reports them as a WARN.
"""
import csv
import tempfile
import unittest
from pathlib import Path

import yaml

from contextlib import redirect_stdout
from io import StringIO

from gui.background_io import save_yaml_profile
from sram_comparison.calculator import expected_measures_for_job
from sram_comparison.config import load_config, retention_vop_for_cell, unused_cell_entries
from sram_comparison.job_generator import generate_jobs
from sram_comparison.pipeline import report, results_root, runs_root
from sram_comparison.precheck import run_precheck

ROOT = Path(__file__).resolve().parents[1]


class CellSubsetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.raw = yaml.safe_load((ROOT / 'config/sram_compare.yaml').read_text(encoding='utf-8'))

    def _load(self, cells, mutate=None):
        raw = yaml.safe_load(yaml.safe_dump(self.raw))
        raw['cells'] = {name: raw['cells'][name] for name in cells}
        if mutate:
            mutate(raw)
        path = self.dir / ('_'.join(cells) + '.yaml')
        path.write_text(yaml.safe_dump(raw), encoding='utf-8')
        return load_config(path, workspace_root=self.dir, resource_root=ROOT)

    def _precheck(self, cfg, scope='special'):
        result = run_precheck(cfg, scope=scope, resource_root=ROOT, output_dir=self.dir / 'out')
        with result['report'].open(encoding='utf-8-sig') as f:
            return {r['Check']: r for r in csv.DictReader(f) if r['Section'] == 'Configuration'}

    def test_any_cell_subset_loads_and_plans_only_those_cells(self):
        for cells in (['HD'], ['HC'], ['ULL'], ['HD', 'HC'], ['HD', 'ULL'], ['HD', 'HC', 'ULL']):
            with self.subTest(cells=cells):
                cfg = self._load(cells)
                for scope in ('all', 'device', 'margin', 'special', 'corner_spec', 'corner_spec_full_temp'):
                    jobs = generate_jobs(cfg, scope=scope)
                    self.assertTrue(jobs)
                    self.assertEqual({j.cell for j in jobs}, set(cells))

    def test_ull_retention_voltage_only_when_ull_configured(self):
        with_ull = self._load(['HD', 'HC', 'ULL'])
        ret = [j for j in generate_jobs(with_ull, scope='special') if j.purpose == 'retention_special']
        self.assertEqual({j.vop for j in ret if j.cell == 'ULL'}, {0.50})
        self.assertEqual({j.vop for j in ret if j.cell != 'ULL'}, {0.52})

        no_ull = self._load(['HD', 'HC'])
        ret = [j for j in generate_jobs(no_ull, scope='special') if j.purpose == 'retention_special']
        self.assertEqual({j.cell for j in ret}, {'HD', 'HC'})
        self.assertEqual({j.vop for j in ret}, {0.52})
        self.assertEqual(retention_vop_for_cell(no_ull, 'HD'), 0.52)

    def test_unused_entries_are_warned_not_errors(self):
        cfg = self._load(['HD', 'HC'])
        self.assertEqual(unused_cell_entries(cfg),
                         ['special_kpi.retention.cell_vop.ULL', 'summary_kpi.cv_i.capacitance_ff.ULL'])
        checks = self._precheck(cfg)
        self.assertEqual(checks['Settings for unconfigured cells']['Status'], 'WARN')
        self.assertIn('cell_vop.ULL', checks['Settings for unconfigured cells']['Detail'])
        # capacitance_ff.ULL = REPLACE_FF is ignored, not a leftover REPLACE_ error.
        self.assertEqual(checks['Leftover REPLACE_ values']['Status'], 'PASS')

    def test_all_cells_configured_has_no_unused_warning(self):
        cfg = self._load(['HD', 'HC', 'ULL'])
        self.assertEqual(unused_cell_entries(cfg), [])
        self.assertNotIn('Settings for unconfigured cells', self._precheck(cfg))

    def test_misspelled_cell_name_is_still_visible(self):
        def typo(raw):
            raw['special_kpi']['retention']['cell_vop'] = {'UL': 0.5}
        cfg = self._load(['HD', 'HC', 'ULL'], typo)
        self.assertIn('special_kpi.retention.cell_vop.UL', unused_cell_entries(cfg))
        self.assertEqual(retention_vop_for_cell(cfg, 'ULL'), 0.52)

    def test_model_cell_overrides_for_missing_cell_are_ignored(self):
        def override(raw):
            raw['models']['model_B']['cell_overrides'] = {'ULL': {'PU': {'nfin': 2}}}
        cfg = self._load(['HD'], override)
        self.assertIn('models.model_B.cell_overrides.ULL', unused_cell_entries(cfg))
        self.assertEqual({j.cell for j in generate_jobs(cfg, scope='special')}, {'HD'})

    def test_invalid_voltage_for_configured_cell_still_fails(self):
        def bad(raw):
            raw['special_kpi']['retention']['cell_vop'] = {'HD': -1}
        with self.assertRaises(ValueError):
            self._load(['HD', 'HC'], bad)

    def test_gui_save_accepts_profile_without_ull(self):
        raw = yaml.safe_load(yaml.safe_dump(self.raw))
        del raw['cells']['ULL']
        target = self.dir / 'profiles' / 'hd_hc.yaml'
        save_yaml_profile(str(target), str(self.dir), str(ROOT), yaml.safe_dump(raw))
        self.assertTrue(target.exists())

    def test_reports_for_hd_hc_profile(self):
        cfg = self._load(['HD', 'HC'])
        cfg['cleanup']['enabled'] = False
        for scope in ('special', 'corner_spec'):
            for job in generate_jobs(cfg, scope):
                run_dir = runs_root(cfg) / job.run_id
                if run_dir.exists():
                    continue
                run_dir.mkdir(parents=True)
                names = expected_measures_for_job(job)
                if job.deck == 'snmr_iread' and 'snmr_diagonal' not in names:
                    names.append('snmr_diagonal')
                val = 1e-5 if job.model_key == 'model_A' else 2e-5
                table = 'mc_index ' + ' '.join(names) + ' temper alter#\n'
                table += '1 ' + ' '.join([str(val)] * len(names)) + ' 25 1\n'
                if job.is_mc:
                    table += 'avg ' + ' '.join([str(val)] * len(names)) + ' 25 1\n'
                    table += 'std ' + ' '.join([str(val / 10)] * len(names)) + ' 0 0\n'
                (run_dir / ('out.' + ('mt0' if job.deck == 'bwrm' else 'md0'))).write_text(table)
            with redirect_stdout(StringIO()):
                records = report(cfg, scope=scope)
            self.assertEqual({r.cell for r in records}, {'HD', 'HC'})
            out = results_root(cfg, scope)
            self.assertTrue((out / 'kpi_results.csv').exists())
            self.assertTrue(list((out / 'reports').glob('*.csv')))
        with redirect_stdout(StringIO()):
            retention = [r for r in report(cfg, scope='special') if r.item == 'Retention']
        self.assertEqual({r.cell for r in retention}, {'HD', 'HC'})


if __name__ == '__main__':
    unittest.main()
