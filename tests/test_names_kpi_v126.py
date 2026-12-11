"""v1.2.6: readable shared deck/include names, clean VOP numbers,
Iread G/L/G sigma, SNMR/BWRM = Grand mean + Local sigma."""
import tempfile
import unittest
from pathlib import Path

from sram_comparison.calculator import calculate_run_kpis
from sram_comparison.config import load_config
from sram_comparison.deck_builder import build_job
from sram_comparison.job_generator import generate_jobs
from sram_comparison.models import ParsedRun
from sram_comparison.utils import read_json

ROOT = Path(__file__).resolve().parents[1]


def _find(jobs, **kw):
    return [j for j in jobs if all(getattr(j, k) == v for k, v in kw.items())]


class NamesAndKpiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.cfg = load_config(ROOT / 'config/sram_compare.yaml', workspace_root=self.work, resource_root=ROOT)
        self.cfg['cells'] = {'HD': self.cfg['cells']['HD']}
        self.runs = self.work / 'runs'

    def _build(self, job):
        run_dir = build_job(self.cfg, job, self.runs, ROOT / 'templates')
        return read_json(run_dir / 'run_metadata.json')

    def test_vop_has_no_float_noise(self):
        jobs = generate_jobs(self.cfg, 'special')
        vops = {repr(j.vop) for j in jobs}
        self.assertIn('0.825', vops)
        self.assertNotIn('0.8250000000000001', vops)
        job = next(j for j in jobs if abs(j.vop - 0.825) < 1e-9)
        meta = self._build(job)
        text = (self.runs / job.run_id / meta['shared_include']).read_text()
        self.assertIn("VOP='(0.825)", text)

    def test_readable_names(self):
        jobs = generate_jobs(self.cfg, 'all')
        mc = _find(jobs, deck='tr', purpose='dependency', variation='grand', model_key='model_A', temp=25.0, vop=0.75)[0]
        fixed = _find(jobs, deck='isb', purpose='fixed_dependency', model_key='model_A', temp=125.0, vop=0.75)[0]
        m1, m2 = self._build(mc), self._build(fixed)
        self.assertEqual(Path(m1['shared_deck']).name, 'tr__model_A__HD__TT__grand__mc10000.in')
        self.assertEqual(Path(m1['shared_include']).name, 'inc__model_A__HD__T25C__V0p75__seed12345.param')
        self.assertEqual(Path(m2['shared_deck']).name, 'isb__model_A__HD__TT__fixed.in')
        self.assertEqual(Path(m2['shared_include']).name, 'inc__model_A__HD__T125C__V0p75__seed12345.param')
        names = {p.name for p in (self.runs / '_shared' / 'decks').iterdir()}
        self.assertFalse(any(len(part) == 12 and all(c in '0123456789abcdef' for c in part)
                             for n in names for part in n[:-3].split('__')))

    def test_same_include_for_all_variations(self):
        jobs = _find(generate_jobs(self.cfg, 'device'), model_key='model_A', temp=25.0, vop=0.75)
        includes = {self._build(j)['shared_include'] for j in jobs}
        self.assertEqual(len(includes), 1)

    def test_changed_content_gets_revision_suffix(self):
        job = _find(generate_jobs(self.cfg, 'device'), variation='global', model_key='model_A', temp=25.0, vop=0.75)[0]
        first = self._build(job)
        self.cfg['tr']['deltal_nm']['PU'] = 3.0
        second = self._build(job)
        self.assertEqual(Path(first['shared_deck']).name, 'tr__model_A__HD__TT__global__mc10000.in')
        self.assertEqual(Path(second['shared_deck']).name, 'tr__model_A__HD__TT__global__mc10000__r2.in')
        self.assertNotEqual(first['simulation_fingerprint']['fingerprint'], second['simulation_fingerprint']['fingerprint'])
        self.cfg['tr']['deltal_nm']['PU'] = 2.0
        self.assertEqual(self._build(job)['shared_deck'], first['shared_deck'])

    def test_kpi_rules(self):
        jobs = generate_jobs(self.cfg, 'margin')
        stats = {'snmr_iread_mot': {'std': 1e-6, 'avg': -2e-5, 'nominal': -2.5e-5},
                 'snmr_diagonal': {'avg': 0.12, 'std': 0.01},
                 'bwrm_min': {'avg': 0.2, 'std': 0.02}}
        got = set()
        for j in _find(jobs, purpose='dependency', model_key='model_A', temp=25.0, vop=0.75):
            got |= {(r.item, r.category, r.statistic) for r in calculate_run_kpis(ParsedRun(j, {}, stats, []), self.cfg)
                    if r.purpose == 'dependency'}
        self.assertEqual(got, {
            ('Iread', 'Global', 'sigma'), ('Iread', 'Local', 'sigma'), ('Iread', 'Grand', 'sigma'),
            ('SNMR', 'Grand', 'mean'), ('SNMR', 'Local', 'sigma'),
            ('BWRM', 'Grand', 'mean'), ('BWRM', 'Local', 'sigma'),
        })


if __name__ == '__main__':
    unittest.main()
