# v1.2.7 changed files

- `src/sram_comparison/pipeline.py` — `results_root()` and `report_archive_dir()` use `results/<profile>/<mode>/` for every mode.
- `src/sram_comparison/result_sources.py` — new layout discovery and scope inference; legacy paths still recognized.
- `gui/background_io.py`, `gui/main_window.py` — report list, dashboard and plot source use the new layout.
- `src/sram_comparison/config.py` — comment only.
- `README.md` — paths updated.
- `tests/test_results_layout_v127.py` — new; `tests/test_pdk_metadata_and_profiles.py` — paths updated.
- `docs/mode_outputs.md` — report path section updated.
- `src/sram_comparison/__init__.py` — version 1.2.7.
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
