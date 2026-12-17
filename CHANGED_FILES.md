# v1.2.11 changed files

- `src/sram_comparison/config.py` — `validate_config()` skips `cell_vop` entries for cells not under `cells`; new `unused_cell_entries()`.
- `src/sram_comparison/precheck.py` — WARN for settings of unconfigured cells; those entries are excluded from the leftover `REPLACE_` check.
- `tests/test_cell_subset_v1211.py` — new.
- `docs/mode_outputs.md` — precheck table and cell-subset note.
- `src/sram_comparison/__init__.py` — version 1.2.11.
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
