from __future__ import annotations

import time
import math
from collections import Counter
from pathlib import Path
from typing import Any
from concurrent.futures import ThreadPoolExecutor

from .calculator import (MC_FIRST_REF_SUFFIX, MC_MEDIAN_SUFFIX, add_derived_special, calculate_run_kpis,
                         expected_measures_for_job)
from .deck_builder import build_all
from .job_generator import generate_jobs, normalize_job_scope, split_job_scope, uses_grand_median
from .output_layout import output_path
from .models import KPIRecord, ParsedRun
from .parser import (PARSER_CACHE_VERSION, add_sample_medians, missing_medians, parse_run,
                     parse_source_signature, write_run_raw)
from .report_writer import (write_dependency_reports, write_kpi_csv, write_special_report,
                            write_kpi_summary_report, write_corner_spec_reports)
from .reuse import read_metadata, resolved_result_dir
from .runner import cleanup_existing_completed_runs, run_all, summarize_rerun
from .precheck import run_precheck
from .review_reports import write_review_reports
from .utils import read_json, write_csv, write_json


def workspace_root(cfg: dict[str, Any]) -> Path:
    return Path(cfg["_workspace_root"])


def resource_root(cfg: dict[str, Any]) -> Path:
    return Path(cfg["_resource_root"])


def profile_id(cfg: dict[str, Any]) -> str:
    return str(cfg.get("_profile_id", "default"))


def runs_root(cfg: dict[str, Any]) -> Path:
    return workspace_root(cfg) / "runs" / profile_id(cfg)


def results_root(cfg: dict[str, Any], scope: str | None = None) -> Path:
    """Every mode, including ALL, writes to results/<profile>/<mode>/ (v1.2.7)."""
    base = workspace_root(cfg) / "results" / profile_id(cfg)
    selected_scope = normalize_job_scope(scope or cfg.get("_job_scope", "all"))
    return base / selected_scope


def ensure_workspace(cfg: dict[str, Any], scope: str | None = None) -> Path:
    root = workspace_root(cfg)
    runs_root(cfg).mkdir(parents=True, exist_ok=True)
    results_root(cfg, scope).mkdir(parents=True, exist_ok=True)
    return root


# One timestamp per Python process so all archive copies created by a single
# command land in the same snapshot directory instead of one folder per report.
_ARCHIVE_STAMP: str | None = None


def report_archive_dir(cfg: dict[str, Any], scope: str | None = None) -> Path | None:
    """Snapshot directory for previous report versions, or None when disabled."""
    global _ARCHIVE_STAMP
    if not bool(cfg.get("reports", {}).get("archive_previous", True)):
        return None
    if _ARCHIVE_STAMP is None:
        _ARCHIVE_STAMP = time.strftime("%Y%m%d_%H%M%S")
    return results_root(cfg, scope) / "_archive" / _ARCHIVE_STAMP


def plan(cfg: dict[str, Any], scope: str | None = None) -> list:
    scope = normalize_job_scope(scope or cfg.get("_job_scope", "all"))
    jobs = generate_jobs(cfg, scope=scope)
    ensure_workspace(cfg, scope)
    fields = ["run_id", "model_key", "model_name", "cell", "deck", "purpose", "corner", "variation",
              "temp", "vop", "mc_enabled", "mc_events", "seed", "spice_lib",
              "pdk_node", "pdk_platform", "pdk_version", "pdk_full_version", "pdk_status"]
    write_csv(
        output_path(results_root(cfg, scope), "run_plan"),
        fields,
        (j.to_dict() for j in jobs),
        archive_dir=report_archive_dir(cfg, scope),
    )
    return jobs


def build(cfg: dict[str, Any], scope: str | None = None) -> list:
    scope = normalize_job_scope(scope or cfg.get("_job_scope", "all"))
    jobs = plan(cfg, scope=scope)
    ensure_workspace(cfg, scope)
    build_all(cfg, jobs, runs_root(cfg), resource_root(cfg))
    return jobs


