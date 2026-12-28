# SRAM Comparison v1.2.16 — SKEW placeholder spelling

- **Typo fixed:** the offset placeholders `OFFSET_VTSGSKW_*` and `OFFSET_VTSLSKW_*` are now `OFFSET_VTSGSKEW_*` and `OFFSET_VTSLSKEW_*`, in both `deck_builder.py` and `templates/include.param.tpl`. Update both files together: a mismatch stops the deck build with `Unresolved placeholders`.
- Earlier results are not affected. Both files used the same misspelled name, so the offsets were filled in correctly and the name never reached a generated deck.
- Jobs, decks, run IDs and fingerprints are unchanged: no new simulation.

---

# SRAM Comparison v1.2.15 — rerun submits only killed or missing jobs

- **Killed jobs are resubmitted:** before each run, jobs still recorded as SUBMITTED are checked in LSF by job ID. Finished ones are recorded as completed, killed ones (EXIT) and ones without a valid result are submitted again, alive ones are waited for. Before, one EXIT job made every rerun stop with the same error and submit nothing, and jobs whose LSF history was purged could not be recovered without `--force`.
- **Question before running:** when the scope already has results or running jobs, the CLI menu (full flows, Resume) and the GUI (Run + report, Resume) show the counts and ask: submit only the missing jobs (default), rerun all, or cancel. Commands with arguments never ask and submit only the missing jobs.
- **Results are judged by content:** MC needs the avg/std summary rows or all `mc_events` samples; fixed needs one data row. Empty or truncated tables no longer count as completed or as a reuse source (new state `FINISHED_INCOMPLETE`). Files left by an earlier run are not credited to a new job.
- **A killed job no longer stops the wait:** the other jobs finish and are recorded, then the failed jobs are listed (new state `KILLED`), the exit code is 1 and reports are not updated. Jobs that end without any measure file are listed as a warning and reports continue, as before.
- **`--force` does not resubmit jobs that are still running** for the same input.
- If `bjobs` cannot tell the state of an earlier job (LSF down), nothing is submitted.
- GUI status filter: added KILLED, EXIT and FINISHED_INCOMPLETE.
- Jobs, decks, run IDs and fingerprints are unchanged.

---

# SRAM Comparison v1.2.14 — Iread KPIs use the `snmr_iread` measure

- **Iread source measure:** every Iread KPI (Global/Local/Grand sigma, first-sample Fixed, Grand median, Iread summary, and the derived Iread_Center, −3σ/−6σ, Worst and CV/I values) is now computed from `snmr_iread`. Before, all of them used `snmr_iread_mot` = min(`snmr_iread1`, `snmr_iread2`). In the bundled deck `snmr_iread` equals `snmr_iread1`.
- Taking the smaller side of each MC sample shifts the distribution, so Iread sigma and median change on existing data. Fixed values change only where the two sides differ.
- Jobs, decks, run IDs and fingerprints are unchanged: no new simulation. Run `parse-report` to regenerate results from existing runs. KPI results or History snapshots made before v1.2.14 use the old measure, so regenerate them before comparing Iread; `source_measure` shows which one was used.
- KPI registry version 2026.12.22-v3. `docs/mode_outputs.md` updated.

---

# SRAM Comparison v1.2.13 — Grand median: TT stays fixed, medians always filled

- **TT stays fixed:** in `<scope>_grand_median`, corners listed in `grand_median.fixed_corners` (default `[TT]`) keep their fixed jobs and first-sample Fixed values exactly as in the normal mode. Only the other corners run their fixed jobs as Grand MC and take Fixed values from the Grand MC median (including Fixed values that already came from existing Grand jobs, e.g. SSG/SFG Iread center, corner spec Device DC). Global/Local sigma jobs are unchanged.
- **Reports filled:** v1.2.12 left Grand median values empty when the PrimeSim MC output had no median row, so kpi_summary, special_points, corner_spec and dependency reports lost those rows. Missing medians are now computed once from all MC samples and kept in the parse cache.
- Skew-report companions now use `source_measure` `...@mc_first_ref` and never reach kpi_results.csv (needed so TT first-sample Fixed values stay in kpi_results.csv).
- `reports/grand_median_skew.csv` lists only median-based (non-TT) values.
- Bundled YAML job counts per grand median scope are unchanged; fixed jobs left (TT): all 114, margin 78, special 42, corner_spec 18, full temp 72. New run IDs vs normal modes: all 42, special 42, corner_spec 180, full temp 720, device/margin 0.
- `docs/mode_outputs.md` updated.

---

# SRAM Comparison v1.2.12 — Grand median option for every mode

