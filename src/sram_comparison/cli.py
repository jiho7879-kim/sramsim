from __future__ import annotations

import argparse
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Callable

import yaml

from .config import load_config, unconfigured_fields
from .job_generator import (JOB_SCOPES, all_job_scopes, generate_jobs, normalize_job_scope,
                            split_job_scope, with_grand_median)
from .pipeline import build, collect, diagnose_parse, plan, precheck, report, rerun_summary, results_root, run
from .runner import JobsFailedError, rerun_overview


_MARKER = ".sram_compare_selected"


def _resource_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _workspace_root() -> Path:
    return Path.cwd().resolve()


def _workspace_config_dir() -> Path:
    return _workspace_root() / "config"


def _bundle_config_dir() -> Path:
    return _resource_root() / "config"


def _yaml_files(folder: Path) -> list[Path]:
    if not folder.exists():
        return []
    return sorted({*folder.glob("*.yaml"), *folder.glob("*.yml")})


def _profile_meta(path: Path) -> tuple[str, str]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        raw = {}
    profile = raw.get("profile", {}) if isinstance(raw, dict) else {}
    name = str(profile.get("name") or path.name)
    desc = str(profile.get("description") or "")
    return name, desc


def _discover_profiles() -> list[tuple[str, Path]]:
    items: list[tuple[str, Path]] = []
    for p in _yaml_files(_workspace_config_dir()):
        items.append(("workspace", p.resolve()))
    for p in _yaml_files(_bundle_config_dir()):
        items.append(("bundle", p.resolve()))
    return items


def _match_profile(items: list[tuple[str, Path]], requested: str) -> tuple[str, Path] | None:
    q = requested.strip().lower()
    for kind, path in items:
        name, _ = _profile_meta(path)
        candidates = {path.name.lower(), path.stem.lower(), name.lower(), f"{kind}:{path.name}".lower()}
        if q in candidates:
            return kind, path
    return None


def _choose_profile(
    items: list[tuple[str, Path]],
    *,
    requested: str | None = None,
    input_fn: Callable[[str], str] = input,
) -> tuple[str, Path]:
    if not items:
        raise FileNotFoundError("No YAML profiles found in ./config or the bundled config/ directory.")
    if requested:
        match = _match_profile(items, requested)
        if not match:
            choices = ", ".join(p.name for _, p in items)
            raise ValueError(f"Unknown profile '{requested}'. Available: {choices}")
        return match
    if len(items) == 1:
        return items[0]
    if not sys.stdin.isatty():
        choices = "\n".join(f"  - {kind}:{p.name}" for kind, p in items)
        raise RuntimeError(
            "Multiple YAML profiles are available but interactive input is unavailable. "
            "Use --profile <name> or --config <path>.\n" + choices
        )
    print("Available SRAM comparison YAML profiles:")
    for i, (kind, path) in enumerate(items, 1):
        name, desc = _profile_meta(path)
        suffix = f" - {desc}" if desc else ""
        print(f"  {i:2d}. [{kind}] {path.name} :: {name}{suffix}")
    while True:
        raw = input_fn(f"Select profile [1-{len(items)}]: ").strip()
        try:
            idx = int(raw)
        except ValueError:
            idx = 0
        if 1 <= idx <= len(items):
            return items[idx - 1]
        print("Invalid selection.")


def _destination_name(source: Path) -> str:
    name = source.name
    if name.endswith(".example.yaml"):
        return name.removesuffix(".example.yaml") + ".yaml"
    if name.endswith(".example.yml"):
        return name.removesuffix(".example.yml") + ".yml"
    return name


def _write_marker(config_path: Path) -> None:
    marker = _workspace_root() / _MARKER
    try:
        text = str(config_path.resolve().relative_to(_workspace_root()))
    except ValueError:
        text = str(config_path.resolve())
    marker.write_text(text + "\n", encoding="utf-8")


def _read_marker() -> Path | None:
    marker = _workspace_root() / _MARKER
    if not marker.exists():
        return None
    raw = marker.read_text(encoding="utf-8").strip()
    if not raw:
        return None
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = _workspace_root() / p
    p = p.resolve()
    return p if p.exists() else None


def _materialize_profile(kind: str, source: Path, *, force: bool = False) -> Path:
    if kind == "workspace":
        _write_marker(source)
        return source
    dst_dir = _workspace_config_dir()
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / _destination_name(source)
    if not dst.exists() or force:
        shutil.copy2(source, dst)
        print(f"Initialized config: {dst}")
    else:
        print(f"Using existing workspace config: {dst}")
    _write_marker(dst)
    return dst.resolve()


