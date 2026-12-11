"""Regression: ALL flow must not replace valid reports on total collection failure."""
import csv
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO

from sram_comparison.calculator import expected_measures_for_job
from sram_comparison.config import load_config
from sram_comparison.job_generator import generate_jobs
from sram_comparison.pipeline import collect, report, results_root, runs_root
from sram_comparison.utils import write_json

ROOT = Path(__file__).resolve().parents[1]

class AllCollectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = load_config(ROOT/'config/sram_compare.yaml', workspace_root=Path(tmp.name), resource_root=ROOT)
        self.cfg['cells'] = {'HD': self.cfg['cells']['HD']}
        self.cfg['simulation']['temperature'] = {'reference':25,'points':[-40,25,125,150]}
        self.cfg['simulation']['vop'] = {'reference':.75,'points':[.6,.75,.9]}
        self.cfg['summary_kpi']['cv_i']['capacitance_ff'] = {'HD': 0.2}
        self.cfg['cleanup']['enabled'] = False
        self.out = results_root(self.cfg,'all')

    def rows(self, name):
        with (self.out/name).open(encoding='utf-8-sig',newline='') as f:
            return list(csv.DictReader(f))

    def test_all_reports_with_valid_measurements(self):
        # Use realistic header/summary layout, not preconstructed KPI objects.
        # Every ALL deck has a finite expected measure. Use two models and one
        # fingerprint reuse pointer with no local output to exercise collection.
        fixed_source = None
        for job in generate_jobs(self.cfg,'all'):
            rd = runs_root(self.cfg)/job.run_id
            rd.mkdir(parents=True)
            names = expected_measures_for_job(job)
            if job.deck=='snmr_iread' and 'snmr_diagonal' not in names:
                names.append('snmr_diagonal')
            val = 1e-5 if job.model_key=='model_A' else 2e-5
            ext = 'mt0' if job.deck=='bwrm' else 'md0'
            table = 'mc_index '+' '.join(names)+' temper alter#\n'
            table += '1 '+' '.join([str(val)]*len(names))+' 25 1\n'
            if job.is_mc:
                table += 'avg '+' '.join([str(val)]*len(names))+' 25 1\n'
                table += 'std '+' '.join([str(val/10)]*len(names))+' 0 0\n'
            if job.deck=='snmr_iread' and not job.is_mc and job.model_key=='model_A' and job.corner=='TT' and job.temp==25 and job.vop==.75:
                if fixed_source is not None:
                    write_json(rd/'run_metadata.json', {'reuse':{'reused':True,'source_dir':fixed_source.name,'source_run_id':fixed_source.name}})
                    continue
                fixed_source = rd
            (rd/('out.'+ext)).write_text(table)
        records = report(self.cfg,scope='all')
        self.assertTrue(records)
        for name in ('kpi_results.csv','reports/dependency_temperature.csv','reports/dependency_vdd.csv','reports/special_points.csv','reports/kpi_summary.csv','review/model_gap_ranking.csv','diagnostics/parse_index.csv'):
            self.assertTrue(self.rows(name),name)
            self.assertNotIn(b'\r\n',(self.out/name).read_bytes(),name)
        self.assertTrue(any(r['Item']=='Iread' and r['Category']=='Fixed' and r['25C'] for r in self.rows('reports/dependency_temperature.csv')))
        self.assertTrue(any(r['Item']=='Istby' and r['Category']=='Fixed' and r['0.75V'] for r in self.rows('reports/dependency_vdd.csv')))

    def test_no_measurements_preserves_prior_reports(self):
        self.out.mkdir(parents=True)
        originals = {'kpi_results.csv':b'item,value_si\nIread,1e-5\n', 'reports/dependency_temperature.csv':b'Item,25C\nIread,10\n','reports/kpi_summary.csv':b'KPI,Value\nIread,10\n'}
        for name,content in originals.items():
            (self.out/name).parent.mkdir(parents=True, exist_ok=True); (self.out/name).write_bytes(content)
        with self.assertRaisesRegex(RuntimeError,'No finite KPI'):
            report(self.cfg,scope='all')
        for name,content in originals.items():
            self.assertEqual((self.out/name).read_bytes(),content)
        rows=self.rows('diagnostics/parse_index.csv')
        self.assertTrue(rows)
        self.assertTrue(all(r['status']=='PARSE_ERROR' and r['run_dir_exists']=='False' and r['finite_kpi_count']=='0' for r in rows))

    def test_parse_pass_without_expected_kpi_is_detected(self):
        self.cfg['simulation']['dependency_variations']={'tr':['global','local'],'snmr_iread':['global','local','grand'],'bwrm':['local','grand']}
        job=next(j for j in generate_jobs(self.cfg,'all') if j.deck=='tr' and not j.is_mc)
        rd=runs_root(self.cfg)/job.run_id
        rd.mkdir(parents=True)
        (rd/'out.md0').write_text('unknown_measure temper alter#\n1 25 1\n')
        with self.assertRaisesRegex(RuntimeError,'No finite KPI'):
            collect(self.cfg,scope='all')
        row=next(r for r in self.rows('diagnostics/parse_index.csv') if r['run_id']==job.run_id)
        self.assertEqual(row['status'],'PASS')
        self.assertEqual(row['kpi_status'],'NO_FINITE_KPI')
        self.assertIn('unknown_measure',row['parsed_measures'])
        self.assertTrue(row['missing_expected'])

if __name__=='__main__':
    unittest.main()
