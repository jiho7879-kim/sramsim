import csv
import tempfile
import unittest
from pathlib import Path
from sram_comparison.history_db import import_kpi_csv,compare_revisions

class VersionComparisonTests(unittest.TestCase):
    def test_matching_conditions_units_and_family_warning(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);db=root/'history.sqlite3';src=root/'kpi_results.csv'
            def save(value,node):
                cols=['model_key','cell','item','device','category','statistic','corner','temp','vop','value_si','unit_si','purpose','pdk_node','pdk_platform','pdk_version']
                with src.open('w',newline='') as file:
                    writer=csv.DictWriter(file,fieldnames=cols);writer.writeheader()
                    writer.writerow(dict(model_key='AA',cell='HD',item='SNMR',device='CELL',category='Global',statistic='mean',corner='TT',temp=25,vop=.75,value_si=value,unit_si='V',purpose='dependency',pdk_node=node,pdk_platform='B',pdk_version='V1'))
            save(.1,'A');a=import_kpi_csv(db,src,'node')['import_id']
            save(.11,'A');b=import_kpi_csv(db,src,'node')['import_id']
            got=compare_revisions(db,a,b)
            self.assertEqual(got['matching_count'],1)
            row=got['rows'][0]
            self.assertAlmostEqual(row['baseline'],100)
            self.assertAlmostEqual(row['target'],110)
            self.assertAlmostEqual(row['gap'],10)
            self.assertEqual(row['unit'],'mV')
            self.assertGreater(row['symmetric_difference_pct'],0)
            save(.09,'OTHER');c=import_kpi_csv(db,src,'node')['import_id']
            self.assertEqual(compare_revisions(db,b,c)['rows'][0]['flag'],'DIFFERENT_NODE_PLATFORM')
            with self.assertRaises(ValueError):compare_revisions(db,a,a)
