# SRAM Comparison v1.2.1

PySide6 GUI + PrimeSim/LSF SRAM comparison engine; Python 3.10+.

## Installation

```bash
python -m pip install -r requirements.txt
python sram_compare_gui.py
```

For command-line mode (requires PyYAML and pandas, but not PySide6):

```bash
python sram_compare.py plan --config config/sram_compare.yaml --scope device
python sram_compare.py precheck --config config/sram_compare.yaml --scope device
python sram_compare.py all --config config/sram_compare.yaml --scope margin
```

The bundled YAML contains `REPLACE_*` markers and cannot submit a real simulation until you configure authorized `.lib`, device models, geometries, and simulator version. **Do not replace them with actual proprietary paths when sharing source archives.**

## Seed policy

The `simulator.seed` field is intentionally **not in Simple settings**. The engine still uses the seed provided in the selected YAML profile, with default `12345`. Advanced YAML is the only GUI place to change it. The same seed remains used for both compared models.

## Main GUI sections

- **Configuration**: node-specific YAML, custom model keys, operating points, TR ΔL; Advanced YAML for uncommon inputs.
- **Jobs & Execution**: full status counts; search/filters; optional live LSF state via one background `bjobs` query; double-click a row for details; `Run selected` submits only the selected Job. `Force rerun` is explicit. Killing the local CLI is NOT the same as cancelling existing LSF jobs. When the scope already has results or running jobs, **Run + report** / **Resume** first ask whether to submit only the missing jobs (default) or rerun all.
- **Reports**: CSV preview (bounded rows).
- **Plot Explorer**: choose output scope (ALL, Device, Margin, Special, Corner Spec), X axis, Cell, KPI, exact curve condition, and Absolute/B-A/B/A. Graph points originate from actual `kpi_results.csv`, and may be absent until report generation. PNG export uses the visible plot.
- **History / DB**: optional, manually import the current Jobs-scope `kpi_results.csv` into SQLite; browse immutable snapshots; historical comparisons are in raw SI units. **Only matching model keys and conditions** are compared.
- **Simulation Matrix**: filter actual jobs by node models, cell, deck, variation, corner, temperature and voltage. Click `Preview selected jobs` before `Run selected matrix`. Selection is invalidated when settings change. A saved content-addressed job-list file under the workspace `sram_selections/` is passed to the child CLI. Use `Parse + report` after the subset completes to create normal results (missing unrun jobs remain missing).
- **PDK Registry**: read Node / Platform / Version from `.lib` header. Read-only; no full file hashing.

Jobs status scanning, YAML validation, live LSF query, KPI CSV scanning, SQLite import, and PDK inspection run off the Qt UI thread. The GUI retains a bounded Job table and bounded console log.

## Running again after killed jobs (v1.2.15)

Run the same mode again (or `resume`). Only jobs without a valid result are submitted:

- The interactive menu and the GUI show `전체 / 결과 있음 / 실행 중 / 결과 없음` and ask: submit only the missing jobs (default), rerun all (`--force`), or cancel. Commands with arguments never ask; they submit only the missing jobs unless `--force` is given.
- A result is valid by content, not by file name: MC needs the avg/std summary rows or all `mc_events` samples, fixed needs one data row.
- Jobs still alive in LSF are never submitted twice, also with `--force`; the run waits for them.
- One killed job does not stop the others. They are recorded as completed, then the killed jobs are listed and the command exits with code 1 without updating reports. Use `parse-report` for a report from the existing results.

## CLI selective simulation

```bash
python sram_compare.py run-ids --config config/YOUR_NODE.yaml --scope special --run-id 'EXACT_RUN_ID'
python sram_compare.py run-ids --config config/YOUR_NODE.yaml --scope device --run-id-file /path/to/selected_ids.txt
# Then update reports:
python sram_compare.py parse-report --config config/YOUR_NODE.yaml --scope device
```

Run IDs are checked against the jobs the engine itself generates. `run-ids` does **not** automatically regenerate full reports unless `--report-after` is explicitly supplied.

## Results layout (v1.2.8)

