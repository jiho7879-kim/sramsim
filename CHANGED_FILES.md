# v1.2.15 changed files

- `src/sram_comparison/runner.py` — settle earlier submissions by LSF job ID, wait past killed jobs, failure list, read-only rerun summary, no duplicate of alive jobs with `--force`.
- `src/sram_comparison/parser.py`, `reuse.py` — results are judged by content.
- `src/sram_comparison/deck_builder.py` — `render_job` / `intended_fingerprint` split out of `build_job` (same output).
- `src/sram_comparison/pipeline.py`, `cli.py` — rerun question in the menu, exit code 1 with the failed-job list.
- `gui/background_io.py`, `gui/tabs/jobs.py` — rerun question, status filter entries.
- `tests/test_rerun_missing_v1215.py` — new. `tests/test_reuse_savings_v129.py` — fake simulator writes a real measure table.
- `README.md`, `docs/mode_outputs.md` — rerun behaviour.
- `src/sram_comparison/__init__.py` — version 1.2.15.
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
