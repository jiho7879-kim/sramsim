"""v1.2.12/v1.2.13: grand median option for every scope.

TT stays fixed (fixed jobs, Grand first sample). Every other corner runs its
fixed (MC=1) jobs as Grand MC and takes Fixed values from the Grand MC median;
reports/grand_median_skew.csv compares them with the first (no-variation)
sample. Global/Local sigma jobs are unchanged. Without a PrimeSim median row
the median comes from all samples.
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

    def test_only_tt_keeps_fixed_jobs(self):
        for scope in JOB_SCOPES:
            base = generate_jobs(self.cfg, scope)
            median = generate_jobs(self.cfg, with_grand_median(scope))
            fixed = [j for j in median if not j.mc_enabled]
            self.assertTrue(all(j.corner == 'TT' for j in fixed), scope)
            self.assertEqual({j.run_id for j in fixed},
                             {j.run_id for j in base if not j.mc_enabled and j.corner == 'TT'}, scope)
            # Same conditions and purposes; fixed jobs only change variation.
            key = lambda j: (j.model_key, j.cell, j.deck, j.purpose, j.corner, j.temp, j.vop)
            self.assertEqual({key(j) for j in base}, {key(j) for j in median}, scope)
            # Grand MC jobs that already exist keep their run IDs (reuse with normal modes).
            base_mc = {j.run_id for j in base if j.mc_enabled}
            self.assertTrue(base_mc <= {j.run_id for j in median}, scope)
            for job in median:
                if job.mc_enabled and job.run_id not in base_mc:
                    self.assertEqual(job.variation, 'grand')
                    self.assertNotEqual(job.corner, 'TT')
                    self.assertEqual(job.mc_events, int(self.cfg['simulator']['mc_events']))

    def test_calculator_uses_median_and_keeps_first_sample(self):
        jobs = generate_jobs(self.cfg, 'corner_spec_grand_median')
        self.assertFalse(_find(jobs, deck='iwrite', corner='TT')[0].mc_enabled)
        iwrite = _find(jobs, deck='iwrite', model_key='model_A', corner='SSG')[0]
        self.assertTrue(iwrite.mc_enabled)
        stats = {'iwrite_min': {'avg': -3e-5, 'med': -2.9e-5, 'std': 1e-6, 'nominal': -3.1e-5}}
        normal = calculate_run_kpis(ParsedRun(iwrite, {}, stats, []), self.cfg)
        self.assertEqual([(r.value_si, r.source_measure) for r in normal], [(3.1e-5, 'iwrite_min@mc_first')])
        median_cfg = dict(self.cfg, _grand_median=True)
        recs = calculate_run_kpis(ParsedRun(iwrite, {}, stats, []), median_cfg)
        by_src = {r.source_measure: r for r in recs}
        self.assertAlmostEqual(by_src['iwrite_min@mc_median'].value_si, 2.9e-5)
        self.assertAlmostEqual(by_src['iwrite_min@mc_first_ref'].value_si, 3.1e-5)
        self.assertEqual(by_src['iwrite_min@mc_median'].statistic, 'Fixed')

        # Full-sample fallback (no PrimeSim med row): median of the samples.
        tr = _find(jobs, deck='tr', variation='grand', model_key='model_A', corner='FF')[0]
        parsed = ParsedRun(tr, {'vtsat1_pu': [0.30, 0.10, 0.20, 0.50]}, {}, [])
        vt = next(r for r in calculate_run_kpis(parsed, median_cfg)
                  if r.source_measure == 'vtsat1_pu@mc_median')
        self.assertAlmostEqual(vt.value_si, 0.25)
        # TT Grand keeps the first sample (= fixed) even in grand median mode.
        tt = _find(jobs, deck='tr', variation='grand', model_key='model_A', corner='TT')[0]
        recs = calculate_run_kpis(ParsedRun(tt, {}, {'vtsat1_pu': {'med': 0.4, 'nominal': 0.3, 'std': 0.01}}, []),
                                  median_cfg)
        vt = [r for r in recs if r.item == 'Vtsat' and r.device == 'PU' and r.statistic == 'Fixed']
        self.assertEqual([(r.value_si, r.source_measure) for r in vt], [(0.3, 'vtsat1_pu@mc_first')])

    def test_converted_fixed_dependency_and_summary(self):
        # Dependency corners: TT plus SS, so both kinds are planned.
        self.cfg['simulation']['dependency_corners'] = ['TT', 'SS']
        jobs = generate_jobs(self.cfg, 'all_grand_median')
        self.assertFalse(_find(jobs, deck='isb', purpose='fixed_dependency', corner='TT')[0].mc_enabled)
        isb = _find(jobs, deck='isb', purpose='fixed_dependency', model_key='model_A', corner='SS')[0]
        self.assertTrue(isb.mc_enabled)
        cfg = dict(self.cfg, _grand_median=True)
        recs = calculate_run_kpis(ParsedRun(isb, {}, {'isb': {'med': 2e-9, 'nominal': 1e-9}}, []), cfg)
        self.assertEqual({(r.item, r.category, r.source_measure) for r in recs},
                         {('Istby', 'Fixed', 'isb@mc_median'), ('Istby', 'Fixed', 'isb@mc_first_ref')})
        ret = _find(jobs, deck='retention', purpose='retention_special', model_key='model_A', corner='FFPG')[0]
        recs = calculate_run_kpis(ParsedRun(ret, {}, {'retention': {'med': 5e-9, 'nominal': 4e-9}}, []), cfg)
        self.assertIn(('Retention', 5e-9), {(r.item, r.value_si) for r in recs})
        # Without Grand dependency the snmr_iread fixed dependency becomes its own Grand job.
        self.cfg['simulation']['dependency_variations'] = {
            'tr': ['global', 'local'], 'snmr_iread': ['local'], 'bwrm': ['local', 'grand']}
        jobs = generate_jobs(self.cfg, 'margin_grand_median')
        fixed = _find(jobs, deck='snmr_iread', purpose='fixed_dependency', model_key='model_A', corner='SS')[0]
        self.assertEqual(fixed.variation, 'grand')
        recs = calculate_run_kpis(ParsedRun(fixed, {}, {'snmr_iread_mot': {'med': -2e-5, 'nominal': -2.2e-5}}, []), cfg)
        self.assertEqual({(r.item, r.category, r.value_si) for r in recs},
                         {('Iread', 'Fixed', 2e-5), ('Iread', 'Fixed', 2.2e-5)})
        tr_fixed = _find(generate_jobs(self.cfg, 'device_grand_median'), deck='tr', purpose='fixed_dependency',
                         corner='SS')[0]
        self.assertTrue(tr_fixed.mc_enabled)
        self.assertIn('igoff_pu', expected_measures_for_job(tr_fixed))

    def _fake_runs(self, scope, with_median_row):
        for job in generate_jobs(self.cfg, scope):
            rd = runs_root(self.cfg) / job.run_id
            if rd.exists():
                continue
            rd.mkdir(parents=True)
            names = expected_measures_for_job(job)
            if job.deck == 'snmr_iread' and 'snmr_diagonal' not in names:
                names.append('snmr_diagonal')
            val = 1e-5 if job.model_key == 'model_A' else 2e-5
            ext = 'mt0' if job.deck == 'bwrm' else 'md0'
            row = lambda label, x: f'{label} ' + ' '.join([str(x)] * len(names)) + ' 25 1\n'
            table = 'mc_index ' + ' '.join(names) + ' temper alter#\n' + row(1, val)
            if job.is_mc:
                # Samples 1.0, 1.1, 1.3 x val: median 1.1, mean 1.2.
                table += row(2, val * 1.1) + row(3, val * 1.3) + row('avg', val * 1.2)
                if with_median_row:
                    table += row('med', val * 1.1)
                table += row('std', val / 10)
            (rd / ('out.' + ext)).write_text(table)

    def _rows(self, path):
        with path.open(encoding='utf-8-sig', newline='') as f:
            return list(csv.DictReader(f))

    def test_collect_writes_median_kpis_and_skew_report(self):
        for with_median_row in (True, False):
            with self.subTest(with_median_row=with_median_row):
                self.cfg = load_config(ROOT / 'config/sram_compare.yaml',
                                       workspace_root=self.work / f'ws{int(with_median_row)}', resource_root=ROOT)
                self.cfg['cells'] = {'HD': self.cfg['cells']['HD']}
                self.cfg['cleanup']['enabled'] = False
                self._check_corner_spec(with_median_row)

    def _check_corner_spec(self, with_median_row):
        normal, scope = 'corner_spec', 'corner_spec_grand_median'
        self._fake_runs(normal, with_median_row)
        self._fake_runs(scope, with_median_row)
        with redirect_stdout(StringIO()):
            report(self.cfg, scope=normal)
            report(self.cfg, scope=scope)
        out = results_root(self.cfg, scope)
        kpis = self._rows(out / 'kpi_results.csv')
        self.assertFalse([r for r in kpis if r['source_measure'].endswith('@mc_first_ref')])
        iwrite = {r['corner']: float(r['value_si']) for r in kpis
                  if r['item'] == 'Iwrite' and r['model_key'] == 'model_A'}
        self.assertAlmostEqual(iwrite['TT'], 1e-5)          # TT stays fixed
        self.assertAlmostEqual(iwrite['SSG'], 1.1e-5)       # other corners: Grand median
        vt = {r['corner']: r for r in kpis if r['item'] == 'Vtsat' and r['device'] == 'PU'
              and r['statistic'] == 'Fixed' and r['model_key'] == 'model_A'}
        self.assertTrue(vt['TT']['source_measure'].endswith('@mc_first'))
        self.assertAlmostEqual(float(vt['FF']['value_si']), 1.1e-5)
        # Same KPI rows as the normal mode, every one finite.
        base = self._rows(results_root(self.cfg, normal) / 'kpi_results.csv')
        key = lambda r: (r['model_key'], r['item'], r['device'], r['category'], r['statistic'],
                         r['corner'], r['temp'], r['vop'], r['purpose'])
        self.assertEqual(sorted(map(key, base)), sorted(map(key, kpis)))
        self.assertTrue(all(math.isfinite(float(r['value_si'])) for r in kpis))
        wide = lambda s: [{k: v for k, v in r.items() if 'PDK' not in k}
                          for r in self._rows(results_root(self.cfg, s) / 'reports/corner_spec_wide.csv')]
        blanks = lambda rows: sum(v == '' for r in rows for v in r.values())
        self.assertEqual(blanks(wide(normal)), blanks(wide(scope)))
        skew = self._rows(output_path(out, 'grand_median_skew'))
        self.assertTrue({'Iwrite', 'Iread', 'Iret', 'Istby', 'Vtsat'} <= {r['item'] for r in skew})
        self.assertFalse([r for r in skew if r['corner'] == 'TT'])
        row = next(r for r in skew if r['item'] == 'Iwrite' and r['model_key'] == 'model_A')
        self.assertAlmostEqual(float(row['fixed_first_sample']), 1e-5)
        self.assertAlmostEqual(float(row['grand_median']), 1.1e-5)
        self.assertAlmostEqual(float(row['skew_median_minus_fixed']), 1e-6)
        self.assertAlmostEqual(float(row['skew_pct']), 10.0)

    def test_kpi_summary_without_median_row(self):
        self.cfg['summary_kpi']['cv_i']['capacitance_ff'] = {'HD': 0.2}
        for scope in ('special', 'special_grand_median'):
            self._fake_runs(scope, with_median_row=False)
            with redirect_stdout(StringIO()):
                report(self.cfg, scope=scope)
        rows = {s: [{k: v for k, v in r.items() if 'PDK' not in k}
                    for r in self._rows(results_root(self.cfg, s) / 'reports/kpi_summary.csv')]
                for s in ('special', 'special_grand_median')}
        self.assertEqual(len(rows['special']), len(rows['special_grand_median']))
        self.assertFalse([r for r in rows['special_grand_median'] if '' in r.values()])
        isb = {r['Condition']: r['Model A'] for r in rows['special_grand_median'] if r['KPI'] == 'Isb'}
        self.assertEqual(float(isb['TT/25C/Vop']), 1e7)        # pA, TT fixed
        self.assertEqual(float(isb['FFPG/25C/Vop']), 1.1e7)    # pA, Grand median of samples


if __name__ == '__main__':
    unittest.main()
