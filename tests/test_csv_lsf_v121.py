"""CSV LF serialization and LSF historical-ID regression tests."""
import csv
import gzip
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from sram_comparison.models import ParsedRun
from sram_comparison.parser import write_run_raw
from sram_comparison.runner import run_all
from sram_comparison.utils import write_csv
from gui.background_io import export_version_diff
from gui.plot_data import write_plot_csv


class CSVCompatibilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def assert_lf(self, data, count):
        self.assertNotIn(b'\r', data)
        self.assertNotIn(b'\n\n', data)
        self.assertTrue(data.endswith(b'\n'))
        self.assertEqual(len(data.splitlines()), count)

    def test_pandas_output_exact_values_and_no_index(self):
        path = self.root / 'test.csv'
        fields = ['identifier', 'value', 'note', 'missing']
        rows = [{'identifier': '001', 'value': 1.2345678901234567e-12,
                 'note': '한글, "quote"', 'ignored': 42},
                {'identifier': 9007199254740993, 'value': float('nan'),
                 'note': False, 'missing': None}]
        write_csv(path, fields, iter(rows))
        self.assert_lf(path.read_bytes(), 3)
        self.assertTrue(path.read_bytes().startswith(b'\xef\xbb\xbf'))
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        self.assertEqual(list(df.columns), fields)
        self.assertEqual(df.to_dict('records'), [
            {'identifier': '001', 'value': str(rows[0]['value']), 'note': rows[0]['note'], 'missing': ''},
            {'identifier': '9007199254740993', 'value': 'nan', 'note': 'False', 'missing': ''}])

    def test_archive_legacy_crlf_and_no_rewrite_of_unchanged_lf(self):
        path = self.root / 'report.csv'
        archive = self.root / 'archive'
        legacy = b'\xef\xbb\xbfa,b\r\n1,2\r\n'
        path.write_bytes(legacy)
        write_csv(path, ['a','b'], [{'a':1,'b':2}], archive_dir=archive)
        self.assertEqual((archive/path.name).read_bytes(), legacy)
        self.assert_lf(path.read_bytes(), 2)
        before = path.stat().st_mtime_ns
        write_csv(path, ['a','b'], [{'a':1,'b':2}], archive_dir=archive)
        self.assertEqual(path.stat().st_mtime_ns, before)
        self.assertEqual((archive/path.name).read_bytes(), legacy)

    def test_empty_and_multiline_quoted_fields(self):
        path = self.root / 'empty.csv'
        write_csv(path, ['a','b'], [])
        self.assert_lf(path.read_bytes(), 1)
        # Literal line breaks inside a diagnostic field are data, not extra records.
        original = 'first\rsecond\nthird'
        write_csv(path, ['a','b'], [{'a':original, 'b':'x'}])
        with path.open(encoding='utf-8-sig', newline='') as f:
            self.assertEqual(list(csv.DictReader(f)), [{'a':original,'b':'x'}])

    def test_gzip_raw_batches(self):
        parsed = ParsedRun(None, {'a':[float(i) for i in range(1003)], 'b':[float('nan')]}, {}, [])
        data = gzip.decompress(write_run_raw(parsed, self.root).read_bytes())
        self.assert_lf(data, 1004)
        rows = list(csv.DictReader(io.StringIO(data.decode())))
        self.assertEqual(rows[0], {'mc_index':'1','a':'0.0','b':'nan'})
        self.assertEqual(rows[-1], {'mc_index':'1003','a':'1002.0','b':''})
        empty = ParsedRun(None, {}, {}, [])
        self.assertEqual(gzip.decompress(write_run_raw(empty,self.root).read_bytes()),b'mc_index\n')

    def test_gui_exports(self):
        plot = self.root / 'plot.csv'
        self.assertEqual(write_plot_csv(plot,[{'name':'A','points':[(.75,1.2),(.8,2.3)]}],'VOP','uA'),2)
        self.assert_lf(plot.read_bytes(),3)
        diff = self.root / 'comparison.csv'
        self.assertEqual(export_version_diff(str(diff),[{'model_key':'AA','item':'Iread','baseline':1e-5}]),1)
        self.assert_lf(diff.read_bytes(),2)

    def test_lsf_tracks_submitted_not_historical_completed(self):
        jobs = [SimpleNamespace(run_id=x) for x in ('old','fresh','reattach','local')]
        statuses = {
            'old': {'state':'COMPLETED','job_ids':['111']},
            'fresh': {'state':'SUBMITTED','job_ids':['222']},
            'reattach': {'state':'SUBMITTED','job_ids':['333']},
            'local': {'state':'COMPLETED','job_ids':[]},
        }
        def fake_run(cfg, job, run_dir, force=False):
            return {'run_id':job.run_id, **statuses[job.run_id]}
        with patch('sram_comparison.runner.reuse_enabled', return_value=False), \
             patch('sram_comparison.runner.run_job', side_effect=fake_run), \
             patch('sram_comparison.runner.wait_for_lsf_jobs') as wait, \
             patch('sram_comparison.runner._finalize_after_wait'), \
             patch('sram_comparison.runner.cleanup_completed_runs'):
            cfg = {'submission':{'max_workers':2}}
            result = run_all(cfg,jobs,self.root)
            wait.assert_called_once_with(cfg,{'222','333'})
            self.assertEqual(result[0]['job_ids'],['111'])


if __name__ == '__main__':
    unittest.main()