```
results/<profile>/<mode>/            # mode = all, device, margin, special, corner_spec, corner_spec_full_temp
  kpi_results.csv                    # all KPI records (History import source)
  reports/   dependency_temperature.csv, dependency_vdd.csv, special_points.csv, kpi_summary.csv,
             corner_spec_wide.csv, corner_spec_long.csv
  review/    model_gap_ranking.csv, trend_alerts.csv
  diagnostics/ run_plan.csv, parse_index.csv, precheck.csv, parse_diagnostics.csv
  _archive/<timestamp>/              # previous versions of changed files
```

A report is written only when the mode has jobs that feed it (e.g. Device has no special/summary report; Corner Spec has only the corner spec tables).

## Optional SQLite history for a shared project account

```bash
# Inside a workspace with completed kpi_results.csv:
python sram_compare.py db-import --config config/YOUR_NODE.yaml --scope all --database ./sram_comparison_history.sqlite3
python sram_compare.py db-list --config config/YOUR_NODE.yaml --database ./sram_comparison_history.sqlite3
```

A DB is not created automatically by `run`, `all`, `report`, or the GUI startup. Import is opt-in, idempotent by SHA256 of the CSV + profile ID, and stores immutable row snapshots; it does not replace the original CSVs. Multiple reader connections are allowed; writes use a short, explicit exclusive transaction and 10s busy timeout. **Large imports may hold the SQLite write lock until the import completes.**

**Important filesystem restriction:** SQLite WAL does not work reliably across machines on network filesystems. We explicitly set `journal_mode=DELETE` and never enable WAL. That alone cannot guarantee safety on NFS/SMB: users must verify the actual mount's POSIX lock behavior across machines. SQLite itself cautions that some network filesystem locking is buggy and may cause corruption. If cross-host locking cannot be validated, do NOT host one writable SQLite file on the share; instead keep a host-local DB and share the CSV report snapshots. DuckDB is not selected because common read-only connections and a separate writer connection in other processes also require lifecycle coordination.

**Linux permissions:** On the project directory use your organization's group-access/ACL policy (typically setgid directory and `umask 002` or default ACL). Read access to the `.sqlite3` file and write access to its containing directory are both important for rollback journal creation. Never broadly `chmod 777` and never force-write another user's active database file.

Historical comparison links records on model_key/cell/item/device/category/statistic/corner/temp/vop/purpose and does not silently compare different model keys. SQLite schema v1 is documented in `src/sram_comparison/history_db.py`. A full VCS/source snapshot policy is a future milestone, not a current feature.

## Quality checks

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
python -m compileall -q .
```

Automated tests cover parser-independent features and the original v0.4.2 regression suite. Actual GUI visual behavior, cross-host SQLite lock qualification, PrimeSim/LSF submission, bjobs variations, and non-synthetic hardware results must be tested in the target deployment environment.

## Version roadmap

v0.5.0 integrates Job Monitor/Plot Explorer plus initial Matrix, SQLite history and PDK Registry. Deep KPI dashboards, comprehensive data migration, read/write locking certification on the exact shared filesystem, complete `.lib` content hashes, and VCS-style revision comparison remain further work. Existing versions and source archive snapshots are preserved.


## New phase: v1.0.0 — Integrated Dashboard

- Unified dashboard for observed Job counts, finite/missing KPI records, and top paired model differences.
- Build from actual kpi_results.csv; no synthetic or inferred simulation results.
- Run reads in background, with bounded table and JSON export containing no source filesystem paths.
- Tab refresh by name to avoid breaking Jobs/Reports polling when adding a dashboard.
- All earlier phases integrated; SQLite remains strictly opt-in and production lock validation is required.

### Operations and data integrity

- Use one node-specific YAML for each PDK profile. The same YAML serves GUI and CLI; Simple settings intentionally hides seed.
- Execution remains PrimeSim/LSF dependent. Do not run against the bundled redacted YAML; replace values only in your own secured workspace.
- GUI uses `QThreadPool` and `QProcess` for long-running work. GUI responsiveness under the real cluster and Qt theme is not certified by these headless tests.
- Historical comparison requires two manually imported snapshots. The SQLite import does not start automatically, and historical results are only paired by **exact** model key, unit and condition.
- SQLite schema v1 is upgraded additively to v2 on the next import. Back up an existing shared DB before migration. WAL is OFF. **Cross-host NFS/SMB SQLite locks are not validated here**; if unreliable, do not use one writable DB on the share.
- Snapshot configuration metadata is restricted to a whitelist and hash; it is not a complete Git-style VCS or complete `.lib` hash.
- No automatic 'PASS/FAIL' or SRAM yield specification is inferred from KPI effect-size rankings.

### Run the GUI

```bash
python -m pip install -r requirements.txt
python sram_compare_gui.py
```

### Run tests (works without Qt)

```bash
PYTHONPATH=src:. python -m unittest discover -s tests -q
```

### CLI revision comparison

```bash
python sram_compare.py db-compare --config config/YOUR_NODE.yaml \
  --database ./sram_comparison_history.sqlite3 \
  --baseline-import 1 --target-import 2 --item SNMR \
  --output-csv ./revision_diff.csv
