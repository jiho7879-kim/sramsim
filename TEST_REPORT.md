# v1.2.16 verification

- Full offline regression suite: **109 passed** (`test_skew_offset_names_v1216.py`, 2 tests).
- Fingerprints of all 4,440 unique jobs from every scope (bundled YAML) are identical before and after the change, and no rendered deck or include contains `SKW`.
- `python -m compileall -q src gui tests` passed.
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q` (add `QT_QPA_PLATFORM=offscreen` for GUI tests).
- Not verified here: PrimeSim/LSF execution.
