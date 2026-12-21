"""v1.2.12: grand median option for every scope.

Every fixed (MC=1) job runs as Grand MC; Fixed values are the Grand MC median
and reports/grand_median_skew.csv compares them with the first (no-variation)
sample.
"""
import csv
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from sram_comparison.calculator import calculate_run_kpis, expected_measures_for_job
from sram_comparison.config import load_config
from sram_comparison.job_generator import (JOB_SCOPES, generate_jobs, normalize_job_scope,
                                           split_job_scope, with_grand_median)
from sram_comparison.models import ParsedRun
from sram_comparison.output_layout import output_path
from sram_comparison.pipeline import report, results_root, runs_root
from sram_comparison.result_sources import scope_from_csv

ROOT = Path(__file__).resolve().parents[1]


def _find(jobs, **kw):
    return [j for j in jobs if all(getattr(j, k) == v for k, v in kw.items())]


class GrandMedianScopeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.cfg = load_config(ROOT / 'config/sram_compare.yaml', workspace_root=self.work, resource_root=ROOT)
        self.cfg['cells'] = {'HD': self.cfg['cells']['HD']}
        self.cfg['cleanup']['enabled'] = False

    def test_scope_names(self):
        self.assertEqual(normalize_job_scope('corner_spec_grand_median'), 'corner_spec_grand_median')
        self.assertEqual(normalize_job_scope('spec_median'), 'corner_spec_grand_median')
        self.assertEqual(normalize_job_scope('grand_median'), 'all_grand_median')
        self.assertEqual(split_job_scope('corner_spec_full_temp_grand_median'), ('corner_spec_full_temp', True))
        self.assertEqual(split_job_scope('margin'), ('margin', False))
        self.assertEqual(with_grand_median('device_grand_median', False), 'device')
        with self.assertRaises(ValueError):
            normalize_job_scope('nope_grand_median')
        self.assertEqual(results_root(self.cfg, 'corner_spec_grand_median').name, 'corner_spec_grand_median')
        csv_path = self.work / 'results/p/special_grand_median/kpi_results.csv'
        self.assertEqual(scope_from_csv(csv_path), 'special_grand_median')

    def test_every_scope_has_no_fixed_jobs(self):
        for scope in JOB_SCOPES:
            base = generate_jobs(self.cfg, scope)
            median = generate_jobs(self.cfg, with_grand_median(scope))
            self.assertFalse([j for j in median if not j.mc_enabled], scope)
            # Same conditions and purposes; fixed jobs only change variation.
            key = lambda j: (j.model_key, j.cell, j.deck, j.purpose, j.corner, j.temp, j.vop)
            self.assertEqual({key(j) for j in base}, {key(j) for j in median}, scope)
            # Grand MC jobs that already exist keep their run IDs (reuse with normal modes).
            base_mc = {j.run_id for j in base if j.mc_enabled}
            self.assertTrue(base_mc <= {j.run_id for j in median}, scope)
            for job in median:
                if job.run_id not in base_mc:
                    self.assertEqual(job.variation, 'grand')
                    self.assertEqual(job.mc_events, int(self.cfg['simulator']['mc_events']))

    def test_calculator_uses_median_and_keeps_first_sample(self):
        jobs = generate_jobs(self.cfg, 'corner_spec_grand_median')
        iwrite = _find(jobs, deck='iwrite', model_key='model_A', corner='TT')[0]
        self.assertTrue(iwrite.mc_enabled)
        stats = {'iwrite_min': {'avg': -3e-5, 'med': -2.9e-5, 'std': 1e-6, 'nominal': -3.1e-5}}
        normal = calculate_run_kpis(ParsedRun(iwrite, {}, stats, []), self.cfg)
        self.assertEqual([(r.value_si, r.source_measure) for r in normal], [(3.1e-5, 'iwrite_min@mc_first')])
        median_cfg = dict(self.cfg, _grand_median=True)
        recs = calculate_run_kpis(ParsedRun(iwrite, {}, stats, []), median_cfg)
        by_src = {r.source_measure: r for r in recs}
        self.assertAlmostEqual(by_src['iwrite_min@mc_median'].value_si, 2.9e-5)
        self.assertAlmostEqual(by_src['iwrite_min@mc_first'].value_si, 3.1e-5)
        self.assertEqual(by_src['iwrite_min@mc_median'].statistic, 'Fixed')

        # Full-sample fallback (no PrimeSim med row): median of the samples.
        tr = _find(jobs, deck='tr', variation='grand', model_key='model_A', corner='TT')[0]
        parsed = ParsedRun(tr, {'vtsat1_pu': [0.30, 0.10, 0.20, 0.50]}, {}, [])
        vt = next(r for r in calculate_run_kpis(parsed, median_cfg)
                  if r.source_measure == 'vtsat1_pu@mc_median')
        self.assertAlmostEqual(vt.value_si, 0.25)

    def test_converted_fixed_dependency_and_summary(self):
        jobs = generate_jobs(self.cfg, 'all_grand_median')
        isb = _find(jobs, deck='isb', purpose='fixed_dependency', model_key='model_A')[0]
        self.assertTrue(isb.mc_enabled)
        cfg = dict(self.cfg, _grand_median=True)
        recs = calculate_run_kpis(ParsedRun(isb, {}, {'isb': {'med': 2e-9, 'nominal': 1e-9}}, []), cfg)
        self.assertEqual({(r.item, r.category, r.source_measure) for r in recs},
                         {('Istby', 'Fixed', 'isb@mc_median'), ('Istby', 'Fixed', 'isb@mc_first')})
        ret = _find(jobs, deck='retention', purpose='retention_special', model_key='model_A')[0]
        recs = calculate_run_kpis(ParsedRun(ret, {}, {'retention': {'med': 5e-9, 'nominal': 4e-9}}, []), cfg)
        self.assertIn(('Retention', 5e-9), {(r.item, r.value_si) for r in recs})
        # Without Grand dependency the snmr_iread fixed dependency becomes its own Grand job.
        self.cfg['simulation']['dependency_variations'] = {
            'tr': ['global', 'local'], 'snmr_iread': ['local'], 'bwrm': ['local', 'grand']}
        jobs = generate_jobs(self.cfg, 'margin_grand_median')
        fixed = _find(jobs, deck='snmr_iread', purpose='fixed_dependency', model_key='model_A')[0]
        self.assertEqual(fixed.variation, 'grand')
        recs = calculate_run_kpis(ParsedRun(fixed, {}, {'snmr_iread_mot': {'med': -2e-5, 'nominal': -2.2e-5}}, []), cfg)
        self.assertEqual({(r.item, r.category, r.value_si) for r in recs},
                         {('Iread', 'Fixed', 2e-5), ('Iread', 'Fixed', 2.2e-5)})
        tr_fixed = _find(generate_jobs(self.cfg, 'device_grand_median'), deck='tr', purpose='fixed_dependency')[0]
        self.assertTrue(tr_fixed.mc_enabled)
        self.assertIn('igoff_pu', expected_measures_for_job(tr_fixed))

    def test_collect_writes_median_kpis_and_skew_report(self):
        scope = 'corner_spec_grand_median'
        for job in generate_jobs(self.cfg, scope):
            rd = runs_root(self.cfg) / job.run_id
            rd.mkdir(parents=True)
            names = expected_measures_for_job(job)
            val = 1e-5 if job.model_key == 'model_A' else 2e-5
            ext = 'mt0' if job.deck == 'bwrm' else 'md0'
            table = 'mc_index ' + ' '.join(names) + ' temper alter#\n'
            table += '1 ' + ' '.join([str(val)] * len(names)) + ' 25 1\n'
            table += 'avg ' + ' '.join([str(val * 1.2)] * len(names)) + ' 25 1\n'
            table += 'med ' + ' '.join([str(val * 1.1)] * len(names)) + ' 25 1\n'
            table += 'std ' + ' '.join([str(val / 10)] * len(names)) + ' 0 0\n'
            (rd / ('out.' + ext)).write_text(table)
        with redirect_stdout(StringIO()):
            report(self.cfg, scope=scope)
        out = results_root(self.cfg, scope)
        with (out / 'kpi_results.csv').open(encoding='utf-8-sig', newline='') as f:
            kpis = list(csv.DictReader(f))
        self.assertFalse([r for r in kpis if r['source_measure'].endswith('@mc_first')])
        iwrite = [r for r in kpis if r['item'] == 'Iwrite' and r['model_key'] == 'model_A']
        self.assertTrue(iwrite)
        self.assertTrue(all(math.isclose(float(r['value_si']), 1.1e-5) for r in iwrite))
        with output_path(out, 'grand_median_skew').open(encoding='utf-8-sig', newline='') as f:
            skew = list(csv.DictReader(f))
        items = {r['item'] for r in skew}
        self.assertTrue({'Iwrite', 'Iread', 'Iret', 'Istby', 'Vtsat'} <= items, items)
        row = next(r for r in skew if r['item'] == 'Iwrite' and r['model_key'] == 'model_A')
        self.assertAlmostEqual(float(row['fixed_first_sample']), 1e-5)
        self.assertAlmostEqual(float(row['grand_median']), 1.1e-5)
        self.assertAlmostEqual(float(row['skew_median_minus_fixed']), 1e-6)
        self.assertAlmostEqual(float(row['skew_pct']), 10.0)
        self.assertTrue((out / 'reports/corner_spec_wide.csv').is_file())


if __name__ == '__main__':
    unittest.main()
