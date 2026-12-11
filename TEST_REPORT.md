# v1.2.5 verification

- Full offline regression suite: **59 passed** (52 existing + 7 new in `test_grand_fixed_v125.py`).
- `python -m compileall -q src gui tests` passed.
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q`.
- Not verified here: that PrimeSim writes the no-variation sample as the first MC data row in real out.md0/out.mt0 files, PrimeSim/LSF execution, GUI visuals.
