# v1.2.12 verification

- Full offline regression suite: **95 passed** (new `test_grand_median_v1212.py`, 5 tests).
- Every base scope vs its `_grand_median` scope (bundled YAML): same job conditions and purposes, no fixed job left, all base Grand MC run IDs kept. Job counts: ALL 1032, Device 234, Margin 720, Special 354, Corner Spec 660, Corner Spec full temp 2640. Run IDs not in any normal mode: all 156, device 0, margin 78, special 84, corner_spec 198, corner_spec_full_temp 792.
- Calculator: Fixed = PrimeSim `med` (full-sample median fallback); normal modes unchanged (`@mc_first` / fixed run).
- End-to-end `report` on fake PrimeSim outputs for `corner_spec_grand_median`: kpi_results.csv holds medians only, `reports/grand_median_skew.csv` has fixed/median/skew rows for Iwrite, Iread, Iret, Istby, Vtsat, ...; corner_spec reports written.
- CLI: `plan --scope corner_spec --grand-median` writes under `results/<profile>/corner_spec_grand_median/`.
- `python -m py_compile gui/tabs/*.py` passed. GUI not launched (PySide6 not installed here).
- Run with `PYTHONPATH=src:. python -m unittest discover -s tests -q` (add `QT_QPA_PLATFORM=offscreen` for GUI tests).
- Not verified here: PrimeSim/LSF execution and the real PrimeSim `med` row name in a 10k MC output (parser already accepts `med`/`median`).
