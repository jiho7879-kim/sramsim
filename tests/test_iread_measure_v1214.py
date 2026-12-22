"""v1.2.14: every Iread KPI is computed from the `snmr_iread` measure.

The deck also prints snmr_iread1, snmr_iread2 and snmr_iread_mot (min of the
two sides). Those must not feed Iread sigma, median or fixed values.
"""
import tempfile
import unittest
from pathlib import Path

from sram_comparison.calculator import calculate_run_kpis, expected_measures_for_job
from sram_comparison.config import load_config
from sram_comparison.job_generator import JOB_SCOPES, generate_jobs, with_grand_median
from sram_comparison.parser import parse_run

ROOT = Path(__file__).resolve().parents[1]

# Per measure: first sample, avg, med, std. All distinct so a mix-up shows.
VALUES = {
    'snmr_iread1': (-41e-6, -42e-6, -43e-6, 4.1e-6),
    'snmr_iread2': (-51e-6, -52e-6, -53e-6, 5.1e-6),
    'snmr_iread_mot': (-61e-6, -62e-6, -63e-6, 6.1e-6),
    'snmr_iread': (-21e-6, -22e-6, -23e-6, 2.1e-6),
    'snmr_diagonal': (0.13, 0.12, 0.125, 0.01),
}


class IreadMeasureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.cfg = load_config(ROOT / 'config/sram_compare.yaml', workspace_root=self.work, resource_root=ROOT)
        self.cfg['cells'] = {'HD': self.cfg['cells']['HD']}

    def _run_dir(self, mc):
        path = self.work / ('mc' if mc else 'fixed')
        path.mkdir(exist_ok=True)
        lines = ['mc_index ' + ' '.join(VALUES), '1 ' + ' '.join(str(v[0]) for v in VALUES.values())]
        if mc:
            for label, i in (('avg', 1), ('med', 2), ('std', 3)):
                lines.append(f'{label} ' + ' '.join(str(v[i]) for v in VALUES.values()))
        (path / 'out.md0').write_text('\n'.join(lines) + '\n')
        return path

    def test_every_scope_uses_snmr_iread(self):
        fixed, _avg, med, std = (abs(v) for v in VALUES['snmr_iread'])
        seen = set()
        for scope in JOB_SCOPES:
            for grand_median in (False, True):
                cfg = dict(self.cfg, _grand_median=grand_median)
                for job in generate_jobs(cfg, with_grand_median(scope, grand_median)):
                    if job.deck != 'snmr_iread':
                        continue
                    self.assertIn('snmr_iread', expected_measures_for_job(job))
                    for r in calculate_run_kpis(parse_run(job, self._run_dir(job.mc_enabled)), cfg):
                        if not r.item.startswith('Iread'):
                            continue
                        measure, _, suffix = r.source_measure.partition('@')
                        self.assertEqual(measure, 'snmr_iread', (scope, job.run_id))
                        is_sigma = 'sigma' in r.statistic
                        expected = std if is_sigma else med if suffix == 'mc_median' else fixed
                        self.assertAlmostEqual(r.value_si, expected, places=12, msg=job.run_id)
                        seen.add('sigma' if is_sigma else suffix or 'fixed')
        self.assertLessEqual({'sigma', 'mc_first', 'mc_median'}, seen)


if __name__ == '__main__':
    unittest.main()
