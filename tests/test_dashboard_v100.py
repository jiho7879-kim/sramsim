import csv
import json
import tempfile
import unittest
from pathlib import Path
from sram_comparison.dashboard import summarize_kpi_csv
from gui.background_io import export_dashboard

class DashboardTests(unittest.TestCase):
    def test_real_observations_no_pseudodata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);file=root/'kpi_results.csv'
            empty=summarize_kpi_csv(file,'AA','BB')
            self.assertEqual(empty['rows'],0)
            with file.open('w',newline='') as stream:
                cols=['model_key','cell','item','device','category','statistic',
                      'corner','temp','vop','value_si','purpose','pdk_version']
                w=csv.DictWriter(stream,fieldnames=cols);w.writeheader()
                for model,value in [('AA','.1'),('BB','.12')]:
                    w.writerow(dict(model_key=model,cell='HD',item='SNMR',device='CELL',
                        category='Global',statistic='mean',corner='TT',temp=25,vop=.75,
                        value_si=value,purpose='dependency',pdk_version='V1'))
                w.writerow(dict(model_key='BB',cell='HD',item='SNMR',device='CELL',
                    category='Global',statistic='mean',corner='SSG',temp=25,vop=.75,
                    value_si='',purpose='dependency'))
            data=summarize_kpi_csv(file,'AA','BB')
            self.assertEqual(data['rows'],3)
            self.assertEqual(data['valid_rows'],2)
            self.assertEqual(data['invalid_rows'],1)
            self.assertEqual(data['compared'],1)
            self.assertAlmostEqual(data['ranked'][0]['gap'],20)
            snap={'profile_id':'t','scope':'all','jobs':{'total':5,'counts':{'RUN':2}},
                  'kpi':data,'models':{'AA':{'node':'AAA'}}}
            path=root/'dashboard.json'
            export_dashboard(str(path),snap)
            obj=json.loads(path.read_text())
            self.assertEqual(obj['job_counts']['RUN'],2)
            self.assertNotIn('source_path',str(obj))