def run(cfg: dict[str, Any], force: bool = False, scope: str | None = None) -> list[dict[str, Any]]:
    scope = normalize_job_scope(scope or cfg.get("_job_scope", "all"))
    jobs = build(cfg, scope=scope)
    return run_all(cfg, jobs, runs_root(cfg), force=force)


def rerun_summary(cfg: dict[str, Any], scope: str | None = None) -> dict[str, int]:
    """Counts of done/running/missing jobs for a scope. Read-only."""
    scope = normalize_job_scope(scope or cfg.get("_job_scope", "all"))
    return summarize_rerun(cfg, generate_jobs(cfg, scope=scope), runs_root(cfg),
                           resource_root(cfg) / "templates")


def collect(cfg: dict[str, Any], scope: str | None = None) -> list[KPIRecord]:
    scope = normalize_job_scope(scope or cfg.get("_job_scope", "all"))
    ensure_workspace(cfg, scope)
    jobs = generate_jobs(cfg, scope=scope)
    grand_median = split_job_scope(scope)[1]
    # Calculator switch: Fixed values from the Grand MC median (not the first sample).
    calc_cfg = dict(cfg, _grand_median=True) if grand_median else cfg
    rr = runs_root(cfg)
    parse_cfg = cfg.get("parsing", {})
    mode = str(parse_cfg.get("mode", "summary"))
    tail_bytes = int(parse_cfg.get("tail_bytes", 2 * 1024 * 1024))
    max_workers = max(1, int(parse_cfg.get("max_workers", 8)))
    write_raw_samples = bool(parse_cfg.get("write_raw_samples", False))
    incremental = bool(parse_cfg.get("incremental", True))
    cache_file = str(parse_cfg.get("cache_file", ".parsed_cache.json"))
    cache_allowed = incremental and mode.lower() not in {"full", "samples", "raw"} and not write_raw_samples

    def load_cached(job, run_dir: Path, signature: list[dict[str, Any]]) -> ParsedRun | None:
        if not cache_allowed:
            return None
        path = run_dir / cache_file
        if not path.exists():
            return None
        try:
            data = read_json(path)
        except Exception:
            return None
        if data.get("parser_cache_version") != PARSER_CACHE_VERSION:
            return None
        if data.get("parse_mode") != mode or int(data.get("tail_bytes", -1)) != tail_bytes:
            return None
        if data.get("source_signature") != signature:
            return None
        parsed = data.get("parsed", {})
        if parsed.get("status") != "PASS":
            return None
        return ParsedRun(
            job=job,
            measures={k: [float(x) for x in v] for k, v in parsed.get("measures", {}).items()},
            statistics={k: {sk: float(sv) for sk, sv in vals.items()} for k, vals in parsed.get("statistics", {}).items()},
            source_files=[str(x) for x in parsed.get("source_files", [])],
            status=str(parsed.get("status", "PASS")),
            error=str(parsed.get("error", "")),
        )

    def save_cached(parsed: ParsedRun, run_dir: Path, signature: list[dict[str, Any]]) -> None:
        if not cache_allowed or parsed.status != "PASS":
            return
        # Summary/fixed parsing is intentionally small. If an MC fallback produced
        # large per-sample arrays, do not create another large cache copy.
        sample_values = sum(len(v) for v in parsed.measures.values())
        if parsed.job.is_mc and sample_values > 1000:
            return
        write_json(run_dir / cache_file, {
            "parser_cache_version": PARSER_CACHE_VERSION,
            "parse_mode": mode,
            "tail_bytes": tail_bytes,
            "source_signature": signature,
            "parsed": {
                "measures": parsed.measures,
                "statistics": parsed.statistics,
                "source_files": parsed.source_files,
                "status": parsed.status,
                "error": parsed.error,
            },
        })

    def process(job):
        run_dir = rr / job.run_id
        # Fingerprint-reused runs have no measure files of their own; parse and
        # signature-check against the verified source directory instead. Cache
        # and raw exports stay inside this run's own directory.
        source_dir = resolved_result_dir(run_dir)
        signature = parse_source_signature(job, source_dir)
        parsed = load_cached(job, run_dir, signature)
        cache_status = "HIT" if parsed is not None else "MISS"
        if parsed is None:
            parsed = parse_run(job, source_dir, mode=mode, tail_bytes=tail_bytes)
            save_cached(parsed, run_dir, signature)
        if (grand_median and job.is_mc and job.variation == "grand"
                and uses_grand_median(cfg, job.corner) and missing_medians(parsed)):
            # No PrimeSim median row: take the median over all samples once and
            # keep it in the parse cache for the next collect.
            if add_sample_medians(parsed, source_dir):
                save_cached(parsed, run_dir, signature)
        raw_path = None
        if write_raw_samples and parsed.measures:
            raw_path = write_run_raw(parsed, run_dir)
        metadata = read_metadata(run_dir)
        reuse_block = metadata.get("reuse") if isinstance(metadata, dict) else None
        reused_from = ""
        if isinstance(reuse_block, dict) and reuse_block.get("reused"):
            reused_from = str(reuse_block.get("source_run_id") or "")
        run_kpis = calculate_run_kpis(parsed, calc_cfg)
        finite_count = sum(math.isfinite(r.value_si) for r in run_kpis)
        expected = set(expected_measures_for_job(job))
        available = set(parsed.measures) | set(parsed.statistics)
        if parsed.status != "PASS":
            kpi_status = "PARSE_ERROR"
        elif not finite_count:
            kpi_status = "NO_FINITE_KPI"
        elif finite_count < len(run_kpis):
            kpi_status = "PARTIAL_KPI"
        else:
            kpi_status = "OK"
        try:
            status_data = read_json(run_dir / "run_status.json")
            if not isinstance(status_data, dict):
                status_data = {}
        except (OSError, ValueError):
            status_data = {}
        row = {
            "run_id": job.run_id,
            "status": parsed.status,
            "error": parsed.error,
            "raw_file": str(raw_path.relative_to(workspace_root(cfg))) if raw_path else "",
            "source_files": ";".join(parsed.source_files),
            "parse_mode": mode,
            "cache_status": cache_status if cache_allowed else "DISABLED",
            "summary_measure_count": len(parsed.statistics),
            "reused_from": reused_from,
            "model_key": job.model_key,
            "pdk_node": job.pdk_node,
            "pdk_platform": job.pdk_platform,
            "pdk_version": job.pdk_version,
            "pdk_full_version": job.pdk_full_version,
            "pdk_status": job.pdk_status,
            "deck": job.deck,
            "purpose": job.purpose,
            "run_dir": str(run_dir),
            "run_dir_exists": run_dir.is_dir(),
            "resolved_source_dir": str(source_dir),
            "run_state": status_data.get("state", "UNKNOWN"),
            "source_file_count": len(signature),
            "parsed_measures": ";".join(sorted(available)),
            "missing_expected": ";".join(sorted(expected - available)),
            "kpi_status": kpi_status,
            "kpi_count": len(run_kpis),
            "finite_kpi_count": finite_count,
        }
        return row, run_kpis

    kpis: list[KPIRecord] = []
    index_rows = []
    if max_workers == 1:
        processed = map(process, jobs)
        for row, run_kpis in processed:
            index_rows.append(row)
            kpis.extend(run_kpis)
    else:
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="parse") as ex:
            for row, run_kpis in ex.map(process, jobs):
                index_rows.append(row)
                kpis.extend(run_kpis)

    first_samples: list[KPIRecord] = []
    if grand_median:
        # First-sample companions only feed the skew report.
        first_samples = [r for r in kpis if r.source_measure.endswith(MC_FIRST_REF_SUFFIX)]
        kpis = [r for r in kpis if not r.source_measure.endswith(MC_FIRST_REF_SUFFIX)]
    # Before derived rows, which copy a median source (e.g. Iread_Center).
    skew_rows = grand_median_skew_rows(kpis, first_samples) if grand_median else []
    kpis = add_derived_special(kpis, cfg)
    # Derived KPIRecord instances may be constructed without Job context.
    # Attach the same provenance from the configured model for every row.
    from .pdk_metadata import model_pdk
    for record in kpis:
        pdk = model_pdk(cfg, record.model_key)
        for field, value in pdk.items():
            setattr(record, field, value)
    results = results_root(cfg, scope)
    write_csv(
        output_path(results, "raw_results_index"),
        ["run_id", "status", "error", "raw_file", "source_files", "parse_mode",
         "cache_status", "summary_measure_count", "reused_from", "model_key",
         "pdk_node", "pdk_platform", "pdk_version", "pdk_full_version", "pdk_status",
         "deck", "purpose", "run_dir", "run_dir_exists", "resolved_source_dir",
         "run_state", "source_file_count", "parsed_measures", "missing_expected",
         "kpi_status", "kpi_count", "finite_kpi_count"],
        index_rows,
        archive_dir=report_archive_dir(cfg, scope),
    )
    counts = Counter(row["kpi_status"] for row in index_rows)
    finite_total = sum(math.isfinite(r.value_si) for r in kpis)
    print(f"KPI collection ({scope}): {len(jobs)} planned jobs; "
          f"{finite_total}/{len(kpis)} finite KPI records; "
          + ", ".join(f"{key}={value}" for key, value in sorted(counts.items())), flush=True)
    print(f"Run source root: {rr}", flush=True)
    if not finite_total:
        # The raw index is deliberately written first, so it remains available
        # for debugging. Do not publish a successful-looking empty report or
        # overwrite a previously valid KPI/report snapshot.
        examples = [row["run_id"] for row in index_rows[:3]]
        raise RuntimeError(
            f"No finite KPI records collected for scope '{scope}'. "
            f"Existing KPI and report CSVs were preserved. "
            f"Inspect {results / 'raw_results_index.csv'} (run_dir_exists, "
            "resolved_source_dir, source_file_count, status, parsed_measures, "
            "missing_expected, kpi_status). "
            f"Check selected YAML/profile and current working directory. Example runs: {examples}"
        )
    if any(key != "OK" for key in counts):
        print(f"[warning] Some runs did not yield complete finite KPIs. "
              f"Inspect {results / 'raw_results_index.csv'} before importing or comparing results.", flush=True)
    write_kpi_csv(results / "kpi_results.csv", kpis, archive_dir=report_archive_dir(cfg, scope))
    if grand_median:
        write_csv(output_path(results, "grand_median_skew"), GRAND_MEDIAN_SKEW_FIELDS, skew_rows,
                  archive_dir=report_archive_dir(cfg, scope))
        print(f"Grand median skew rows: {len(skew_rows)} -> {output_path(results, 'grand_median_skew')}", flush=True)
    if cache_allowed:
        hits = sum(1 for row in index_rows if row["cache_status"] == "HIT")
        misses = sum(1 for row in index_rows if row["cache_status"] == "MISS")
        print(f"Incremental parse cache: {hits} hit(s), {misses} parsed/updated")
    return kpis