```

---

## v1.1.0: existing results, administrator controls, PDK lineage

### Simulation Matrix

Seven filter controls are arranged in two columns: model key, cell, corner, deck,
variation, temperature and VOP. Empty means no restriction. Always Preview before
Run selected matrix. The existing fingerprint/job reuse policy is unchanged.

### Import completed results into history without re-running PrimeSim

**History / DB → Import existing KPI…** scans only:

```
<workspace>/results/<profile>/<mode>/kpi_results.csv                  # every mode incl. all (v1.2.7+)
<workspace>/results/<profile>/kpi_results.csv                         # legacy ALL (still importable)
<workspace>/results/<profile>/modes/<scope>/kpi_results.csv           # legacy other modes (still importable)
```

Select one or several existing CSV files (including older profiles) and confirm.
No simulation is started. The stored snapshot is immutable. `scope` is inferred
from the canonical path, not the currently selected dropdown. Identical contents
under the same profile deduplicate to the same snapshot; `import_sources` records
all encountered canonical modes/paths.

If only `runs/<profile>/<run_id>/out.md0` or `out.mt0` exists, select the
matching profile and scope, then click **Parse existing runs** in History / DB
(or **Parse + report** in Jobs & Execution). This reads existing runs and creates
KPI CSVs without submitting new jobs. Then import the generated CSV.

CLI equivalents:

```bash
python sram_compare.py db-sources --config config/sram_compare.yaml
python sram_compare.py db-import --scope margin --config config/sram_compare.yaml
python sram_compare.py db-import --source-csv results/<profile>/margin/kpi_results.csv --config config/sram_compare.yaml
python sram_compare.py db-import --all-scopes --config config/sram_compare.yaml
```

### History preview, selective deletion and Admin mode

Select a History row and click **Preview selected snapshot** to inspect its
profile, origin mode(s), full SHA256, PDK models, KPI item counts and CSV path.
**Delete selected snapshot (Admin)** prompts with details and requires the
workspace's administrator password. The app makes a SQLite backup alongside the
DB and deletes only that snapshot plus its associated KPI and PDK rows. The CSV
and run folders are never deleted.

In the **Admin** tab, configure an administrator password once for the workspace
(minimum 12 characters). A salted PBKDF2 credential is written to
`<workspace>/.sram_compare_admin.json` (mode 0600). Resetting the DB requires
the password, typing `RESET DATABASE`, and a final confirmation. The reset also
creates a database backup and retains the schema. Existing CSVs are retained
and may later be re-imported.

The administrator prompt is for **accidental deletion prevention** and is NOT
a full authorization system: an OS user able to write the SQLite file can
modify it directly. Use appropriate ownership/group/ACL controls. On multi-host
NFS/SMB, **do not enable shared DB writes until filesystem locks have been
validated on your actual servers**. Rollback journaling is used; WAL is disabled.

### PDK Registry → version history

Select a configured model and choose **Show selected model history**. The
historical snapshot IDs, PDK node/platform/version, mode and KPI count load from
the SQLite database. Select two snapshot rows and choose **Compare selected
snapshots** to open historical comparison. Different node/platform conditions
continue to receive the existing comparison warning.

### SQLite schema migration

Existing v1/v2 databases upgrade additively to schema v3 during the next
import. A backup file with suffix `.backup-<UTC timestamp>` is created first
for populated older databases. Previous snapshots are not removed. Snapshot
deletion and reset also make backups. Test restoring one backup and `Check DB`
before using this feature on production project storage.

## v1.2.0: leakage units and fixed cell dependencies

- Idoff, Isoff, Igoff, Iboff, Igon and Leakage_Worst use pA in display reports (scale 1e12 A-to-pA). Raw `value_si` and database `unit_si` remain A. Existing display CSVs need regeneration; no DB migration is needed.
- ALL and Margin scopes include Fixed Iread (`snmr_iread`, magnitude; `snmr_iread_mot` before v1.2.14) and Fixed Istby (`isb`, existing signed convention), using the normal dependency corners and temperature/VOP points. The existing Global/Local/Grand Iread sigma jobs are unchanged.
- New fixed jobs use the existing `snmr_iread.in.tpl` and `isb.in.tpl`; identical completed inputs are eligible for existing fingerprint-based reuse. Device, Special, Corner Spec scopes retain their previous jobs.
- Run `python sram_compare.py all --config /path/to/node.yaml --scope margin` to fill new missing conditions and regenerate reports. For units only, `parse-report` uses existing results without simulation. Missing new fixed runs cannot be recovered from MC sigma or fabricated. GUI files and templates are unchanged.

## v1.2.1 — CSV compatibility and LSF tracking

- All generated report CSVs and GUI/CLI CSV exports share the pandas serializer. `index=False`, explicit LF record terminators (`lineterminator="\n"`), UTF-8 BOM on ordinary CSVs, and `newline=""` on the output stream prevent CRLF-related extra blank rows in downstream tools. Column order, previous string representation of numeric values (including NaN), and blank fields are preserved. Actual embedded newlines in quoted text remain part of that field.
- `raw_measures.csv.gz` retains gzip, its original UTF-8 encoding without BOM, and writes bounded 1,000-row pandas batches with one header.
- Install pandas >= 1.5 if it is not available in the Python environment.
- To regenerate existing reports, run `python sram_compare.py parse-report --scope all` (select the corresponding profile/scope). This does not submit simulation jobs. Existing archive behavior is retained. CSV byte hashes will change when CRLF is replaced by LF, so a regenerated `kpi_results.csv` may import as a distinct snapshot in the existing byte-hash-based SQLite history. There is no database schema change.
- The LSF monitor now tracks only SUBMITTED jobs, including reattached pending jobs. Historical IDs in COMPLETED records are preserved for provenance but not queried again. This does not change timeout handling for genuinely pending IDs that cannot be found.
- No changes to YAML, SPICE decks, simulation formulas or job generation. Real PrimeSim/LSF and corporate downstream-tool verification remain outstanding.

### v1.2.2: Troubleshooting empty ALL reports
Run `python sram_compare.py parse-report --scope all --config config/<your_profile>.yaml` from the original workspace. This performs no new simulation. A profile or working-directory mismatch can make all measurement files invisible. Inspect `results/<profile>/all/diagnostics/parse_index.csv`: `run_dir_exists`, `resolved_source_dir`, `run_state`, `source_file_count`, `status`, `parsed_measures`, `missing_expected`, `finite_kpi_count`, and `kpi_status`. Use `diagnose-parse --scope all` for a fresh uncached parse diagnosis. `reports/kpi_summary.csv` can contain template rows even when no KPI exists. `review/trend_alerts.csv` may legitimately have only headers if no alerts are found. `review/model_gap_ranking.csv` may be empty in single-model mode. When no finite KPI exists, collection now stops after writing the diagnostic index and preserves previous KPI/report CSVs. Partial results remain publishable with a warning. Previously overwritten reports are not automatically recovered; look in `_archive/`.


## v1.2.3 update — Fixed Corner variation mapping

Fixed Corner jobs (`mc_enabled=False`) now select process-variation switches by corner:

| Fixed Corner group | `mc_global` | `fet_dop_mm` | `fet_geo_mm` |
|---|---:|---:|---:|
| FFG, SSG, SFG, FSG | 1 | 0 | 0 |
| Other functional corners (TT, FF, SS, FS, SF, FFPG, SSPG, etc.) | 0 | 1 | 1 |

Monte Carlo jobs (`mc_enabled=True`) remain controlled by the existing YAML `variation` settings. Local/Global/Grand behavior is unchanged.
