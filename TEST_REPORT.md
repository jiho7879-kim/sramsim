# v1.2.14 verification

- Full offline regression suite: **97 passed** (`test_iread_measure_v1214.py`, 1 test).
- The new test parses PrimeSim-style tables where `snmr_iread1`, `snmr_iread2`, `snmr_iread_mot` and `snmr_iread` all hold different values, for every scope with and without Grand median: every Iread sigma, first-sample, fixed and median value comes from `snmr_iread`.
- `python -m compileall -q src gui tests` passed. GUI not launched (PySide6 not installed here).
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q` (add `QT_QPA_PLATFORM=offscreen` for GUI tests).
- Not verified here: PrimeSim/LSF execution.
