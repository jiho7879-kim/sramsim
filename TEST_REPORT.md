# v1.2.11 verification

- Full offline regression suite: **90 passed** (new `test_cell_subset_v1211.py`, 9 tests).
- Reproduced before the fix: loading the bundled YAML with `cells` = HD+HC or HD only failed with `special_kpi.retention.cell_vop references unknown cell: ULL`.
- After the fix, YAML profiles with HD, HC, ULL, HD+HC, HD+ULL and HD+HC+ULL all load, and every scope (all, device, margin, special, corner_spec, corner_spec_full_temp) plans jobs only for those cells. ULL retention uses 0.50 V only when ULL is configured.
- Downstream audit with fake PrimeSim outputs for HD+HC, HD, ULL and HC+ULL profiles: `report` in all 6 scopes (kpi_results, reports/, review/, diagnostics/) and the CLI commands plan, precheck, parse-report, diagnose-parse, db-import --all-scopes, db-list, db-sources, db-compare ran without errors; KPI records contain only the configured cells. GUI profile save (`save_yaml_profile`) accepts an HD/HC profile that still has `cell_vop: {ULL: 0.50}` (it failed before for the same reason).
- Job counts for the bundled 3-cell YAML are unchanged (ALL 1032, Device 234, Margin 720, Special 354, Corner Spec 660, Corner Spec full temp 2640).
- `python -m compileall -q src gui tests` passed.
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q` (add `QT_QPA_PLATFORM=offscreen` for GUI tests).
- Not verified here: PrimeSim/LSF execution.