GRAND_MEDIAN_SKEW_FIELDS = [
    "model_key", "model_name", "cell", "item", "device", "category", "statistic", "purpose",
    "corner", "temp", "vop", "unit_si", "fixed_first_sample", "grand_median",
    "skew_median_minus_fixed", "skew_pct", "source_measure",
]


def _skew_key(r: KPIRecord) -> tuple:
    measure = r.source_measure.rsplit("@", 1)[0]
    return (r.model_key, r.cell, r.item, r.device, r.category, r.statistic, r.purpose,
            r.corner, float(r.temp), float(r.vop), measure)


def grand_median_skew_rows(kpis: list[KPIRecord], first_samples: list[KPIRecord]) -> list[dict[str, Any]]:
    """Fixed (Grand MC first sample) vs Grand MC median for every Fixed value.

    skew = median - fixed; skew_pct = skew / |fixed| * 100 (empty when fixed is 0/NaN).
    """
    firsts = {_skew_key(r): r for r in first_samples}
    rows: list[dict[str, Any]] = []
    for r in kpis:
        if not r.source_measure.endswith(MC_MEDIAN_SUFFIX):
            continue
        first = firsts.get(_skew_key(r))
        fixed = first.value_si if first is not None else math.nan
        skew = r.value_si - fixed if math.isfinite(fixed) and math.isfinite(r.value_si) else math.nan
        pct = skew / abs(fixed) * 100.0 if math.isfinite(skew) and fixed != 0 else math.nan
        rows.append({
            "model_key": r.model_key, "model_name": r.model_name, "cell": r.cell, "item": r.item,
            "device": r.device, "category": r.category, "statistic": r.statistic, "purpose": r.purpose,
            "corner": r.corner, "temp": r.temp, "vop": r.vop, "unit_si": r.unit_si,
            "fixed_first_sample": fixed, "grand_median": r.value_si,
            "skew_median_minus_fixed": skew, "skew_pct": pct,
            "source_measure": r.source_measure.rsplit("@", 1)[0],
        })
    rows.sort(key=lambda x: (x["model_key"], x["cell"], x["purpose"], x["item"], x["device"],
                             x["corner"], x["temp"], x["vop"]))
    return rows


