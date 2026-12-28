# v1.2.15 verification

- Full offline regression suite: **107 passed** (`test_rerun_missing_v1215.py`, 10 tests).
- The new tests use a fake `primesim_sub` and `bjobs`: killed, purged, truncated, empty and still-running jobs, a kill during the wait, `--force` with a running job, LSF not answering, and the rerun question (read-only).
- CLI end to end with the same fakes: Device scope with one killed job exits with 1 and lists it; the second run submits only that job and writes the reports.
- GUI: the main window was built offscreen (PySide6) and every button of the rerun question was exercised.
- `python -m compileall -q src gui tests` passed.
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q` (add `QT_QPA_PLATFORM=offscreen` for GUI tests).
- Not verified here: PrimeSim/LSF execution, including the site's exact `bjobs` "is not found" message.
