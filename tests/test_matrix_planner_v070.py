import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from sram_comparison.matrix_planner import estimate_matrix
from sram_comparison.job_generator import generate_jobs
from sram_comparison.config import load_config

class TestMatrixPlanning(unittest.TestCase):
    def test_conservative_no_run_and_upper_bound(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(__file__).resolve().parents[1]
            cfg=load_config(root/'config/sram_compare.yaml',workspace_root=temp,resource_root=root)
            jobs=generate_jobs(cfg,scope='special')[:4]
            got=estimate_matrix(jobs,Path(temp)/'runs'/cfg['_profile_id'])
            self.assertEqual(got['total'],4)
            self.assertEqual(got['counts']['NEEDS_BUILD_CHECK'],4)
            self.assertEqual(got['upper_bound_mc_events'],sum(j.mc_events for j in jobs if j.mc_enabled))
            self.assertFalse((Path(temp)/'runs').exists())
            # No shortcut based solely on a forged COMPLETED status.
            target=Path(temp)/'runs'/cfg['_profile_id']/jobs[0].run_id
            target.mkdir(parents=True)
            (target/'run_status.json').write_text('{"state":"COMPLETED"}')
            again=estimate_matrix(jobs,Path(temp)/'runs'/cfg['_profile_id'])
            self.assertEqual(again['counts']['NEEDS_BUILD_CHECK'],4)
