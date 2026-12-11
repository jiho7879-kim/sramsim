"""Offline regression checks for fixed cell dependency and leakage units."""
import csv
import math
import tempfile
import unittest
from pathlib import Path

from sram_comparison.calculator import calculate_run_kpis, expected_measures_for_job
from sram_comparison.config import load_config
from sram_comparison.job_generator import generate_jobs
from sram_comparison.kpi_registry import CELL_MEASURES, TR_LEAKAGE_MEASURES, display_scale
from sram_comparison.models import ParsedRun
from sram_comparison.report_writer import write_dependency_reports, write_special_report, write_corner_spec_reports, write_kpi_csv
from sram_comparison.deck_builder import build_job
from sram_comparison.reuse import current_fingerprint
from sram_comparison.pipeline import collect, report, runs_root, results_root

ROOT = Path(__file__).resolve().parents[1]

class FixedCellDependencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.cfg = load_config(ROOT/'config/sram_compare.yaml', workspace_root=self.work, resource_root=ROOT)
        self.cfg['cells'] = {'HD': self.cfg['cells']['HD']}
        self.cfg['simulation']['dependency_corners'] = ['TT', 'SSG']
        self.cfg['simulation']['temperature'] = {'reference':25, 'points':[-40,25,125]}
        self.cfg['simulation']['vop'] = {'reference':0.75, 'points':[0.6,0.75,0.9]}
        self.cfg['corner_spec']['corners'] = ['TT']
        self.cfg['corner_spec']['temperature'] = 25
        self.cfg['corner_spec']['vop'] = 0.75

    def _without_grand(self):
        # v1.2.5: fixed tr/snmr_iread dependency jobs exist only without Grand MC.
        self.cfg['simulation']['dependency_variations'] = {
            'tr': ['global', 'local'], 'snmr_iread': ['global', 'local'], 'bwrm': ['local', 'grand']}

    def test_scope_and_unique_points(self):
        expected = {(-40,.75),(25,.75),(125,.75),(25,.6),(25,.9)}
        for scope in ['all','margin']:
            jobs = generate_jobs(self.cfg, scope)
            self.assertFalse([j for j in jobs if j.purpose=='fixed_dependency' and j.deck=='snmr_iread'])
            self.assertEqual(len([j for j in jobs if j.purpose=='fixed_dependency' and j.deck=='isb']), 20)
        self._without_grand()
        for scope in ['all','margin']:
            jobs = generate_jobs(self.cfg, scope)
            selected = [j for j in jobs if j.purpose=='fixed_dependency' and j.deck in {'snmr_iread','isb'}]
            self.assertEqual(len(selected),40)  # 2 models x 2 corners x 5 points x 2 decks
            self.assertEqual(len({j.run_id for j in selected}),len(selected))
            for j in selected:
                self.assertFalse(j.mc_enabled)
                self.assertEqual(j.variation,'fixed')
                self.assertEqual(j.mc_events,1)
            for model in ['model_A','model_B']:
                for corner in ['TT','SSG']:
                    for deck in ['snmr_iread','isb']:
                        self.assertEqual({(j.temp,j.vop) for j in selected if (j.model_key,j.corner,j.deck)==(model,corner,deck)},expected)
            self.assertEqual({j.variation for j in jobs if j.deck=='snmr_iread' and j.purpose=='dependency'}, {'global','local'})
        for scope in ['device','special','corner_spec','corner_spec_full_temp']:
            self.assertFalse(any(j.purpose=='fixed_dependency' and j.deck in {'snmr_iread','isb'} for j in generate_jobs(self.cfg,scope)))

    def test_fixed_values_and_missing_measure(self):
        self._without_grand()
        jobs = [j for j in generate_jobs(self.cfg,'margin') if j.purpose=='fixed_dependency']
        for deck,item,measure,value,expected in [('snmr_iread','Iread','snmr_iread_mot',-2.5e-5,2.5e-5),('isb','Istby','isb',7.5e-12,7.5e-12)]:
            job = next(j for j in jobs if j.deck==deck)
            self.assertEqual(expected_measures_for_job(job),[measure])
            kpis = calculate_run_kpis(ParsedRun(job,{measure:[value]}, {}, []),self.cfg)
            self.assertEqual(len(kpis),1)
            r=kpis[0]
            self.assertEqual((r.item,r.category,r.statistic,r.unit_si,r.source_measure),(item,'Fixed','fixed','A',measure))
            self.assertEqual(r.value_si,expected)
            self.assertTrue(math.isnan(calculate_run_kpis(ParsedRun(job,{}, {}, []),self.cfg)[0].value_si))

    def test_pipeline_reports_and_raw_si(self):
        self._without_grand()
        # Synthetic PrimeSim measurement table fixtures; no simulator submission.
        for j in generate_jobs(self.cfg,'margin'):
            if j.purpose != 'fixed_dependency':
                continue
            run_dir = runs_root(self.cfg)/j.run_id
            run_dir.mkdir(parents=True)
            scale=1 if j.model_key=='model_A' else 2
            name,value=('snmr_iread_mot',-25e-6*scale) if j.deck=='snmr_iread' else ('isb',7.5e-12*scale)
            (run_dir/'out.md0').write_text(f'mc_index {name} alter#\n1 {value} 1\n')
        kpis=collect(self.cfg,scope='margin')
        self.assertEqual(len([r for r in kpis if r.purpose=='fixed_dependency']),40)
        out=results_root(self.cfg,'margin')
        write_dependency_reports(out,kpis,self.cfg)
        for name,axis in [('reports/dependency_temperature.csv','25C'),('reports/dependency_vdd.csv','0.75V')]:
            with (out/name).open(encoding='utf-8-sig') as f:
                rows=list(csv.DictReader(f))
            for item,unit,expected in [('Iread','uA',25),('Istby','pA',7.5)]:
                subset=[r for r in rows if r['Cell']=='HD' and r['Item']==item and r['Category']=='Fixed' and r['Corner']=='TT']
                a=next(r for r in subset if r['Row Type']=='Model A Abs')
                self.assertEqual(a['Unit'],unit)
                self.assertAlmostEqual(float(a[axis]),expected)
                ratio=next(r for r in subset if r['Row Type']=='Model Gap (B/A)')
                self.assertEqual(ratio['Unit'],'ratio')
                self.assertAlmostEqual(float(ratio[axis]),2)
        with (out/'kpi_results.csv').open(encoding='utf-8-sig') as f:
            raw=list(csv.DictReader(f))
        self.assertTrue(all(r['unit_si']=='A' for r in raw if r['purpose']=='fixed_dependency'))

    def test_leakage_registry_and_reports(self):
        self._without_grand()
        for item in [*TR_LEAKAGE_MEASURES,'Leakage_Worst','Istby']:
            self.assertEqual(display_scale(item),(1e12,'pA'))
        for item in ['Iread','Iwrite','Idsat','Idlin']:
            self.assertEqual(display_scale(item),(1e6,'uA'))
        recs=[]
        for scope in ['device','corner_spec']:
            # Corner Spec fixed TR comes from the Grand first sample (v1.2.9).
            fixed=(lambda j: not j.mc_enabled) if scope=='device' else (lambda j: j.variation=='grand')
            j=next(j for j in generate_jobs(self.cfg,scope) if j.deck=='tr' and fixed(j) and j.model_key=='model_A' and j.corner=='TT' and j.temp==25 and j.vop==.75)
            measures={m:[2e-12] for devices in TR_LEAKAGE_MEASURES.values() for m in devices.values()}
            recs.extend(calculate_run_kpis(ParsedRun(j,measures,{},[]),self.cfg))
        write_dependency_reports(self.work,recs,self.cfg)
        write_corner_spec_reports(self.work,recs,self.cfg)
        for name,axis in [('reports/dependency_temperature.csv','25C'),('reports/dependency_vdd.csv','0.75V'),('reports/corner_spec_wide.csv','TT')]:
            with (self.work/name).open(encoding='utf-8-sig') as f:
                rows=list(csv.DictReader(f))
            for item in TR_LEAKAGE_MEASURES:
                selected=[r for r in rows if r['Item']==item and r['Row Type']=='Model A Abs' and r['Device']=='PU' and r.get('Corner','TT')=='TT']
                self.assertTrue(selected)
                self.assertEqual(selected[0]['Unit'],'pA')
                self.assertAlmostEqual(float(selected[0][axis]),2)
        j=next(j for j in generate_jobs(self.cfg,'special') if j.deck=='isb' and j.corner=='FFPG' and j.temp==125 and abs(j.vop-.825)<1e-12)
        recs=calculate_run_kpis(ParsedRun(j,{'isb':[2e-12]}, {}, []),self.cfg)
        write_special_report(self.work,recs,self.cfg)
        with (self.work/'reports/special_points.csv').open(encoding='utf-8-sig') as f:
            r=next(r for r in csv.DictReader(f) if r['Item']=='Leakage_Worst')
        self.assertEqual(r['Unit'],'pA')

    def test_equivalent_fixed_inputs_keep_fingerprint(self):
        self._without_grand()
        for deck,summary_purpose in [('snmr_iread','iread_summary_nominal'),('isb','isb_summary')]:
            jobs=generate_jobs(self.cfg,'all')
            common=lambda j: j.model_key=='model_A' and j.corner=='TT' and j.temp==25 and j.vop==.75 and j.deck==deck
            fixed=next(j for j in jobs if common(j) and j.purpose=='fixed_dependency')
            old=next(j for j in jobs if common(j) and j.purpose==summary_purpose)
            paths=[build_job(self.cfg,j,self.work/'test_runs',ROOT/'templates') for j in (fixed,old)]
            self.assertEqual(current_fingerprint(paths[0]),current_fingerprint(paths[1]))

if __name__=='__main__':
    unittest.main()
