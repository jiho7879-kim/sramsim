import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path
from sram_comparison.history_db import (import_kpi_csv,list_pdk_revisions,
    read_experiment_metadata,check_database)

class TestDBv080(unittest.TestCase):
    def test_schema_upgrade_snapshot_privacy_readonly(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);db=root/'db.sqlite3';source=root/'kpi_results.csv'
            con=sqlite3.connect(str(db));con.execute('PRAGMA user_version=1');con.commit();con.close()
            config=root/'node.yaml'
            config.write_text('simulator:\n  version: W-2024\n  seed: 12345\nmodels:\n  AA:\n    spice_lib: /PRIVATE/SECRET/Hspice.lib\ncells:\n  HD: {}\nsimulation:\n  vop: {reference: 0.8}\n')
            with source.open('w',newline='') as f:
                w=csv.DictWriter(f,fieldnames=['model_key','model_name','cell','item','device','category','statistic','corner','temp','vop','value_si','unit_si','purpose','pdk_node','pdk_platform','pdk_version'])
                w.writeheader();w.writerow(dict(model_key='AA',model_name='A',cell='HD',item='SNMR',device='CELL',category='Global',statistic='mean',corner='TT',temp='25',vop='0.8',value_si='0.1',unit_si='V',purpose='dependency',pdk_node='A',pdk_platform='B',pdk_version='V1'))
            done=import_kpi_csv(db,source,'node',config)
            self.assertEqual(check_database(db)['schema_version'],3)
            self.assertEqual(check_database(db)['integrity'],'ok')
            self.assertEqual(len(list_pdk_revisions(db)),1)
            meta=read_experiment_metadata(db,done['import_id'])
            self.assertEqual(meta['config']['reference_vop'],0.8)
            self.assertNotIn('PRIVATE',str(meta))
            self.assertNotIn('spice_lib',str(meta))
