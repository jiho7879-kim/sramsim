# v1.2.9 changed files

- `src/sram_comparison/runner.py` — same-batch dedup of identical fingerprints (`_group_same_fingerprint`, `_adopt_leader_result`).
- `src/sram_comparison/matrix_planner.py` — `SAME_BATCH_DUPLICATE` state.
- `src/sram_comparison/job_generator.py` — Corner Spec without tr/snmr_iread fixed jobs; `drop_fixed_iread_summary_covered_by_grand()`, `iread_summary_fixed_purposes_at()`.
- `src/sram_comparison/calculator.py` — Corner Spec Grand emits Fixed device DC/leakage and Iread Fixed from the first MC sample; snmr_iread Grand emits summary `Iread_Fixed` at summary conditions.
- `tests/test_reuse_savings_v129.py` — new. `tests/test_fixed_corner_variation_v123.py`, `tests/test_fixed_cell_dependency_v120.py` — use remaining fixed / Grand Corner Spec jobs.
- `docs/mode_outputs.md`, `docs/reuse_review_v1.2.6.md` — updated.
- `src/sram_comparison/__init__.py` — version 1.2.9.
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
