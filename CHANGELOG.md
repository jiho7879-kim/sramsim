# SRAM Comparison v1.2.5 — TR/SNMR/BWRM job set

- **Fixed dependency from Grand MC (TR, SNMR/Iread):** the first MC sample of the Grand dependency job carries no variation, so it supplies the fixed values. Separate `tr`/`snmr_iread` `fixed_dependency` jobs are no longer generated. KPI rows keep `purpose=fixed_dependency`, category `Fixed`, statistic `fixed`; `source_measure` ends in `@mc_first`.
- **Fallback:** if `grand` is removed from `simulation.dependency_variations.<deck>`, the dedicated non-MC fixed job is generated again (same run IDs as before).
- **Parser:** MC summary parsing also stores the first data row as statistic `nominal`. Parser cache version bumped, so existing runs are re-parsed once (no re-simulation).
- **Special TR point:** TT / reference temp / reference VOP now includes Global and Local in addition to Grand (special scope; `mismatch_tt` jobs when TT is not a dependency corner).
- **New `worst_margin_temp_low_v`:** `snmr_iread`, Grand, SFG, VOP×0.9, at each `simulation.temperature.points` (default -40/25/125/150). In ALL/Margin/Special and shown in `temperature_report.csv`. Config: `simulation.worst_margin_temperature`.
- **BWRM:** Local added next to Grand for the dependency and low-V temperature jobs. BWRM mean is now computed for Local/Grand (previously only for Global, which was never generated, so BWRM dependency KPIs were empty). Config: `simulation.dependency_variations.bwrm`, `simulation.margin_temperature.variations.bwrm`.
- **SNMR:** no longer taken from Global MC. SNMR mean comes from Local/Grand jobs (category `Local`/`Grand`). Global `snmr_iread` jobs remain for Iread sigma. Special low-V SNMR/BWRM rows now use the Grand category.
- Job count per model x cell with the bundled YAML: ALL 156 -> 151, Device 52 -> 39, Margin 91 -> 99, Special 27 -> 37. Corner Spec unchanged.

---

# SRAM Comparison v1.2.4 — Job generation update

- Replaced `src/sram_comparison/job_generator.py` with the user-provided implementation.
- Added the `corner_spec_full_temp` job scope and aliases `corner_spec_temp` / `spec_temp`.
- Updated scope filtering, corner-spec job generation, dependency job generation, and special KPI job selection exactly as supplied.
- No other simulation modules, templates, or YAML defaults were intentionally changed.

---

# SRAM Comparison v1.2.3 — Fixed Corner process-variation switches

- Fixed Corner jobs now use a dedicated corner-based mapping for the model parameters `mc_global`, `fet_dop_mm`, and `fet_geo_mm`.
- `FFG`, `SSG`, `SFG`, `FSG`: `1,0,0`.
- Functional corners (including `TT`, `FF`, `SS`, `FS`, `SF`, `FFPG`, `SSPG`): `0,1,1`.
- Monte Carlo jobs continue to use the existing YAML `variation` profiles (Local/Global/Grand) unchanged.
- The rendered deck body and simulation fingerprint include the selected values, so Fixed Corner decks with different mappings remain content-distinct and are not incorrectly reused.
- Added regression coverage for Fixed functional/global corners and Global/Grand Monte Carlo jobs.

---

# SRAM Comparison v1.2.1 — CSV compatibility and LSF tracking

- Centralize CSV output on pandas with explicit LF record separators and no index; preserve prior field representations, BOM policy, column order and report archiving.
- Apply to raw gzip MC CSV (bounded batches), CLI DB comparison export, GUI plot and revision comparison CSV exports.
- Track only SUBMITTED LSF job IDs; do not wait for old COMPLETED IDs.
- Add pandas >= 1.5 dependency and six offline regression tests.

---

# SRAM Comparison v1.2.0 — Common engine

- Normalize leakage display units to pA without altering raw SI data.
- Generate non-MC fixed Iread and Istby dependency jobs in ALL/Margin.
- Emit Fixed/fixed KPI records for existing dependency reports, with no changes to GUI, YAML, templates, SQLite schema or MC physics.
- Update CLI scope label and registry version.
- Add five regression tests covering scope, calculation, raw SI, report output and fingerprint equivalence.

---

# SRAM Comparison v1.1.0 — History / SQLite management and Matrix UI

## New features

1. **Simulation Matrix layout:** two-column, four-row configuration grid instead of a compressed single vertical form; responsive widths and explanatory help text.
2. **Mode-aware existing-result discovery:** canonical `results/<profile>/kpi_results.csv` and `results/<profile>/modes/<scope>/kpi_results.csv`, covering all supported modes and existing profiles. Does not scan `_archive` or invent outputs.
3. **Import existing results without running PrimeSim:** GUI multi-select import; optional "Parse existing runs" (existing CLI parse-report, no simulation); CLI `db-sources`, `db-import --source-csv` and `db-import --all-scopes`.
4. **SQLite schema v3:** additive `import_sources` table for per-mode/source provenance, including when content hashes are identical. Old data and the existing SHA256-based snapshot deduplication remain intact. v1/v2 populated databases are automatically backed up before schema upgrade.
5. **History lifecycle:** read-only per-snapshot preview of profile/scope, CSV hash, PDK models, KPI group counts, and input paths; snapshot-specific deletion requires administrator password and exact hash; cascading deletion of associated PDK/KPI metadata; backup before modification; underlying CSVs untouched.
6. **Admin tab:** first-time setup of a workspace-specific administrator credential (PBKDF2-HMAC-SHA256, 300,000 iterations, salt, chmod 0600), and password + typed `RESET DATABASE` + final confirmation to clear all import history. Schema remains usable and consistent backups are retained.
7. **PDK Registry lineage:** select active model; view historical PDK node/platform/version, origin mode, snapshot ID and KPI row counts; warn if current library version differs from latest stored revision; select two snapshots to open existing version comparison.

## Backward compatibility

- No changes to PrimeSim decks, numerical KPI calculations, runner, parser, model library detection or seed configuration.
- SQLite remains explicit opt-in, rollback journal DELETE, with the original unique snapshot constraint `(profile_id, csv_sha256)`; two identical CSV contents under different scopes point to a single snapshot but preserve multiple `import_sources` records.
- `src/sram_comparison/__init__.py` version updated to `1.1.0`.

## Limitations

- GUI administrator password is **not** an OS/database security boundary; direct file access bypasses it. Enforce project filesystem ACLs separately.
- SQLite on NFS/SMB requires **verified cross-host file locking**. Tests cannot certify this; test against the real project filesystem before shared DB writes.
- Existing runs without KPI CSV need `Parse existing runs` using the matching Node YAML profile and job IDs before importing into SQLite.
- GUI requires PySide6. UI interaction, PrimeSim and LSF are not validated in the build environment.

## v1.2.2 — Collection diagnostics and empty-result protection
- Preserve previous KPI and report CSVs if no finite KPI can be collected; write raw_results_index.csv first and fail clearly instead of publishing empty reports.
- Add per-run source paths, directory existence, scheduler state, source count, parsed/missing measurements and finite KPI counts to the raw index.
- Print collection totals and warn about partially collected runs. No changes to simulation, fingerprint reuse, parser semantics, YAML or pandas CSV formatting.
- The reported site-specific empty output has not been reproduced with synthetic ALL measurement tables. Inspect the raw index to determine the actual site cause.
