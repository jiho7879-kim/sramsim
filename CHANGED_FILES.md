# v1.2.12 changed files

- `src/sram_comparison/job_generator.py` — `_grand_median` scope suffix (`split_job_scope`, `with_grand_median`, `all_job_scopes`), `to_grand_median_jobs()`.
- `src/sram_comparison/calculator.py` — `run_median()`, `_fixed_records()`: Fixed values from fixed run / MC first sample / MC median (+ first-sample companion); fixed_dependency branches accept the Grand replacement.
- `src/sram_comparison/pipeline.py` — grand median collect switch, `reports/grand_median_skew.csv`, corner spec full-temp check on the base scope.
- `src/sram_comparison/output_layout.py` — `grand_median_skew` path.
- `src/sram_comparison/cli.py` — `--scope <scope>_grand_median`, `--grand-median`, interactive menu 13, scope labels.
- `src/sram_comparison/result_sources.py` — `<mode>_grand_median` folders discovered.
- `gui/tabs/jobs.py`, `gui/tabs/matrix.py`, `gui/tabs/dashboard.py`, `gui/tabs/plot.py` — Grand median checkbox / result scopes.
- `tests/test_grand_median_v1212.py` — new.
- `docs/mode_outputs.md` — Grand median section.
- `src/sram_comparison/__init__.py` — version 1.2.12.
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