def select_profile(*, requested: str | None = None, force: bool = False) -> Path:
    kind, source = _choose_profile(_discover_profiles(), requested=requested)
    config_path = _materialize_profile(kind, source, force=force)
    print(f"Selected config: {config_path}")
    return config_path


def resolve_config(*, explicit: str | None, profile: str | None, auto_init: bool = True) -> tuple[Path, bool]:
    """Return (config_path, was_initialized_or_selected_now)."""
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_absolute():
            p = _workspace_root() / p
        p = p.resolve()
        if not p.exists():
            raise FileNotFoundError(f"Config does not exist: {p}")
        _write_marker(p)
        return p, False
    if profile:
        return select_profile(requested=profile), True
    marked = _read_marker()
    if marked:
        return marked, False
    workspace_profiles = [("workspace", p.resolve()) for p in _yaml_files(_workspace_config_dir())]
    if workspace_profiles:
        kind, source = _choose_profile(workspace_profiles)
        p = _materialize_profile(kind, source)
        return p, True
    if not auto_init:
        raise FileNotFoundError("No selected config. Run 'init' or 'select'.")
    p = select_profile()
    return p, True


def _print_profiles() -> None:
    items = _discover_profiles()
    if not items:
        print("No YAML profiles found.")
        return
    selected = _read_marker()
    for kind, path in items:
        name, desc = _profile_meta(path)
        flag = " *selected" if selected and path.resolve() == selected.resolve() else ""
        suffix = f" - {desc}" if desc else ""
        print(f"[{kind}] {path.name} :: {name}{suffix}{flag}")


def _load_selected_config(path: Path) -> dict:
    cfg = load_config(path, workspace_root=_workspace_root(), resource_root=_resource_root())
    print(f"Config profile : {path}")
    print(f"Output profile : {cfg['_profile_id']}")
    print(f"Runs           : {_workspace_root() / 'runs' / cfg['_profile_id']}")
    print(f"Results        : {_workspace_root() / 'results' / cfg['_profile_id']}")
    return cfg


_SCOPE_LABELS = {
    "all": "All (전체)",
    "device": "Device/TR (Vt/Id/Ioff dependency)",
    "margin": "Margin (SNMR/BWRM/Iread/Istby)",
    "special": "Special/Summary (Iread/ISB/Retention/VTMM/low-V margin)",
    "corner_spec": "Corner Spec (25C, all spec corners)",
    "corner_spec_full_temp": "Corner Spec Full Temp (-40/25/125/150C)",
}


def _scope_label(scope: str) -> str:
    base, grand_median = split_job_scope(scope)
    label = _SCOPE_LABELS[base]
    return f"{label} + Grand median (non-TT Fixed = Grand MC median)" if grand_median else label


def _choose_scope(*, input_fn: Callable[[str], str] = input, default: str = "all",
                  grand_median_only: bool = False) -> str:
    scopes = [with_grand_median(s) for s in JOB_SCOPES] if grand_median_only else list(all_job_scopes())
    default = normalize_job_scope(default)
    if default not in scopes:
        default = scopes[0]
    print("Execution scope:")
    for idx, scope in enumerate(scopes, 1):
        flag = " [default]" if scope == default else ""
        print(f"  {idx:2d}. {_scope_label(scope)}{flag}")
    while True:
        raw = input_fn(f"Select scope [1-{len(scopes)}] (Enter={_scope_label(default)}): ").strip()
        if not raw:
            return default
        try:
            idx = int(raw)
        except ValueError:
            idx = 0
        if 1 <= idx <= len(scopes):
            return scopes[idx - 1]
        print("Invalid selection.")


def _confirm(prompt: str, *, input_fn: Callable[[str], str] = input, default_yes: bool = True) -> bool:
    suffix = "[Y/n]" if default_yes else "[y/N]"
    while True:
        raw = input_fn(f"{prompt} {suffix}: ").strip().lower()
        if not raw:
            return default_yes
        if raw in {"y", "yes"}:
            return True
        if raw in {"n", "no"}:
            return False
        print("Please enter y or n.")