_DEPENDENCY_PURPOSES = {"dependency", "fixed_dependency", "mismatch_tt"}
_LOW_V_PURPOSES = {"margin_temp_low_v", "worst_margin_temp_low_v"}
_SPECIAL_PURPOSES = {"retention_special", "isb_summary", "iread_summary_center",
                     "iread_summary_sigma", "margin_temp_low_v"}
_SUMMARY_PURPOSES = {"iread_summary_nominal", "iread_summary_center", "iread_summary_sigma", "isb_summary"}


def reports_for_jobs(jobs: list, cfg: dict[str, Any]) -> set[str]:
    """Reports that have source jobs in this mode; others are not written.

    temperature/vdd need dependency jobs at more than one temperature/VOP
    (low-V temperature jobs also feed the temperature report).
    """
    wanted: set[str] = set()
    purposes = {j.purpose for j in jobs}
    if "corner_spec" in purposes:
        wanted.add("corner_spec")
    dep = [j for j in jobs if j.purpose in _DEPENDENCY_PURPOSES]
    tref = float(cfg["simulation"]["temperature"]["reference"])
    vref = float(cfg["simulation"]["vop"]["reference"])
    temps = {j.temp for j in dep if abs(j.vop - vref) < 1e-12}
    vops = {j.vop for j in dep if abs(j.temp - tref) < 1e-12}
    if len(temps) > 1 or purposes & _LOW_V_PURPOSES:
        wanted.add("temperature")
    if len(vops) > 1:
        wanted.add("vdd")
    if purposes & _SPECIAL_PURPOSES:
        wanted.add("special")
    if purposes & _SUMMARY_PURPOSES:
        wanted.add("kpi_summary")
    return wanted


