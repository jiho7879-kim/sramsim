"""Regression coverage for user-selectable matrix, status filtering, plot, SQLite history."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'src')]
from gui.background_io import (scan_job_status, preview_job_matrix, save_selection_manifest,
                               inspect_job, scan_pdk_registry)
from gui.plot_data import build_plot_catalog, selected_series
from sram_comparison.history_db import import_kpi_csv, list_imports, compare_imports


class GUIv050Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.profile = self.home / 'test.yaml'
        self.profile.write_text((ROOT/'config/sram_compare.yaml').read_text(encoding='utf-8'), encoding='utf-8')
        self.csv = self.home / 'kpi_results.csv'

    def write_kpis(self, shift=0):
        cols = ['model_key','model_name','cell','item','device','category','statistic',
                'corner','temp','vop','value_si','unit_si','purpose','pdk_node','pdk_platform','pdk_version']
        with self.csv.open('w',newline='',encoding='utf-8') as f:
            w = csv.DictWriter(f,fieldnames=cols)
            w.writeheader()
            for model in ('AA','BB'):
                for t in (-40,25,125):
                    w.writerow({'model_key':model,'model_name':model,'cell':'HD',
                                'item':'Iread','device':'CELL','category':'Global','statistic':'sigma',
                                'corner':'TT','temp':t,'vop':0.75,
                                'value_si':(10+(t+40)/30+(2 if model=='BB' else 0)+shift)*1e-6,
                                'unit_si':'A','purpose':'dependency','pdk_node':'AAA',
                                'pdk_platform':'B','pdk_version': 'V0.0.0.2' if shift else 'V0.0.0.1'})

    def test_plot_actual_kpis_and_difference(self):
        self.write_kpis()
        got = build_plot_catalog(str(self.csv))
        curves = [c for c in got['curves'] if c['axis']=='Temperature']
        self.assertEqual(len(curves),1)
        c = curves[0]
        self.assertEqual(c['unit'],'uA')
        absolute = selected_series(c,'Absolute','AA','BB')
        self.assertEqual(len(absolute['series']),2)
        delta = selected_series(c,'B-A','AA','BB')
        self.assertEqual(len(delta['series'][0]['points']),3)
        self.assertAlmostEqual(delta['series'][0]['points'][0][1],2.0)
        ratio = selected_series(c,'B/A','AA','BB')
        self.assertAlmostEqual(ratio['series'][0]['points'][0][1],1.2)
        self.assertEqual(build_plot_catalog(str(self.home/'missing.csv'))['curves'],[])

    def test_sqlite_snapshot_idempotent_and_historical_compare(self):
        db = self.home/'shared.sqlite3'
        self.write_kpis()
        a = import_kpi_csv(db,self.csv,'nodeX',self.profile)
        self.assertFalse(a['already_imported'])
        self.assertEqual(a['rows'],6)
        self.assertTrue(import_kpi_csv(db,self.csv,'nodeX',self.profile)['already_imported'])
        self.write_kpis(1)
        b = import_kpi_csv(db,self.csv,'nodeX',self.profile)
        self.assertNotEqual(a['import_id'],b['import_id'])
        self.assertEqual(len(list_imports(db)),2)
        differences = compare_imports(db,a['import_id'],b['import_id'])
        self.assertEqual(len(differences),6)
        self.assertTrue(all(abs(x['delta_si']-1e-6)<1e-15 for x in differences))
        # Many simultaneous read-only snapshots use their own short connections.
        with ThreadPoolExecutor(max_workers=4) as pool:
            lengths = list(pool.map(lambda _: len(list_imports(db)), range(12)))
        self.assertEqual(lengths,[2]*12)
        import sqlite3
        con = sqlite3.connect(db)
        self.assertEqual(con.execute('PRAGMA journal_mode').fetchone()[0],'delete')
        con.close()

    def test_matrix_exact_selected_run_ids(self):
        result = preview_job_matrix(str(self.profile),str(self.home),str(ROOT),'special',
                    {'cell':'HD','corner':'SSG','variation':'local'})
        self.assertGreater(result['total'],result['selected'])
        self.assertGreater(result['selected'],0)
        self.assertTrue(all('HD' in row[2] for row in result['rows']))
        selection = save_selection_manifest(str(self.home),result['run_ids'])
        self.assertEqual(Path(selection).read_text().splitlines(),result['run_ids'])
        self.assertEqual(selection,save_selection_manifest(str(self.home),result['run_ids']))
        with self.assertRaisesRegex(ValueError,'Unsafe'):
            save_selection_manifest(str(self.home),['../../etc/passwd'])

    def test_pdk_registry_preserves_configured_custom_roles(self):
        data = scan_pdk_registry(str(self.profile),str(self.home),str(ROOT))
        self.assertEqual(len(data['rows']),2)
        self.assertEqual({r[2] for r in data['rows']},{'Baseline','Target'})

    def test_long_job_status_does_not_hide_lsf_ids(self):
        args = (str(self.profile),str(self.home),str(ROOT),'special')
        rid = scan_job_status(*args, row_limit=1)['rows'][0][0]
        run = self.home/'runs'/'node_example'/rid
        run.mkdir(parents=True)
        (run/'run_status.json').write_text(json.dumps({
                 'state':'SUBMITTED','job_ids':['991234'],'stdout':'X'*25000}))
        result = inspect_job(str(self.home),'node_example',rid)
        self.assertEqual(result['job_ids'],['991234'])
        self.assertLess(len(result['details']),14000)
        import subprocess
        from unittest.mock import patch
        dummy = subprocess.CompletedProcess([],0,stdout='991234 RUN\n',stderr='')
        with patch('subprocess.run',return_value=dummy) as call:
            live = scan_job_status(*args,row_limit=2,state_filter='RUN',live_lsf=True)
        self.assertEqual(live['matched'],1)
        self.assertEqual(live['counts']['RUN'],1)
        self.assertEqual(call.call_count,1)

    def test_seed_is_only_in_advanced_yaml(self):
        source = '\n'.join(f.read_text() for f in sorted((ROOT/'gui').rglob('*.py')))
        self.assertNotIn('"simulator.seed", "MC seed"',source)
        import yaml
        raw = yaml.safe_load(self.profile.read_text())
        self.assertEqual(raw['simulator']['seed'],12345)

    def test_status_filter_and_job_details(self):
        args = (str(self.profile),str(self.home),str(ROOT),'special')
        first = scan_job_status(*args,row_limit=3)
        rid = first['rows'][0][0]
        run = self.home/'runs'/'node_example'/rid
        run.mkdir(parents=True)
        (run/'run_status.json').write_text(json.dumps({'state':'SUBMITTED','job_ids':['1234']}))
        result = scan_job_status(*args,row_limit=5,state_filter='SUBMITTED')
        self.assertEqual(result['matched'],1)
        self.assertEqual(result['rows'][0][0],rid)
        self.assertEqual(result['counts']['NOT RUN'],result['total']-1)
        self.assertEqual(inspect_job(str(self.home),'node_example',rid)['job_ids'],['1234'])

if __name__=='__main__':
    unittest.main()