def _choose_rerun(cfg: dict, scope: str, *, prompt: str,
                  input_fn: Callable[[str], str] = input) -> bool | None:
    """Ask how to run this scope. Returns the force flag, or None to cancel.

    Without earlier results or running jobs this is the plain yes/no question.
    """
    s = rerun_summary(cfg, scope)
    if not s["done"] and not s["running"]:
        return False if _confirm(prompt, input_fn=input_fn) else None
    print("\n" + rerun_overview(s))
    print(f"  1. 결과 있는 것은 skip하고 없는 것만 제출 ({s['submit']}개) [default]")
    print("  2. 전부 다시 실행")
    print("  3. 취소")
    if s["running"]:
        print("  (실행 중인 job은 다시 제출하지 않고 끝날 때까지 기다립니다)")
    while True:
        raw = input_fn("Select [1-3] (Enter=1): ").strip()
        if raw in {"", "1"}:
            return False
        if raw == "2":
            return True
        if raw == "3":
            return None
        print("Invalid selection.")


def _print_job_summary(cfg: dict, scope: str) -> int:
    scope = normalize_job_scope(scope)
    jobs = generate_jobs(cfg, scope=scope)
    c = Counter((j.deck, j.mc_enabled) for j in jobs)
    print(f"Scope          : {_scope_label(scope)}")
    print(f"Total jobs     : {len(jobs)}")
    for (deck, mc), n in sorted(c.items()):
        print(f"  {deck:12s} {'MC' if mc else 'fixed':5s}: {n}")
    print(f"Mode results   : {results_root(cfg, scope)}")
    return len(jobs)


def _check_runnable(cfg: dict) -> bool:
    issues = unconfigured_fields(cfg)
    if not issues:
        return True
    print("PrimeSim was NOT started because the selected YAML still contains example values:")
    for x in issues:
        print(f"  - {x}")
    print("Edit the YAML, then run the same .py again. The selection is remembered.")
    return False


def _execute(cfg: dict, command: str, *, scope: str = "all", force: bool = False) -> None:
    scope = normalize_job_scope(scope)
    if command in {"run", "resume", "all"} and not _check_runnable(cfg):
        return

    if command == "plan":
        jobs = plan(cfg, scope=scope)
        c = Counter((j.deck, j.mc_enabled) for j in jobs)
        print(f"Total jobs: {len(jobs)}")
        for (deck, mc), n in sorted(c.items()):
            print(f"  {deck:12s} {'MC' if mc else 'fixed':5s}: {n}")
        print(f"Plan written under: {results_root(cfg, scope)}")
    elif command == "build":
        jobs = build(cfg, scope=scope)
        print(f"Built {len(jobs)} run directories")
    elif command == "run":
        run(cfg, force=force, scope=scope)
    elif command in {"collect", "parse"}:
        recs = collect(cfg, scope=scope)
        print(f"Parsed/collected {len(recs)} KPI records under: {results_root(cfg, scope)}")
    elif command in {"report", "parse-report"}:
        recs = report(cfg, scope=scope)
        print(f"Parsed and reported {len(recs)} KPI records under: {results_root(cfg, scope)}")
    elif command == "diagnose-parse":
        out = diagnose_parse(cfg, scope=scope)
        print(f"Parse diagnostics written to: {out}")
    elif command == "precheck":
        result = precheck(cfg, scope=scope)
        print(f"Pre-check ({scope}): {result['pass']} PASS, {result['warn']} WARN, {result['error']} ERROR")
        print(f"Pre-check report written to: {result['report']}")
    elif command in {"resume", "all"}:
        run(cfg, force=force, scope=scope)
        recs = report(cfg, scope=scope)
        verb = "Resumed/completed" if command == "resume" else "Completed"
        print(f"{verb} flow ({scope}) with {len(recs)} KPI records under: {results_root(cfg, scope)}")


def _run_from_menu(cfg: dict, command: str, scope: str, prompt: str,
                   input_fn: Callable[[str], str]) -> None:
    try:
        force = _choose_rerun(cfg, scope, prompt=prompt, input_fn=input_fn)
        if force is not None:
            _execute(cfg, command, scope=scope, force=force)
    except RuntimeError as exc:
        # Killed jobs, LSF not reachable, ...: show it and return to the menu.
        print(f"\n[error] {exc}")


