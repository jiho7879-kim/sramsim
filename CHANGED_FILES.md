# v1.2.10 changed files

- `src/sram_comparison/config.py` — `margin_temperature.variations.snmr_iread` and `worst_margin_temperature.snmr_variations` default to local + grand.
- `src/sram_comparison/job_generator.py` — Local snmr_iread jobs for TT low-V and worst FSG low-V.
- `src/sram_comparison/precheck.py` — library corner sections, leftover `REPLACE_` values, variation names; summary in diagnostics/.
- `src/sram_comparison/output_layout.py` — `precheck_summary` entry.
- `src/sram_comparison/calculator.py` — `_tr_unit()`, `_mismatch_unit()` helpers.
- `src/sram_comparison/analysis_reports.py` — removed (never called).
- `gui/main_window.py` — now only the window shell; `gui/widgets.py` and `gui/tabs/{dashboard,config,jobs,reports,plot,history,matrix,pdk,admin}.py` — new.
- `tests/test_precheck_v1210.py`, `tests/test_cleanup_v1210.py` — new. `tests/test_grand_fixed_v125.py` — low-V Local expectations. `tests/test_gui_v050.py`, `tests/test_history_lifecycle_v110.py` — read the split GUI sources.
- `docs/mode_outputs.md` — updated.
- `src/sram_comparison/__init__.py` — version 1.2.10.
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
