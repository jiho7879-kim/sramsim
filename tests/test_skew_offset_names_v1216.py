"""v1.2.16: VTSGSKEW/VTSLSKEW offset placeholders are spelled SKEW, not SKW."""
import re
import tempfile
import unittest
from pathlib import Path

from sram_comparison.config import load_config
from sram_comparison.deck_builder import _placeholder_values, render_job
from sram_comparison.job_generator import generate_jobs

ROOT = Path(__file__).resolve().parents[1]
STEMS = ("VTMSKEW", "VTSGSKEW", "VTSLSKEW", "MOMSKEW")


class SkewOffsetNameTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = load_config(ROOT / 'config/sram_compare.yaml',
                               workspace_root=Path(tmp.name), resource_root=ROOT)
        self.job = generate_jobs(self.cfg, 'device')[0]

    def test_builder_and_template_use_the_same_offset_names(self):
        expected = {f'OFFSET_{stem}_{dev}' for stem in STEMS for dev in ('PU', 'PG', 'PD')}
        values = _placeholder_values(self.cfg, self.job)
        template = (ROOT / 'templates/include.param.tpl').read_text(encoding='utf-8')
        self.assertEqual({k for k in values if re.match(r'OFFSET_\w+SK', k)}, expected)
        self.assertEqual(set(re.findall(r'#(OFFSET_\w+SK\w*)#', template)), expected)

    def test_rendered_skew_parameters_are_unchanged(self):
        include, _ = render_job(self.cfg, self.job, ROOT / 'templates')
        for stem in STEMS:
            base = self.cfg['defaults'][stem]
            for dev in ('PU1', 'PG1', 'PD1', 'PU2', 'PG2', 'PD2'):
                self.assertIn(f".param {stem}_{dev}='({base}) + (0)'\n", include)


if __name__ == '__main__':
    unittest.main()
