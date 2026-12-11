# v1.2.6 changed files

- `src/sram_comparison/calculator.py` — SNMR/BWRM Grand mean + Local sigma; worst low-V corner filtering for Iread/SNMR.
- `src/sram_comparison/job_generator.py` — clean temp/VOP numbers; worst low-V corners (snmr_iread FSG/SSG/SFG, bwrm SFG Local+Grand).
- `src/sram_comparison/config.py` — `worst_margin_temperature` defaults.
- `src/sram_comparison/deck_builder.py` — readable shared include/deck names with `__rN` revisions; no hash in names.
- `tests/test_names_kpi_v126.py` — new; `tests/test_grand_fixed_v125.py` — updated for the new rules.
- `docs/mode_outputs.md` — per-mode outputs updated for v1.2.6.
- `src/sram_comparison/__init__.py` — version 1.2.6.
- `CHANGELOG.md`, `CHANGED_FILES.md`, `TEST_REPORT.md`, `SHA256_MANIFEST.json` — release metadata.