def _interactive_main(*, input_fn: Callable[[str], str] = input) -> None:
    config_path, _ = resolve_config(explicit=None, profile=None, auto_init=True)

    while True:
        print("\n" + "=" * 66)
        print(" SRAM PrimeSim Comparison - Interactive Mode")
        print("=" * 66)
        cfg = _load_selected_config(config_path)
        print("\nChoose an action:")
        print("  1. Full flow - ALL")
        print("  2. Full flow - Device/TR only")
        print("  3. Full flow - Margin (SNMR/BWRM/Iread/Istby) only")
        print("  4. Full flow - Special/Summary only")
        print("  5. Full flow - Corner Spec (25C)")
        print("  6. Full flow - Corner Spec Full Temp (-40/25/125/150C)")
        print("  7. Parse + report existing results")
        print("  8. Resume interrupted/partial run")
        print("  9. Plan/preview jobs only")
        print(" 10. Change YAML profile")
        print(" 11. Diagnose parsing")
        print(" 12. Pre-check configuration/decks")
        print(" 13. Full flow - Grand median (TT fixed; other corners Grand MC median)")
        print("  0. Exit")
        choice = input_fn("Select menu [0-13]: ").strip()

        if choice == "0":
            print("Exit.")
            return
        if choice == "10":
            config_path = select_profile()
            continue
        if choice in {"1", "2", "3", "4", "5", "6", "13"}:
            if choice == "13":
                scope = _choose_scope(input_fn=input_fn, default=with_grand_median("all"), grand_median_only=True)
            else:
                scope = {
                    "1": "all", "2": "device", "3": "margin", "4": "special",
                    "5": "corner_spec", "6": "corner_spec_full_temp",
                }[choice]
            count = _print_job_summary(cfg, scope)
            if count == 0:
                print("No jobs in this scope.")
                continue
            if not _check_runnable(cfg):
                continue
            _run_from_menu(cfg, "all", scope, "Submit/run this scope and then parse/report?", input_fn)
            continue
        if choice == "7":
            scope = _choose_scope(input_fn=input_fn, default="all")
            _print_job_summary(cfg, scope)
            _execute(cfg, "parse-report", scope=scope)
            continue
        if choice == "8":
            scope = _choose_scope(input_fn=input_fn, default="all")
            count = _print_job_summary(cfg, scope)
            if count and _check_runnable(cfg):
                _run_from_menu(cfg, "resume", scope, "Resume this scope?", input_fn)
            continue
        if choice == "9":
            scope = _choose_scope(input_fn=input_fn, default="all")
            _execute(cfg, "plan", scope=scope)
            continue
        if choice == "11":
            scope = _choose_scope(input_fn=input_fn, default="all")
            _execute(cfg, "diagnose-parse", scope=scope)
            continue
        if choice == "12":
            scope = _choose_scope(input_fn=input_fn, default="corner_spec_full_temp")
            _print_job_summary(cfg, scope)
            _execute(cfg, "precheck", scope=scope)
            continue
        print("Invalid selection.")


def main(argv: list[str] | None = None) -> None:
    try:
        _main(argv)
    except JobsFailedError as exc:
        print(f"\n[error] {exc}", flush=True)
        raise SystemExit(1) from None


