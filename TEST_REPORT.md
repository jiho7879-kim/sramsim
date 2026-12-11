# v1.2.6 verification

- Full offline regression suite: **64 passed** (5 new in `test_names_kpi_v126.py`).
- `python -m compileall -q src gui tests` passed.
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q`.
- Not verified here: real PrimeSim output (first MC row = nominal), PrimeSim/LSF execution, GUI visuals.
