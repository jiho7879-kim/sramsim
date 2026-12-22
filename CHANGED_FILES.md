# v1.2.14 changed files

- `src/sram_comparison/kpi_registry.py` — Iread source measure `snmr_iread_mot` -> `snmr_iread`; registry version.
- `tests/test_iread_measure_v1214.py` — new: Iread KPIs of every scope, normal and Grand median, come from `snmr_iread`.
- `tests/test_fixed_cell_dependency_v120.py`, `test_grand_fixed_v125.py`, `test_names_kpi_v126.py`, `test_reuse_savings_v129.py`, `test_grand_median_v1213.py` — fixtures use `snmr_iread`.
- `README.md`, `docs/mode_outputs.md` — Iread source measure.
- `src/sram_comparison/__init__.py` — version 1.2.14.
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
