"""v1.2.9: precheck checks .lib corner sections, leftover REPLACE_ values and variation names."""
import csv
import tempfile
import unittest
from pathlib import Path

from sram_comparison.config import load_config
from sram_comparison.precheck import lib_sections, run_precheck

ROOT = Path(__file__).resolve().parents[1]


class PrecheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.cfg = load_config(ROOT / 'config/sram_compare.yaml', workspace_root=self.dir, resource_root=ROOT)
        self.cfg['cells'] = {'HD': self.cfg['cells']['HD']}

    def _rows(self, scope='special'):
        result = run_precheck(self.cfg, scope=scope, resource_root=ROOT, output_dir=self.dir / 'out')
        self.assertEqual(result['report'], self.dir / 'out' / 'diagnostics' / 'precheck.csv')
        self.assertTrue(result['summary'].name == 'precheck_summary.txt' and result['summary'].parent.name == 'diagnostics')
        with result['report'].open(encoding='utf-8-sig') as f:
            return list(csv.DictReader(f))

    def test_lib_sections(self):
        lib = self.dir / 'm.lib'
        lib.write_text('* header\n.lib TT\n.lib "x.lib" FF\n.endl TT\n  .LIB ssg\n.endl\n')
        self.assertEqual(lib_sections(lib), {'TT', 'SSG'})

    def test_missing_corner_is_error(self):
        lib = self.dir / 'm.lib'
        lib.write_text('.lib TT\n.endl\n.lib FFPG\n.endl\n')
        for key in ('model_A', 'model_B'):
            self.cfg['models'][key]['spice_lib'] = str(lib)
        rows = [r for r in self._rows() if r['Section'] == 'Library corners']
        self.assertEqual({r['Status'] for r in rows}, {'ERROR'})
        self.assertIn('SSG', rows[0]['Detail'])
        lib.write_text(''.join(f'.lib {c}\n.endl\n' for c in ('TT', 'FFPG', 'SSG', 'SFG', 'FSG')))
        rows = [r for r in self._rows() if r['Section'] == 'Library corners']
        self.assertEqual({r['Status'] for r in rows}, {'PASS'})

    def test_replace_markers_and_variations(self):
        self.cfg['special_kpi']['retention']['note'] = 'REPLACE_ME'
        self.cfg['simulation']['dependency_variations']['tr'] = ['global', 'local', 'grand', 'typo']
        rows = {(r['Section'], r['Check']): r for r in self._rows('all')}
        leftover = rows[('Configuration', 'Leftover REPLACE_ values')]
        self.assertEqual(leftover['Status'], 'ERROR')
        self.assertIn('special_kpi.retention.note', leftover['Detail'])
        self.assertEqual(rows[('Monte Carlo', 'Variation names')]['Status'], 'ERROR')


if __name__ == '__main__':
    unittest.main()
