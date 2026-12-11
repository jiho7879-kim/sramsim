# v1.2.4 verification

- Full offline regression suite: **52 passed**, including **11 parameterized subtests**.
- `job_generator.py` passed Python bytecode compilation (`py_compile`).
- Test suite was run with `PYTHONPATH=src`.
- PrimeSim/LSF execution and PDK-specific simulation behavior were not run in this offline test environment.
