# v1.2.8 changed files

- `src/sram_comparison/output_layout.py` — new; result file names per mode folder.
- `src/sram_comparison/pipeline.py` — grouped file paths; `reports_for_jobs()` selects reports per mode.
- `src/sram_comparison/report_writer.py`, `review_reports.py`, `precheck.py` — write through `output_path()`; `write_dependency_reports()` can write temperature/vdd separately.
- `gui/background_io.py` — Reports tab lists grouped files.
- `README.md` — results layout section.
- `tests/test_output_layout_v128.py` — new; existing tests updated for new file names.
- `docs/mode_outputs.md` — report table updated.
- `src/sram_comparison/__init__.py` — version 1.2.8.
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
