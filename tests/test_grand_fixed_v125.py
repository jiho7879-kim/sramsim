"""v1.2.5: fixed dependency from Grand MC first sample, TR special G/L/G,
SFG worst low-V SNMR, BWRM Local, SNMR without Global."""
import tempfile
import unittest
from pathlib import Path

from sram_comparison.calculator import add_derived_special, calculate_run_kpis
from sram_comparison.config import load_config
from sram_comparison.job_generator import generate_jobs
from sram_comparison.kpi_registry import TR_DEVICE_MEASURES, TR_LEAKAGE_MEASURES
from sram_comparison.models import ParsedRun
from sram_comparison.parser import parse_run

ROOT = Path(__file__).resolve().parents[1]


def _find(jobs, **kw):
    return [j for j in jobs if all(getattr(j, k) == v for k, v in kw.items())]


class GrandFixedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.cfg = load_config(ROOT / 'config/sram_compare.yaml', workspace_root=self.work, resource_root=ROOT)
        self.cfg['cells'] = {'HD': self.cfg['cells']['HD']}

    def test_fixed_jobs_replaced_by_grand(self):
        jobs = generate_jobs(self.cfg, 'all')
        self.assertFalse(_find(jobs, deck='tr', purpose='fixed_dependency'))
        self.assertFalse(_find(jobs, deck='snmr_iread', purpose='fixed_dependency'))
        self.assertEqual(len(_find(jobs, deck='isb', purpose='fixed_dependency', model_key='model_A')), 13)
        self.assertEqual(len(_find(jobs, deck='tr', purpose='dependency', variation='grand', model_key='model_A')), 13)

    def test_fixed_jobs_return_without_grand(self):
        self.cfg['simulation']['dependency_variations'] = {
            'tr': ['global', 'local'], 'snmr_iread': ['local'], 'bwrm': ['local', 'grand']}
        jobs = generate_jobs(self.cfg, 'all')
        self.assertEqual(len(_find(jobs, deck='tr', purpose='fixed_dependency', model_key='model_A')), 13)
        self.assertEqual(len(_find(jobs, deck='snmr_iread', purpose='fixed_dependency', model_key='model_A')), 13)
        grand = _find(jobs, deck='tr', purpose='dependency', variation='global', model_key='model_A')[0]
        recs = calculate_run_kpis(ParsedRun(grand, {}, {'vtsat1_pu': {'std': 0.01, 'nominal': 0.3}}, []), self.cfg)
        self.assertFalse([r for r in recs if r.purpose == 'fixed_dependency'])

    def test_parser_keeps_first_mc_sample(self):
        job = _find(generate_jobs(self.cfg, 'device'), purpose='dependency', variation='grand',
                    model_key='model_A', temp=25.0, vop=0.75)[0]
        names = sorted({m for d in (*TR_DEVICE_MEASURES.values(), *TR_LEAKAGE_MEASURES.values()) for m in d.values()})
        run_dir = self.work / 'run'
        run_dir.mkdir()
        lines = ['mc_index ' + ' '.join(names) + ' alter#']
        for idx, base in [(1, 1.0), (2, 2.0), (3, 3.0)]:
            lines.append(f'{idx} ' + ' '.join(f'{base + i * 0.001:g}' for i in range(len(names))) + ' 1')
        lines.append('avg ' + ' '.join('2' for _ in names) + ' 1')
        lines.append('std ' + ' '.join('1' for _ in names) + ' 1')
        (run_dir / 'out.md0').write_text('\n'.join(lines) + '\n')
        parsed = parse_run(job, run_dir)
        self.assertEqual(parsed.statistics[names[0]]['nominal'], 1.0)
        recs = calculate_run_kpis(parsed, self.cfg)
        fixed = [r for r in recs if r.purpose == 'fixed_dependency']
        self.assertEqual(len(fixed), 27)  # 9 items x PU/PG/PD
        self.assertTrue(all(r.category == 'Fixed' and r.statistic == 'fixed' for r in fixed))
        vt = next(r for r in fixed if r.source_measure == 'vtsat1_pu@mc_first')
        self.assertAlmostEqual(vt.value_si, 1.0 + names.index('vtsat1_pu') * 0.001)
        sig = [r for r in recs if r.purpose == 'dependency' and r.category == 'Grand' and r.item == 'Vtsat']
        self.assertTrue(sig and all(r.value_si == 1 for r in sig))

    def test_snmr_iread_grand_fixed_and_no_global_snmr(self):
        jobs = generate_jobs(self.cfg, 'margin')
        stats = {'snmr_iread_mot': {'std': 1e-6, 'avg': -2e-5, 'nominal': -2.5e-5},
                 'snmr_diagonal': {'avg': 0.12, 'std': 0.01, 'nominal': 0.13}}
        by_var = {}
        for var in ('global', 'local', 'grand'):
            j = _find(jobs, deck='snmr_iread', purpose='dependency', variation=var, model_key='model_A')[0]
            by_var[var] = calculate_run_kpis(ParsedRun(j, {}, stats, []), self.cfg)
        self.assertEqual({r.item for r in by_var['global']}, {'Iread'})
        self.assertIn(('SNMR', 'Local', 'sigma'), {(r.item, r.category, r.statistic) for r in by_var['local']})
        grand = {(r.item, r.category, r.statistic, r.purpose): r for r in by_var['grand']}
        self.assertAlmostEqual(grand[('Iread', 'Fixed', 'fixed', 'fixed_dependency')].value_si, 2.5e-5)
        self.assertAlmostEqual(grand[('SNMR', 'Grand', 'mean', 'dependency')].value_si, 0.12)

    def test_special_tr_has_global_local_grand(self):
        tr = _find(generate_jobs(self.cfg, 'special'), deck='tr', model_key='model_A')
        self.assertEqual({(j.variation, j.corner, j.temp, j.vop) for j in tr},
                         {(v, 'TT', 25.0, 0.75) for v in ('global', 'local', 'grand')})
        self.cfg['simulation']['dependency_corners'] = ['SS']
        tr = _find(generate_jobs(self.cfg, 'special'), deck='tr', model_key='model_A', temp=25.0, vop=0.75)
        self.assertEqual({j.variation for j in tr}, {'global', 'local', 'grand'})

    def test_worst_margin_temp_low_v(self):
        for scope in ('all', 'margin', 'special'):
            w = _find(generate_jobs(self.cfg, scope), purpose='worst_margin_temp_low_v', model_key='model_A')
            temps = (-40.0, 25.0, 125.0, 150.0)
            self.assertEqual({(j.deck, j.corner, j.variation, j.temp) for j in w},
                             {('snmr_iread', c, 'grand', t) for c in ('SSG', 'SFG', 'FSG') for t in temps}
                             | {('snmr_iread', 'FSG', 'local', t) for t in temps}
                             | {('bwrm', 'SFG', v, t) for v in ('local', 'grand') for t in temps})
            self.assertTrue(all(abs(j.vop - 0.675) < 1e-12 for j in w))
        for scope in ('device', 'corner_spec'):
            self.assertFalse(_find(generate_jobs(self.cfg, scope), purpose='worst_margin_temp_low_v'))
        stats = {'snmr_diagonal': {'avg': 0.1}, 'snmr_iread_mot': {'std': 1e-6}}
        for corner, expected in (('FSG', {('SNMR', 'Grand', 'mean')}),
                                 ('SSG', {('Iread', 'Grand', 'sigma')}),
                                 ('SFG', {('Iread', 'Grand', 'sigma')})):
            j = _find(generate_jobs(self.cfg, 'margin'), purpose='worst_margin_temp_low_v', model_key='model_A', corner=corner, deck='snmr_iread', variation='grand')[0]
            recs = calculate_run_kpis(ParsedRun(j, {}, stats, []), self.cfg)
            self.assertEqual({(r.item, r.category, r.statistic) for r in recs}, expected)
        j = _find(generate_jobs(self.cfg, 'margin'), purpose='worst_margin_temp_low_v', model_key='model_A',
                  corner='FSG', deck='snmr_iread', variation='local')[0]
        recs = calculate_run_kpis(ParsedRun(j, {}, {'snmr_diagonal': {'avg': 0.1, 'std': 0.01}, 'snmr_iread_mot': {'std': 1e-6}}, []), self.cfg)
        self.assertEqual({(r.item, r.category, r.statistic) for r in recs}, {('SNMR', 'Local', 'sigma')})
        low = _find(generate_jobs(self.cfg, 'margin'), purpose='margin_temp_low_v', model_key='model_A', deck='snmr_iread', temp=-40.0)
        self.assertEqual({j.variation for j in low}, {'local', 'grand'})
        got = set()
        for j in _find(generate_jobs(self.cfg, 'margin'), purpose='worst_margin_temp_low_v', model_key='model_A', deck='bwrm', temp=-40.0):
            got |= {(r.item, r.category, r.statistic) for r in calculate_run_kpis(ParsedRun(j, {}, {'bwrm_min': {'avg': 0.2, 'std': 0.02}}, []), self.cfg)}
        self.assertEqual(got, {('BWRM', 'Grand', 'mean'), ('BWRM', 'Local', 'sigma')})

    def test_bwrm_local_and_grand(self):
        jobs = generate_jobs(self.cfg, 'margin')
        for purpose, count in (('dependency', 13), ('margin_temp_low_v', 4)):
            for var in ('local', 'grand'):
                self.assertEqual(len(_find(jobs, deck='bwrm', purpose=purpose, variation=var, model_key='model_A')), count)
            self.assertFalse(_find(jobs, deck='bwrm', purpose=purpose, variation='global'))
        recs = []
        for j in _find(jobs, deck='bwrm', purpose='margin_temp_low_v', model_key='model_A', temp=-40.0):
            recs.extend(calculate_run_kpis(ParsedRun(j, {}, {'bwrm_min': {'avg': 0.2, 'std': 0.02}}, []), self.cfg))
        self.assertEqual({(r.item, r.category, r.statistic) for r in recs},
                         {('BWRM', 'Local', 'sigma'), ('BWRM', 'Grand', 'mean')})
        special = [r for r in add_derived_special(recs, self.cfg) if r.category == 'Special']
        self.assertEqual([(r.item, r.purpose) for r in special], [('BWRM', 'bwrm_low_v')])


if __name__ == '__main__':
    unittest.main()
