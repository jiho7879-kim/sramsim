"""Read-only, thread-safe IO helpers for GUI workers.

This module has no Qt dependency.  All slow directory reads, job generation,
status JSON scanning and report CSV previews run outside the GUI thread.
"""
from __future__ import annotations

import csv
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any


def scan_job_status(profile_path: str, workspace: str, resources: str,
                    scope: str, row_limit: int = 500,
                    state_filter: str = "ALL", search: str = "",
                    live_lsf: bool = False) -> dict[str, Any]:
    """Collect all status totals, but only transfer filtered/limited rows to Qt.

    Filesystem status reads run in a worker, not the main GUI thread.
    """
    from sram_comparison.config import load_config, configured_model_keys
    from sram_comparison.job_generator import generate_jobs
    from sram_comparison.pdk_metadata import model_pdk

    cfg = load_config(profile_path, workspace_root=workspace, resource_root=resources)
    jobs = generate_jobs(cfg, scope=scope)
    run_ids = {job.run_id for job in jobs}
    runs = Path(workspace) / "runs" / cfg["_profile_id"]
    states: dict[str, str] = {}
    submitted_ids: dict[str, list[str]] = {}
    lsf_warning = ''
    if runs.is_dir():
        with os.scandir(runs) as entries:
            for entry in entries:
                if entry.name not in run_ids or not entry.is_dir(follow_symlinks=False):
                    continue
                try:
                    with open(os.path.join(entry.path, "run_status.json"), encoding="utf-8") as fh:
                        value = json.load(fh)
                    state = str(value.get("state", "NOT RUN")).upper()
                    states[entry.name] = state
                    if state == "SUBMITTED":
                        submitted_ids[entry.name] = [str(v) for v in value.get("job_ids", [])]
                except FileNotFoundError:
                    continue
                except (OSError, json.JSONDecodeError, TypeError, AttributeError):
                    states[entry.name] = "STATUS ERROR"
    # Optional one-shot live LSF lookup. Never poll bjobs separately per job.
    # A 12s timeout bounds a slow scheduler call; all work happens off the UI thread.
    if live_lsf and submitted_ids:
        import subprocess
        import getpass
        scfg = cfg.get('scheduler', {})
        try:
            proc = subprocess.run([
                str(scfg.get('bjobs_executable','bjobs')), '-a', '-u',
                str(scfg.get('user') or getpass.getuser()), '-q',
                str(scfg.get('queue','pss_short')), '-noheader', '-o', 'jobid stat',
            ],capture_output=True,text=True,timeout=12)
            if proc.returncode and not proc.stdout.strip():
                lsf_warning = proc.stderr.strip()[-300:] or 'bjobs returned nonzero'
            live_states: dict[str, set[str]] = {}
            for line in proc.stdout.splitlines():
                tokens = line.split()
                if len(tokens)>=2:
                    live_states.setdefault(tokens[0].split('[',1)[0],set()).add(tokens[1].upper())
            priority = ('EXIT','ZOMBI','RUN','PEND','PSUSP','USUSP','SSUSP','DONE')
            for rid, ids in submitted_ids.items():
                combined = set().union(*(live_states.get(jid,set()) for jid in ids))
                for state in priority:
                    if state in combined:
                        states[rid] = state
                        break
        except (OSError, subprocess.TimeoutExpired) as exc:
            lsf_warning = f'Live LSF lookup unavailable: {exc}'
    counts = Counter(states.values())
    counts["NOT RUN"] += len(jobs) - len(states)
    if not counts["NOT RUN"]:
        del counts["NOT RUN"]
    rows = []
    matched = 0
    needle = search.strip().casefold()
    for job in jobs:
        state = states.get(job.run_id, "NOT RUN")
        if state_filter != "ALL" and state != state_filter:
            continue
        if needle and needle not in " ".join((job.run_id, job.model_key,
                          job.cell, job.deck, job.corner, job.variation,
                          job.pdk_version, state)).casefold():
            continue
        matched += 1
        if len(rows) >= row_limit:
            continue
        rows.append((job.run_id, job.model_key, job.cell, job.deck,
                     job.purpose, job.corner, job.variation,
                     f"{job.temp:g}°C / {job.vop:g}V",
                     job.pdk_node, job.pdk_platform, job.pdk_version, state))
    metadata = {key: model_pdk(cfg, key) for key in configured_model_keys(cfg)}
    return {"total": len(jobs), "matched": matched, "counts": dict(counts),
            "rows": rows, "row_limit": row_limit, "profile_id": cfg["_profile_id"],
            "model_metadata": metadata, "lsf_warning": lsf_warning}


