# v1.2.8 verification

- Full offline regression suite: **69 passed** (2 new in `test_output_layout_v128.py`).
- `python -m compileall -q src gui tests` passed.
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q`.
- Not verified here: GUI visuals with a real workspace, PrimeSim/LSF execution.
