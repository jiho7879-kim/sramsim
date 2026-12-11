import csv
import tempfile
import unittest
from pathlib import Path
from gui.plot_data import build_plot_catalog, overlay_corner_series, write_plot_csv

class TestPlotExplorer(unittest.TestCase):
    def test_corner_overlay_and_export(self):
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'kpi_results.csv'
            columns=['model_key','model_name','cell','item','device','category','statistic','corner','temp','vop','value_si','purpose']
            with source.open('w',newline='') as f:
                writer=csv.DictWriter(f,fieldnames=columns);writer.writeheader()
                for corner in ('TT','SSG'):
                    for model in ('AA','BB'):
                        for t in (-40,25,125):
                            writer.writerow(dict(model_key=model,model_name=model,cell='HD',item='SNMR',device='CELL',
                                category='Global',statistic='mean',corner=corner,temp=t,vop=.75,
                                value_si=.12 + t/10000 + (.01 if model=='BB' else 0),purpose='dependency'))
            data=build_plot_catalog(str(source))['curves']
            c=next(x for x in data if x['axis']=='Temperature')
            over=overlay_corner_series(data,c,'B-A','AA','BB')
            self.assertEqual(over['corners'],2)
            self.assertEqual(len(over['series']),2)
            self.assertAlmostEqual(over['series'][0]['points'][0][1],10.0)
            target=Path(temp)/'visible.csv'
            self.assertEqual(write_plot_csv(target,over['series'],'Temperature','mV'),6)
            with target.open(encoding='utf-8-sig') as readback:
                self.assertEqual(len(list(csv.DictReader(readback))),6)
            self.assertEqual(overlay_corner_series(data,c,'B/A','AA','missing')['series'],[])