def report(cfg: dict[str, Any], kpis: list[KPIRecord] | None = None, scope: str | None = None) -> list[KPIRecord]:
    scope = normalize_job_scope(scope or cfg.get("_job_scope", "all"))
    if kpis is None:
        kpis = collect(cfg, scope=scope)
    if not any(math.isfinite(r.value_si) for r in kpis):
        raise RuntimeError(f"No finite KPI records for scope '{scope}'; existing report CSVs were preserved.")
    results = results_root(cfg, scope)
    archive = report_archive_dir(cfg, scope)
    wanted = reports_for_jobs(generate_jobs(cfg, scope=scope), cfg)
    if "corner_spec" in wanted:
        write_corner_spec_reports(results, kpis, cfg, full_temp=(split_job_scope(scope)[0] == "corner_spec_full_temp"), archive_dir=archive)
    if "temperature" in wanted or "vdd" in wanted:
        write_dependency_reports(results, kpis, cfg, archive_dir=archive,
                                 temperature="temperature" in wanted, vdd="vdd" in wanted)
    if "special" in wanted:
        write_special_report(results, kpis, cfg, archive_dir=archive)
    if "kpi_summary" in wanted:
        write_kpi_summary_report(results, kpis, cfg, archive_dir=archive)
    write_review_reports(results, kpis, cfg, archive_dir=archive)
    cleanup_existing_completed_runs(cfg, runs_root(cfg))
    return kpis



