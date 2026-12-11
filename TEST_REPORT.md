# v1.2.7 verification

- Full offline regression suite: **67 passed** (3 new in `test_results_layout_v127.py`).
- `python -m compileall -q src gui tests` passed.
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q`.
- Not verified here: GUI visuals with a real workspace, PrimeSim/LSF execution.