- **Grand median:** any scope can run as `<scope>_grand_median` (CLI `--scope corner_spec_grand_median` or `--scope corner_spec --grand-median`, interactive menu 13, GUI Jobs tab **Grand median** checkbox). For model work where the fixed corner and the MC distribution are skewed.
- Every fixed (MC=1) job becomes a Grand MC job at the same condition and purpose (iwrite, isb, retention, Iread summary, fixed dependency); job counts equal the base mode. Grand MC jobs that already exist keep their run IDs, so normal-mode runs are reused (device_grand_median needs no new simulation).
- Every Fixed value is the Grand MC median (PrimeSim `med` row, else the median of parsed samples) instead of the first sample; `source_measure` ends in `@mc_median`. KPI items, categories, statistics and report layouts are unchanged; derived values (Iread_Center, Iread −Nσ, CV/I) follow the median.
- New `reports/grand_median_skew.csv`: per Fixed value `fixed_first_sample` (Grand first sample = fixed), `grand_median`, `skew_median_minus_fixed`, `skew_pct`, for all decks from the same Grand run.
- Results go to `results/<profile>/<scope>_grand_median/`; History discovery and Plot Explorer list these folders.
- `docs/mode_outputs.md` updated.

---

# SRAM Comparison v1.2.11 — Run any subset of cells

- **Cell subset:** a profile may list any cells under `cells` (one or several, any combination such as HD only or HD+HC). Only those cells are simulated in every mode. Before, removing ULL from `cells` stopped config loading with `special_kpi.retention.cell_vop references unknown cell: ULL`, because the bundled `cell_vop: {ULL: 0.50}` was still present.
- Per-cell settings for cells not under `cells` are now ignored instead of failing: `special_kpi.retention.cell_vop`, `summary_kpi.cv_i.capacitance_ff`, `models.<key>.cell_overrides`. The ULL retention voltage (0.50 V) applies only when ULL is configured. A bad voltage for a configured cell is still a config error.
- **precheck:** new WARN `Settings for unconfigured cells` lists those ignored entries (so a misspelling like `cell_vop: {UL: 0.50}` stays visible). `REPLACE_` values inside them (e.g. `capacitance_ff.ULL: REPLACE_FF`) no longer trigger the leftover `REPLACE_` ERROR.
- **Downstream audit:** reports (all 6 scopes), review/diagnostics files, precheck, history DB commands and GUI profile save were run with HD+HC, HD, ULL and HC+ULL profiles; no other step depends on a specific cell. The only failure was the config check above (it also blocked GUI Save of an HD/HC profile).
- Job counts for the bundled 3-cell YAML are unchanged.

---

# SRAM Comparison v1.2.10 — Low-V SNMR sigma, stricter precheck, code cleanup

- **Low-V SNMR Local:** `margin_temp_low_v` (TT) and `worst_margin_temp_low_v` (FSG only) now also run a Local `snmr_iread` job at -40/25/125/150C, VOP×0.9, so SNMR has a Local sigma next to the Grand mean. TT Local also gives Iread Local sigma; FSG Local gives only SNMR. SSG/SFG stay Grand only. Config: `simulation.margin_temperature.variations.snmr_iread` and `worst_margin_temperature.snmr_variations` (default local, grand). Bundled YAML: ALL 984 → 1032 (1014 submitted), Margin 672 → 720, Special 306 → 354.
- **precheck:** new ERROR checks for missing `.lib <corner>` sections in each model library (skipped when the file is not readable), leftover `REPLACE_` values anywhere in the YAML, and job variations not defined under `variation`. The text summary moves to `diagnostics/precheck_summary.txt`.
- **Cleanup:** removed the unused `analysis_reports.py`; calculator uses `_tr_unit()` / `_mismatch_unit()` instead of repeating the registry lookup; `gui/main_window.py` (2,150 lines) is split into `gui/widgets.py` and one mixin per tab under `gui/tabs/`. GUI behaviour is unchanged.
- `docs/mode_outputs.md` updated.

---

# SRAM Comparison v1.2.9 — Fewer redundant simulations

