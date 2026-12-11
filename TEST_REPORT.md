# v1.2.9 verification

- Full offline regression suite: **75 passed** (6 new in `test_reuse_savings_v129.py`, including a same-batch run with a fake simulator that is called once for two identical jobs).
- `python -m compileall -q src gui tests` passed.
- Job counts checked with the bundled YAML (2 models x 3 cells): ALL 984 (966 submitted), Device 234, Margin 672, Special 306, Corner Spec 660, Corner Spec full temp 2640.
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q`.
- Not verified here: PrimeSim/LSF execution, and that real PrimeSim Grand output's first data row is the no-variation sample (assumption since v1.2.5, confirmed by the user).
