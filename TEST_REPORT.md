# v1.2.10 verification

- Full offline regression suite: **81 passed** (new `test_precheck_v1210.py` and `test_cleanup_v1210.py`).
- GUI: the window was built offscreen (`QT_QPA_PLATFORM=offscreen`) before and after the split; same 9 tabs, every tab opened, all 117 window methods present.
- `python -m compileall -q src gui tests` passed; `pyflakes gui/` clean.
- Job counts with the bundled YAML (2 models x 3 cells): ALL 1032 (1014 submitted), Device 234, Margin 720, Special 354, Corner Spec 660, Corner Spec full temp 2640. All modes: 3678 run folders, 2368 distinct fingerprints.
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q` (add `QT_QPA_PLATFORM=offscreen` for GUI tests).
- Not verified here: PrimeSim/LSF execution, precheck against a real PDK .lib file.
