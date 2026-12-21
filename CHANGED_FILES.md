# v1.2.13 changed files

- `src/sram_comparison/config.py` — default `grand_median.fixed_corners: [TT]`.
- `src/sram_comparison/job_generator.py` — `grand_median_fixed_corners()`, `uses_grand_median()`; `to_grand_median_jobs()` converts only non-TT fixed jobs.
- `src/sram_comparison/calculator.py` — median only for non-TT corners; first-sample companion source `@mc_first_ref`.
- `src/sram_comparison/parser.py` — `missing_medians()`, `add_sample_medians()` (median from all MC samples when PrimeSim has no median row).
- `src/sram_comparison/pipeline.py` — fills missing medians during grand median collect; splits only `@mc_first_ref` companions into the skew report.
- `src/sram_comparison/cli.py`, `gui/tabs/jobs.py` — labels/tooltips.
- `tests/test_grand_median_v1213.py` — replaces `test_grand_median_v1212.py` (TT fixed, no median row, report parity with normal mode).
- `docs/mode_outputs.md` — Grand median section.
- `src/sram_comparison/__init__.py` — version 1.2.13.
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
