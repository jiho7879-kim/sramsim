import ast
import unittest
from pathlib import Path

from sram_comparison.calculator import _mismatch_unit, _tr_unit

ROOT = Path(__file__).resolve().parents[1]
TABS = ("dashboard", "config", "jobs", "reports", "plot", "history", "matrix", "pdk", "admin")


class CleanupV1210Tests(unittest.TestCase):
    def test_unit_helpers_follow_registry_then_convention(self):
        self.assertEqual(_tr_unit("Vtsat"), "V")
        self.assertEqual(_tr_unit("Idsat"), "A")
        self.assertEqual(_tr_unit("Vt_unknown_item"), "V")
        self.assertEqual(_tr_unit("Iunknown_item"), "A")
        self.assertEqual(_mismatch_unit("Vtmm_unknown"), "V")
        self.assertEqual(_mismatch_unit("Abeta_unknown"), "ratio")

    def test_analysis_reports_module_removed(self):
        self.assertFalse((ROOT / "src" / "sram_comparison" / "analysis_reports.py").exists())

    def test_main_window_is_assembled_from_tab_mixins(self):
        tree = ast.parse((ROOT / "gui" / "main_window.py").read_text())
        window = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "MainWindow")
        bases = [b.id for b in window.bases if isinstance(b, ast.Name)]
        self.assertEqual(bases[-1], "QMainWindow")
        methods = set()
        for tab in TABS:
            module = ast.parse((ROOT / "gui" / "tabs" / f"{tab}.py").read_text())
            mixins = [n for n in module.body if isinstance(n, ast.ClassDef)]
            self.assertEqual(len(mixins), 1, tab)
            self.assertIn(mixins[0].name, bases)
            names = {n.name for n in mixins[0].body if isinstance(n, ast.FunctionDef)}
            self.assertFalse(names & methods, f"{tab} redefines a method")
            methods |= names
        for tab_builder in ("_create_dashboard_tab", "_create_config_tab", "_create_jobs_tab",
                            "_create_reports_tab", "_create_plot_tab", "_create_history_tab",
                            "_create_matrix_tab", "_create_pdk_tab", "_create_admin_tab"):
            self.assertIn(tab_builder, methods)
        self.assertLess(len((ROOT / "gui" / "main_window.py").read_text().splitlines()), 400)


if __name__ == "__main__":
    unittest.main()