def precheck(cfg: dict[str, Any], scope: str | None = None) -> dict[str, Any]:
    scope = normalize_job_scope(scope or cfg.get("_job_scope", "all"))
    ensure_workspace(cfg, scope)
    return run_precheck(
        cfg,
        scope=scope,
        resource_root=resource_root(cfg),
        output_dir=results_root(cfg, scope),
        archive_dir=report_archive_dir(cfg, scope),
    )

def diagnose_parse(cfg: dict[str, Any], scope: str | None = None) -> Path:
    """Inspect existing run outputs without submitting jobs.

    Writes parse_diagnostics.csv with discovered source files, parsed measure names,
    expected KPI measures, and missing measures for every run.
    """
    scope = normalize_job_scope(scope or cfg.get("_job_scope", "all"))
    ensure_workspace(cfg, scope)
    rows = []
    rr = runs_root(cfg)
    for job in generate_jobs(cfg, scope=scope):
        run_dir = rr / job.run_id
        parse_cfg = cfg.get("parsing", {})
        parsed = parse_run(
            job,
            resolved_result_dir(run_dir),
            mode=str(parse_cfg.get("mode", "summary")),
            tail_bytes=int(parse_cfg.get("tail_bytes", 2 * 1024 * 1024)),
        )
        expected = expected_measures_for_job(job)
        parsed_names = sorted(set(parsed.measures) | set(parsed.statistics))
        available = set(parsed.measures) | set(parsed.statistics)
        missing = [m for m in expected if m.lower() not in available]
        sample_counts = {name: len(vals) for name, vals in parsed.measures.items()}
        expected_counts = [sample_counts.get(m.lower(), 0) for m in expected]
        summary_stats = {name: ",".join(sorted(vals)) for name, vals in parsed.statistics.items()}
        rows.append({
            "run_id": job.run_id,
            "deck": job.deck,
            "purpose": job.purpose,
            "corner": job.corner,
            "variation": job.variation,
            "temp": job.temp,
            "vop": job.vop,
            "parse_status": parsed.status,
            "source_files": ";".join(parsed.source_files),
            "parsed_measure_count": len(parsed_names),
            "parsed_measures": ";".join(parsed_names),
            "expected_measures": ";".join(expected),
            "missing_expected": ";".join(missing),
            "expected_sample_counts": ";".join(str(x) for x in expected_counts),
            "summary_statistics": ";".join(f"{k}:{v}" for k, v in sorted(summary_stats.items())),
            "error": parsed.error,
            "model_key": job.model_key, "pdk_node": job.pdk_node,
            "pdk_platform": job.pdk_platform, "pdk_version": job.pdk_version,
            "pdk_full_version": job.pdk_full_version, "pdk_status": job.pdk_status,
        })
    out = output_path(results_root(cfg, scope), "parse_diagnostics")
    fields = [
        "run_id", "deck", "purpose", "corner", "variation", "temp", "vop",
        "parse_status", "source_files", "parsed_measure_count", "parsed_measures",
        "expected_measures", "missing_expected", "expected_sample_counts", "summary_statistics", "error",
        "model_key", "pdk_node", "pdk_platform", "pdk_version", "pdk_full_version", "pdk_status",
    ]
    write_csv(out, fields, rows, archive_dir=report_archive_dir(cfg, scope))
    return out