def find_reports(profile_path: str, workspace: str, resources: str) -> dict[str, Any]:
    from sram_comparison.config import load_config

    cfg = load_config(profile_path, workspace_root=workspace, resource_root=resources)
    root = Path(workspace) / "results" / cfg["_profile_id"]
    # results/<profile>/<mode>/kpi_results.csv and <mode>/{reports,review,diagnostics}/*.csv
    files = sorted(root.glob("*/*.csv")) + sorted(
        p for p in root.glob("*/*/*.csv") if p.parent.name in {"reports", "review", "diagnostics"})
    files += sorted(root.glob("*.csv")) + sorted(root.glob("modes/*/*.csv"))  # legacy layout
    return {"root": str(root), "files": [(p.relative_to(root).as_posix(), str(p)) for p in files]}


def preview_csv(filename: str, row_limit: int = 250) -> dict[str, Any]:
    with open(filename, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        rows = [tuple(row) for _, row in zip(range(row_limit), reader)]
    return {"file": filename, "headers": header, "rows": rows,
            "row_limit": row_limit}


def save_yaml_profile(filename: str, workspace: str, resources: str,
                      content: str) -> str:
    """Validate and atomically save a Node profile off the GUI thread."""
    import shutil
    import tempfile
    from sram_comparison.config import load_config

    target = Path(filename)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(target.parent),
                                         prefix=f".{target.name}.", suffix=".tmp",
                                         delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        load_config(temporary, workspace_root=workspace, resource_root=resources)
        if target.exists():
            shutil.copy2(target, target.with_suffix(target.suffix + ".bak"))
        os.replace(temporary, target)
        return str(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def preflight_command(profile_path: str, workspace: str, resources: str, command: str,
                      scope: str = "all") -> dict[str, Any]:
    """Validate YAML and optional run readiness outside the Qt event loop.

    Reading a PDK library from a network filesystem can be slow.  This worker
    must run in QThreadPool, and never accesses a Qt widget.
    """
    from sram_comparison.config import load_config, unconfigured_fields

    cfg = load_config(profile_path, workspace_root=workspace, resource_root=resources)
    issues = unconfigured_fields(cfg) if command in ("run", "all", "resume", "run-ids") else []
    result: dict[str, Any] = {"issues": issues, "profile_id": cfg["_profile_id"]}
    if command in ("run", "all", "resume") and not issues:
        # Counts for the "submit only missing / rerun all" question.
        from sram_comparison.pipeline import rerun_summary
        from sram_comparison.runner import rerun_overview
        try:
            result["rerun"] = rerun_summary(cfg, scope)
            result["rerun_text"] = rerun_overview(result["rerun"])
        except RuntimeError as exc:
            result["rerun_error"] = str(exc)
    return result


def update_model_mapping(raw: dict[str, Any], edits: dict[str, dict[str, str]]) -> dict[str, Any]:
    """Apply editable baseline/target model *keys* and properties to YAML data.

    Kept Qt-independent so arbitrary key renaming and preservation of unrelated
    models can be regression-tested without a display server.
    """
    import re
    from copy import deepcopy
    from sram_comparison.config import DEFAULTS

    previous = {**DEFAULTS.get("comparison", {}), **(raw.get("comparison") or {})}
    original_models = raw.get("models", {})
    if not isinstance(original_models, dict):
        raise ValueError("models must be a mapping")
    new_keys: dict[str, str] = {}
    for role in ("baseline", "target"):
        key = str(edits.get(role, {}).get("key") or "").strip()
        if role == "baseline" and not key:
            raise ValueError("Baseline model key cannot be blank")
        if key and not re.fullmatch(r"[A-Za-z0-9_.-]+", key):
            raise ValueError(f"{role} model key must contain only letters, digits, _, . or -")
        new_keys[role] = key
    if new_keys["target"] and new_keys["target"] == new_keys["baseline"]:
        raise ValueError("Baseline and target model keys must differ")

    models = deepcopy(original_models)
    for role in ("baseline", "target"):
        key = new_keys[role]
        if not key:
            continue
        old_key = str(previous.get(role) or "")
        source = original_models.get(key if key in original_models else old_key, {})
        model = deepcopy(source) if isinstance(source, dict) else {}
        model["name"] = str(edits[role].get("name") or "").strip() or key
        model["spice_lib"] = str(edits[role].get("spice_lib") or "").strip()
        models[key] = model
    for old_key in (str(previous.get(role) or "") for role in ("baseline", "target")):
        if old_key and old_key not in new_keys.values():
            models.pop(old_key, None)
    result = deepcopy(raw)
    result["models"] = models
    result["comparison"] = {**result.get("comparison", {}), **new_keys}
    return result


def inspect_job(workspace: str, profile_id: str, run_id: str) -> dict[str, Any]:
    """Bounded read of metadata/status/deck/log for a single selected job.

    A run_id comes from the generated job table; ensure path cannot escape runs/.
    """
    import re
    if not re.fullmatch(r"[A-Za-z0-9_.-]+(?:__[A-Za-z0-9_.-]+)*", run_id):
        raise ValueError("Invalid run id")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", profile_id):
        raise ValueError("Invalid profile id")
    base = Path(workspace) / 'runs' / profile_id / run_id
    data: dict[str, Any] = {'run_id': run_id, 'directory': str(base), 'details': ''}
    chunks = []
    for name in ('run_status.json', 'run_metadata.json', 'run.in', 'out.lis'):
        path = base / name
        if not path.is_file():
            continue
        try:
            size = path.stat().st_size
            if name == 'run_status.json':
                # Parse complete JSON first: a status with long stderr can be
                # larger than 16 KiB, and truncation makes it invalid JSON.
                if size > 4 * 1024 * 1024:
                    raise ValueError('run_status.json exceeds 4 MiB safety limit')
                full = path.read_text(encoding='utf-8')
                status = json.loads(full)
                data['state'] = str(status.get('state', ''))
                data['job_ids'] = list(status.get('job_ids', []))
                # Keep GUI text bounded, but preserve the keys needed for LSF.
                short = dict(status)
                for key in ('stdout','stderr'):
                    if isinstance(short.get(key),str):
                        short[key] = short[key][-6000:]
                content = json.dumps(short, indent=2, ensure_ascii=False)
            else:
                with path.open('rb') as stream:
                    if name == 'out.lis' and size > 16_000:
                        stream.seek(-16_000, 2)
                    content = stream.read(16_000).decode('utf-8', errors='replace')
            chunks.append(f'===== {name} =====\n{content}')
        except (OSError, ValueError, TypeError) as exc:
            chunks.append(f'===== {name}: {exc} =====')
    data['details'] = '\n\n'.join(chunks) or 'No run files found.'
    return data


def query_lsf_job(bjobs_executable: str, job_ids: list[str]) -> dict[str, Any]:
    """Explicit, bounded bjobs lookup outside the GUI thread. No shell."""
    import re
    import subprocess
    clean = [str(x) for x in job_ids if re.fullmatch(r'\d+', str(x))][:50]
    if not clean:
        return {'stdout': 'No tracked LSF job ID', 'stderr': '', 'returncode': 0}
    proc = subprocess.run([bjobs_executable, '-a', '-noheader', '-o', 'jobid stat queue', *clean],
                          capture_output=True, text=True, timeout=20)
    return {'stdout': proc.stdout[-16000:], 'stderr': proc.stderr[-4000:],
            'returncode': proc.returncode}


def import_history(csv_file: str, profile: str, config_file: str,
                   db_file: str) -> dict[str, Any]:
    from sram_comparison.history_db import import_kpi_csv
    return import_kpi_csv(db_file, csv_file, profile, config_file)


def browse_history(db_file: str) -> dict[str, Any]:
    from sram_comparison.history_db import list_imports
    return {'imports': list_imports(db_file)}


def compare_history(db_file: str, baseline: int, target: int,
                    item: str = '') -> dict[str, Any]:
    from sram_comparison.history_db import compare_imports
    return {'rows': compare_imports(db_file, baseline, target, item=item)}


def preview_job_matrix(profile_path: str, workspace: str, resources: str,
                       scope: str, filters: dict[str, str], row_limit: int = 250) -> dict[str, Any]:
    """Preview exact generated Jobs (not estimated combinatorial job counts)."""
    from sram_comparison.config import load_config
    from sram_comparison.job_generator import generate_jobs
    cfg = load_config(profile_path, workspace_root=workspace, resource_root=resources)
    jobs = generate_jobs(cfg, scope=scope)
    def choices(key: str) -> set[str]:
        return {v.strip().lower() for v in filters.get(key, '').split(',') if v.strip()}
    fields = {key: choices(key) for key in ('cell','model_key','corner','deck','variation')}
    def match(job) -> bool:
        for key, selected in fields.items():
            if selected and str(getattr(job,key)).lower() not in selected:
                return False
        for key in ('temp','vop'):
            selected = filters.get(key, '').strip()
            if selected:
                try:
                    targets = [float(x.strip()) for x in selected.split(',') if x.strip()]
                except ValueError as exc:
                    raise ValueError(f'{key}: comma-separated numeric values required') from exc
                if not any(abs(float(getattr(job,key))-v) < 1e-9 for v in targets):
                    return False
        return True
    selected = [j for j in jobs if match(j)]
    from collections import Counter
    from sram_comparison.matrix_planner import estimate_matrix
    from pathlib import Path
    cost = estimate_matrix(selected, Path(workspace)/'runs'/cfg['_profile_id'],
                           reuse=bool(cfg.get('reuse',{}).get('enabled',True)))
    import hashlib
    # The preview is tied to the exact bytes of the chosen YAML profile.
    config_sha256 = hashlib.sha256(Path(profile_path).read_bytes()).hexdigest()
    return {'config_sha256': config_sha256,'cost':cost,'total':len(jobs),'selected':len(selected),
            'by_deck':dict(Counter(j.deck for j in selected)),
            'run_ids':[j.run_id for j in selected],
            'rows':[(j.run_id,j.model_key,j.cell,j.deck,j.corner,j.variation,
                     f'{j.temp:g}',f'{j.vop:g}',j.purpose, cost['status_by_run'][j.run_id]) for j in selected[:row_limit]]}


def save_selection_manifest(workspace: str, run_ids: list[str]) -> str:
    """Write a content-addressed selection file, safe for child CLI to consume."""
    import hashlib
    import re
    if not run_ids:
        raise ValueError('No jobs selected')
    if len(set(run_ids)) != len(run_ids):
        raise ValueError('Duplicated run IDs')
    for rid in run_ids:
        if not re.fullmatch(r'[A-Za-z0-9_.-]+(?:__[A-Za-z0-9_.-]+)*', rid):
            raise ValueError('Unsafe run ID in selection')
    content = '\n'.join(run_ids) + '\n'
    digest = hashlib.sha256(content.encode()).hexdigest()[:16]
    out = Path(workspace) / 'sram_selections'
    out.mkdir(parents=True, exist_ok=True)
    path = out / f'selected_{digest}.txt'
    if not path.is_file():
        path.write_text(content, encoding='utf-8')
    return str(path)


def scan_pdk_registry(profile_path: str, workspace: str, resources: str) -> dict[str, Any]:
    """Read model library headers only; no full library hashing or edits."""
    from sram_comparison.config import load_config, configured_model_keys
    cfg = load_config(profile_path, workspace_root=workspace, resource_root=resources)
    keys = configured_model_keys(cfg)
    rows = []
    for key in keys:
        model = cfg['models'][key]
        rows.append((key, str(model.get('name',key)),
                   'Baseline' if key == cfg['comparison']['baseline'] else 'Target',
                   str(model.get('pdk_node','')),str(model.get('pdk_platform','')),
                   str(model.get('pdk_version','')),str(model.get('pdk_status','')),
                   str(model.get('spice_lib',''))))
    return {'rows':rows, 'count':len(rows)}


def browse_pdk_history(db_file: str) -> dict[str, Any]:
    from sram_comparison.history_db import list_pdk_revisions
    return {'rows':list_pdk_revisions(db_file)}


def inspect_database(db_file: str) -> dict[str, Any]:
    from sram_comparison.history_db import check_database
    return check_database(db_file)


def detailed_version_comparison(db_file: str, baseline: int, target: int,
                                item: str = '', model_key: str = '') -> dict[str, Any]:
    from sram_comparison.history_db import compare_revisions
    return compare_revisions(db_file,baseline,target,item=item,model_key=model_key)


def export_version_diff(filename: str, rows: list[dict[str, Any]]) -> int:
    from sram_comparison.utils import write_csv
    fields=['model_key','cell','item','device','category','statistic','purpose',
        'corner','temp','vop','baseline_node','target_node','baseline_version',
        'target_version','baseline','target','unit','gap_type','gap',
        'relative_change_pct','symmetric_difference_pct','flag']
    write_csv(Path(filename), fields, rows)
    return len(rows)


def dashboard_snapshot(profile_path: str, workspace: str, resources: str,
                       scope: str) -> dict[str, Any]:
    from sram_comparison.config import load_config
    from sram_comparison.dashboard import summarize_kpi_csv
    cfg=load_config(profile_path,workspace_root=workspace,resource_root=resources)
    root=Path(workspace)/'results'/cfg['_profile_id']/scope
    status=scan_job_status(profile_path,workspace,resources,scope,row_limit=0)
    kpi=summarize_kpi_csv(root/'kpi_results.csv',
          str(cfg['comparison']['baseline']),str(cfg['comparison'].get('target') or ''))
    return {'profile_id':cfg['_profile_id'],'scope':scope,'jobs':status,
            'kpi':kpi,'models':{k:{'node':v.get('pdk_node',''),
                                     'platform':v.get('pdk_platform',''),
                                     'version':v.get('pdk_version','')}
                          for k,v in cfg.get('models',{}).items() if isinstance(v,dict)}}


def export_dashboard(filename: str, snapshot: dict[str, Any]) -> str:
    """Write an explicit, bounded JSON snapshot, excluding raw paths and secrets."""
    safe={'profile_id':snapshot['profile_id'],'scope':snapshot['scope'],
          'job_total':snapshot['jobs']['total'],'job_counts':snapshot['jobs']['counts'],
          'kpi':snapshot['kpi'],'models':snapshot['models']}
    path=Path(filename)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(safe,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf-8')
    return str(path)


def find_kpi_import_sources(workspace: str) -> dict[str, Any]:
    from sram_comparison.result_sources import discover_kpi_sources
    return {'sources':discover_kpi_sources(workspace)}


def import_existing_source(workspace: str, csv_path: str, db_file: str,
                           config_file: str = '', current_profile: str = '') -> dict[str, Any]:
    from sram_comparison.result_sources import ensure_discovered_source
    from sram_comparison.history_db import import_kpi_csv
    row = ensure_discovered_source(workspace,csv_path)
    # The selected YAML may belong to a different profile. Do not assign its
    # config fingerprint to imported historical data from another profile.
    config = Path(config_file) if config_file else None
    if config is not None and (current_profile or config.stem) != row['profile_id']:
        config = None
    result = import_kpi_csv(db_file,row['path'],row['profile_id'],config)
    result.update({'scope':row['scope'],'source':row['path']})
    return result


def preview_history_snapshot(db_file: str, import_id: int) -> dict[str, Any]:
    from sram_comparison.history_db import preview_import
    return preview_import(db_file,import_id)


def remove_history_snapshot(db_file: str, import_id: int, workspace: str,
                            password: str, expected_digest: str) -> dict[str, Any]:
    from sram_comparison.history_db import delete_snapshot
    return delete_snapshot(db_file,import_id,workspace=workspace,
                           password=password,expected_sha256=expected_digest)


def initialize_admin_password(workspace: str, password: str) -> str:
    from sram_comparison.admin_security import configure_password
    return str(configure_password(workspace,password))


def check_admin_password(workspace: str, password: str) -> bool:
    from sram_comparison.admin_security import verify_password
    return verify_password(workspace,password)


def clear_history_database(db_file: str, workspace: str,
                           password: str, confirmation: str) -> dict[str, Any]:
    from sram_comparison.history_db import reset_database
    return reset_database(db_file,workspace=workspace,password=password,confirmation=confirmation)


def pdk_model_lineage(db_file: str, model_key: str) -> dict[str, Any]:
    from sram_comparison.history_db import pdk_lineage
    return {'rows':pdk_lineage(db_file,model_key)}


def import_many_sources(workspace: str, selected_files: list[str], db_file: str,
                        config_file: str = '', current_profile: str = '') -> dict[str, Any]:
    completed=[]
    # Fail closed on a missing or moved source; never import a guessed pathname.
    for csv_path in selected_files:
        completed.append(import_existing_source(workspace,csv_path,db_file,config_file,current_profile))
    return {'results':completed}