def _main(argv: list[str] | None = None) -> None:
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Human use: running the .py with no arguments in a terminal opens the menu.
    # Automation/non-TTY use keeps the historical default command (all).
    if not raw_argv and sys.stdin.isatty():
        _interactive_main()
        return

    p = argparse.ArgumentParser(
        description=(
            "SRAM PrimeSim model comparison/extraction. Choose YAML profiles from config/, then create "
            "profile-separated runs/ and results/ under the current working directory."
        )
    )
    p.add_argument(
        "command",
        nargs="?",
        default="all",
        choices=[
            "init", "select", "profiles", "plan", "build", "run", "collect", "parse",
            "report", "parse-report", "diagnose-parse", "precheck", "resume", "all",
            "run-ids", "db-import", "db-list", "db-compare", "db-sources",
        ],
        help="default: all for non-interactive execution",
    )
    p.add_argument("--config", default=None, help="explicit YAML path; bypasses profile selection")
    p.add_argument("--profile", default=None, help="profile filename/stem/name to select without interactive prompt")
    p.add_argument("--scope", default="all", choices=list(all_job_scopes()),
                   help="job subset for plan/build/run/parse/report (default: all); "
                        "<scope>_grand_median = same scope, non-TT fixed jobs as Grand MC median (TT stays fixed)")
    p.add_argument("--grand-median", action="store_true",
                   help="run the selected --scope in grand median mode (same as --scope <scope>_grand_median)")
    p.add_argument("--force", action="store_true", help="overwrite init profile or rerun successful PrimeSim jobs (jobs still running in LSF are not resubmitted)")
    p.add_argument("--run-id", action="append", default=[], help="exact generated run ID for run-ids; repeatable")
    p.add_argument("--run-id-file", default=None, help="newline-separated generated run IDs")
    p.add_argument("--report-after", action="store_true", help="parse and report after selected jobs finish")
    p.add_argument("--database", default=None, help="optional SQLite database path for db-import/db-list")
    p.add_argument("--source-csv", default="", help="db-import an existing KPI CSV under workspace/results/")
    p.add_argument("--all-scopes", action="store_true", help="db-import every discovered profile/mode KPI CSV")
    p.add_argument("--baseline-import", type=int, default=None, help="baseline SQLite import ID")
    p.add_argument("--target-import", type=int, default=None, help="target SQLite import ID")
    p.add_argument("--item", default="", help="optional KPI filter for db-compare")
    p.add_argument("--output-csv", default="", help="export db-compare results as CSV")
    args = p.parse_args(raw_argv)
    if args.grand_median:
        args.scope = with_grand_median(args.scope)

    if args.command == "profiles":
        _print_profiles()
        return
    if args.command in {"init", "select"}:
        if args.config:
            config_path, _ = resolve_config(explicit=args.config, profile=None)
            print(f"Selected config: {config_path}")
        else:
            config_path = select_profile(requested=args.profile, force=args.force)
        if args.command == "init":
            cfg = _load_selected_config(config_path)
            issues = unconfigured_fields(cfg)
            if issues:
                print("Edit the selected YAML before running PrimeSim. Remaining example fields:")
                for x in issues:
                    print(f"  - {x}")
        return

    config_path, _ = resolve_config(explicit=args.config, profile=args.profile, auto_init=True)
    cfg = _load_selected_config(config_path)
    if args.command == "run-ids":
        from .deck_builder import build_all
        from .runner import run_all
        from .pipeline import ensure_workspace, runs_root
        ids = set(args.run_id)
        if args.run_id_file:
            ids.update(x.strip() for x in Path(args.run_id_file).read_text(encoding="utf-8").splitlines() if x.strip())
        if not ids:
            p.error("run-ids requires --run-id or --run-id-file")
        jobs = generate_jobs(cfg, scope=args.scope)
        selected = [j for j in jobs if j.run_id in ids]
        unknown = ids - {j.run_id for j in selected}
        if unknown:
            raise ValueError(f"Unknown job(s) in selected scope: {sorted(unknown)[:8]}")
        if not _check_runnable(cfg):
            raise RuntimeError("Selected Node profile is not runnable")
        ensure_workspace(cfg, args.scope)
        build_all(cfg, selected, runs_root(cfg), Path(cfg["_resource_root"]))
        print(f"[selection] running only {len(selected)} requested job(s)", flush=True)
        run_all(cfg, selected, runs_root(cfg), force=args.force)
        if args.report_after:
            report(cfg, scope=args.scope)
        return
    if args.command in {"db-import", "db-list", "db-compare", "db-sources"}:
        from .history_db import database_path, import_kpi_csv, list_imports
        db = database_path(cfg["_workspace_root"], args.database)
        if args.command == "db-sources":
            from .result_sources import discover_kpi_sources
            for source in discover_kpi_sources(cfg["_workspace_root"]):
                print(source)
        elif args.command == "db-import":
            from .result_sources import discover_kpi_sources, ensure_discovered_source
            workspace = cfg["_workspace_root"]
            if args.all_scopes and args.source_csv:
                p.error("Choose either --all-scopes or --source-csv")
            if args.all_scopes:
                sources = [s for s in discover_kpi_sources(workspace) if s['valid']]
            elif args.source_csv:
                sources = [ensure_discovered_source(workspace,args.source_csv)]
            else:
                source = results_root(cfg, args.scope) / "kpi_results.csv"
                sources = [ensure_discovered_source(workspace,source)]
            if not sources:
                print("No existing KPI CSV files discovered. Use parse-report on existing runs first.")
            for source in sources:
                # Never claim a different profile's config belongs to this snapshot.
                cfg_file = config_path if source['profile_id']==cfg['_profile_id'] else None
                print(import_kpi_csv(db, source['path'], source['profile_id'], cfg_file),
                      'scope=',source['scope'])
        elif args.command == "db-list":
            for entry in list_imports(db):
                print(entry)
        else:
            if args.baseline_import is None or args.target_import is None:
                p.error("db-compare needs --baseline-import and --target-import")
            from .history_db import compare_revisions
            result=compare_revisions(db,args.baseline_import,args.target_import,item=args.item,limit=10000)
            print(f"Matched {result['matching_count']} KPI conditions; {result['warning']}")
            if args.output_csv:
                from .utils import write_csv
                columns=list(result['rows'][0]) if result['rows'] else ['model_key','item','baseline','target']
                write_csv(Path(args.output_csv), columns, result['rows'])
            else:
                for row in result['rows'][:20]: print(row)
        return
    _execute(cfg, args.command, scope=args.scope, force=args.force)
