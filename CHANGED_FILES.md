# v1.2.5 changed files

- `src/sram_comparison/config.py` — defaults: `simulation.dependency_variations`, `margin_temperature.variations`, `worst_margin_temperature`.
- `src/sram_comparison/job_generator.py` — Grand replaces fixed tr/snmr_iread dependency jobs (fallback without Grand), TR special G/L/G, SFG worst low-V SNMR, BWRM Local.
- `src/sram_comparison/parser.py` — first MC sample stored as `nominal`; cache version bump.
- `src/sram_comparison/calculator.py` — fixed values from Grand first sample, SNMR from Local/Grand, BWRM from Local/Grand, special low-V from Grand.
- `src/sram_comparison/report_writer.py`, `review_reports.py`, `gui/plot_data.py` — include `worst_margin_temp_low_v` purpose.
- `tests/test_grand_fixed_v125.py` — new; `tests/test_fixed_cell_dependency_v120.py`, `tests/test_all_collection_v122.py` — fixed-job tests now use the no-Grand fallback.
- `src/sram_comparison/__init__.py` — version 1.2.5.
- `docs/mode_outputs.md` — per-mode outputs document updated for v1.2.5 (renamed from `docs/mode_outputs_v1.2.4.md`).
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