- **Same-batch dedup:** jobs in one run with different run IDs but an identical rendered include+deck (same fingerprint) are submitted once. The leader is the job whose own run already holds or tracks the result, otherwise the first one; the others adopt its verified result after the LSF wait (`completed_via: same-batch-reuse`, reuse block in run_metadata). Bundled YAML: ALL submits 966 of 984 jobs (isb fixed_dependency = isb_summary at TT/25/125/150C). `matrix` preview shows `SAME_BATCH_DUPLICATE`. `--force` and `reuse.enabled: false` submit every job.
- **Corner Spec:** no separate `tr` / `snmr_iread` fixed jobs. Device DC and leakage Fixed values and Iread Fixed come from the Grand MC first sample at the same corner/temperature (all 11 corners; G corners confirmed equal). corner_spec 792 → 660 jobs, corner_spec_full_temp 3168 → 2640.
- **Iread summary fixed:** `iread_summary_nominal` / `iread_summary_center` fixed jobs are dropped when the same mode has a `snmr_iread` Grand job at the same model/cell/corner/temperature/VOP; the calculator emits `Iread_Fixed` (Summary) from that job's first sample. SSG/SFG center comes from `worst_margin_temp_low_v` Grand (ALL/Margin/Special); TT nominal from the dependency Grand (ALL/Margin). Special alone keeps the TT nominal fixed job. ALL 1002 → 984, Margin 690 → 672, Special 318 → 306.
- KPI items, categories and report layouts are unchanged; affected records have `source_measure` ending in `@mc_first`.
- `docs/mode_outputs.md` and `docs/reuse_review_v1.2.6.md` updated.

---

# SRAM Comparison v1.2.8 — Grouped result file names, reports only where jobs exist

- Inside `results/<profile>/<mode>/`: `kpi_results.csv` stays at the top; `reports/` (dependency_temperature, dependency_vdd, special_points, kpi_summary, corner_spec_wide, corner_spec_long), `review/` (model_gap_ranking, trend_alerts), `diagnostics/` (run_plan, parse_index, precheck, parse_diagnostics). Mapping lives in `src/sram_comparison/output_layout.py`.
- A report is written only when the mode has jobs that feed it: temperature/vdd need dependency jobs at more than one temperature/VOP (low-V jobs also feed temperature); special_points needs retention/isb/Iread summary/low-V jobs; kpi_summary needs Iread/Isb summary jobs; corner spec tables only in corner spec modes. Device now writes no special/summary report; Special writes no vdd report.
- GUI Reports tab lists the grouped files. `runs/<profile>/` is unchanged and still shared by all modes (cross-mode reuse).
- Files written by earlier versions are not moved or deleted.

---

# SRAM Comparison v1.2.7 — Unified results layout

- Every mode, including ALL, now writes to `results/<profile>/<mode>/` (e.g. `results/node/all/`, `results/node/margin/`). The `modes/` level and the ALL special case are gone. Archives go to `results/<profile>/<mode>/_archive/<timestamp>/`.
- Existing files in the legacy locations (`results/<profile>/*.csv`, `results/<profile>/modes/<mode>/`) are not moved or deleted. History import (`db-sources`, GUI Import existing KPI) still discovers them and infers the scope from the legacy path; the GUI report list shows both.
- To produce reports in the new location from existing runs without simulating: `python sram_compare.py parse-report --scope <mode> --config ...`.
- No changes to jobs, decks, KPI calculation or report contents.

---

# SRAM Comparison v1.2.6 — KPI rules, clean VOP, readable shared file names

- **KPI rules (non-corner-spec):** Iread sigma from Global, Local and Grand. SNMR: mean from Grand, sigma from Local (category `Local`, statistic `sigma`). BWRM: mean from Grand, sigma from Local. Global no longer yields SNMR/BWRM.
- **Worst low-V (`worst_margin_temp_low_v`, VOP×0.9, -40/25/125/150C):** `snmr_iread` Grand at FSG (SNMR mean only) and SSG/SFG (Iread Grand sigma only); `bwrm` Local+Grand at SFG. Config `simulation.worst_margin_temperature`: `iread_corners`, `snmr_corners`, `bwrm_corners`, `bwrm_variations`. (v1.2.5 used SFG for SNMR; corrected to FSG.)
- **Clean numbers:** job temperature/VOP are rounded to 10 significant digits, so 0.75×1.1 is written as 0.825 (not 0.8250000000000001). Run IDs are unchanged; 0.825V jobs get new include content and are simulated once more.
- **Readable shared file names (no hash):** `runs/<profile>/_shared/includes/inc__<model>__<cell>__T<temp>C__V<vop>__seed<seed>.param`, `runs/<profile>/_shared/decks/<deck>__<model>__<cell>__<corner>__<global|local|grand>__mc<N>.in` or `...__fixed.in`. Same name with different content gets `__r2`, `__r3`; existing files are never overwritten. Reuse is still decided by file content, so completed runs are not re-simulated because of the rename. Old hash-named files are left in place.
- Job count per model x cell (bundled YAML): ALL 167, Device 39, Margin 115, Special 53.
- `docs/mode_outputs.md` updated.

---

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
