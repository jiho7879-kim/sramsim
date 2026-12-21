# v1.2.13 verification

- Full offline regression suite: **96 passed** (`test_grand_median_v1213.py`, 6 tests).
- Every base scope vs its `_grand_median` scope (bundled YAML): same conditions/purposes; fixed jobs left are exactly the TT fixed jobs of the normal mode; all base Grand MC run IDs kept.
- Reproduced the reported problem on v1.2.12 with fake PrimeSim outputs that have avg/std but no median row: special_grand_median kpi_summary 51 blank cells, special_points 27, corner_spec_wide 1584 (normal corner_spec: 198 structural blanks).
- After the fix, with and without a median row: all_grand_median, special_grand_median and corner_spec_grand_median produce the same KPI rows as their normal modes, all finite; dependency_temperature/vdd, kpi_summary, special_points and corner_spec_wide have the same blank cells as the normal mode (0, 0, 0, 0, 198). TT values equal the normal mode; non-TT Fixed values equal the sample median.
- `python -m compileall -q src gui tests` passed. GUI not launched (PySide6 not installed here).
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q` (add `QT_QPA_PLATFORM=offscreen` for GUI tests).
- Not verified here: PrimeSim/LSF execution.
