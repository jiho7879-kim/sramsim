from __future__ import annotations

from .output_layout import output_path

import re
from collections import Counter
from pathlib import Path
from typing import Any

from .config import configured_model_keys, is_comparison_mode, unconfigured_fields, unused_cell_entries
from .deck_builder import TEMPLATE_FILES, _placeholder_values
from .job_generator import generate_jobs, normalize_job_scope
from .kpi_registry import REGISTRY_VERSION, CORNER_SPEC_GROUPS, pending_items
from .utils import render_placeholders, write_csv


_LIB_SECTION = re.compile(r"^\s*\.lib\s+([A-Za-z0-9_+\-.]+)\s*$", re.IGNORECASE)


def lib_sections(path: Path) -> set[str]:
    """Section names defined in a SPICE .lib (`.lib TT` ... `.endl TT`), upper-cased.

    `.lib "file" TT` include calls have two tokens and are not counted.
    """
    sections: set[str] = set()
    with path.open("r", errors="ignore") as handle:
        for line in handle:
            match = _LIB_SECTION.match(line)
            if match:
                sections.add(match.group(1).upper())
    return sections


def _replace_markers(value: Any, prefix: str = "") -> list[str]:
    """Paths of every string that still contains REPLACE_ in the configuration."""
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).startswith("_"):
                continue
            found.extend(_replace_markers(item, f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            found.extend(_replace_markers(item, f"{prefix}[{index}]"))
    elif isinstance(value, str) and "REPLACE_" in value:
        found.append(prefix)
    return found


def run_precheck(
    cfg: dict[str, Any],
    *,
    scope: str,
    resource_root: Path,
    output_dir: Path,
    archive_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate a planned scope without submitting PrimeSim jobs.

    The pre-check is intentionally conservative: cluster-only library paths are
    warnings rather than hard failures, while unresolved template placeholders
    and obvious example/sentinel configuration values are errors.
    """
    scope = normalize_job_scope(scope)
    jobs = generate_jobs(cfg, scope=scope)
    rows: list[dict[str, str]] = []

    def add(section: str, check: str, status: str, detail: str) -> None:
        rows.append({"Section": section, "Check": check, "Status": status, "Detail": detail})

    add("Plan", "Scope", "PASS", scope)
    model_keys = configured_model_keys(cfg)
    if is_comparison_mode(cfg):
        add("Plan", "Model mode", "PASS", "Comparison: " + " vs ".join(model_keys))
    else:
        add("Plan", "Model mode", "PASS", f"Single model: {model_keys[0]}")
    add("Plan", "Expected jobs", "PASS", str(len(jobs)))
    deck_counts = Counter(j.deck for j in jobs)
    add("Plan", "Deck mix", "PASS", ", ".join(f"{k}={v}" for k, v in sorted(deck_counts.items())))

    issues = unconfigured_fields(cfg)
    hard_prefixes = ("simulator.version", "models.", "cells.")
    hard_issues = [x for x in issues if x.startswith(hard_prefixes)]
    soft_issues = [x for x in issues if x not in hard_issues]
    if hard_issues:
        for issue in hard_issues:
            add("Configuration", issue, "ERROR", "Example/unconfigured value")
    else:
        add("Configuration", "Runnable core fields", "PASS", "PrimeSim version/model libraries/device models configured")
    for issue in soft_issues:
        add("Configuration", issue, "WARN", "Optional/derived KPI input is not configured")
    # Per-cell settings for cells that are not configured (e.g. ULL entries in
    # an HD/HC-only profile) are ignored by the run, so they are not errors.
    unused = unused_cell_entries(cfg)
    if unused:
        add("Configuration", "Settings for unconfigured cells", "WARN",
            "Ignored (cell not under cells): " + ", ".join(unused))

    def _in_unused(path: str) -> bool:
        return any(path == u or path.startswith(u + ".") for u in unused)

    leftover = [p for p in _replace_markers(cfg) if p not in issues and not _in_unused(p)]
    if leftover:
        add("Configuration", "Leftover REPLACE_ values", "ERROR", ", ".join(leftover[:30]))
    else:
        add("Configuration", "Leftover REPLACE_ values", "PASS", "None")

    # Every MC variation used by a job must be defined in the YAML variation map.
    known_variations = set(cfg.get("variation", {}))
    unknown = sorted({j.variation for j in jobs if j.mc_enabled and j.variation not in known_variations})
    if unknown:
        add("Monte Carlo", "Variation names", "ERROR", f"Not defined under variation: {', '.join(unknown)}")
    else:
        add("Monte Carlo", "Variation names", "PASS", ", ".join(sorted({j.variation for j in jobs if j.mc_enabled})) or "No MC jobs")

    # Library path visibility is useful locally but not a hard failure because
    # many environments expose PDK paths only on LSF execution hosts.
    for model_key in configured_model_keys(cfg):
        lib = Path(str(cfg["models"][model_key].get("spice_lib", ""))).expanduser()
        if lib.exists():
            add("Libraries", model_key, "PASS", str(lib))
            # The corners requested by this scope must exist as .lib sections.
            needed = sorted({j.corner.upper() for j in jobs if j.model_key == model_key})
            try:
                sections = lib_sections(lib)
            except OSError as exc:
                add("Library corners", model_key, "WARN", f"Cannot read sections: {exc}")
                continue
            missing = [c for c in needed if c not in sections]
            if missing:
                add("Library corners", model_key, "ERROR",
                    f"Missing .lib section(s): {', '.join(missing)} (found: {', '.join(sorted(sections)) or 'none'})")
            else:
                add("Library corners", model_key, "PASS", f"All {len(needed)} corner(s) present: {', '.join(needed)}")
        else:
            add("Libraries", model_key, "WARN", f"Not visible on this host: {lib} (may be cluster-only)")

    for model_key in configured_model_keys(cfg):
        model = cfg["models"][model_key]
        status = model.get("pdk_status", "MISSING_FILE")
        detail = (f"Node={model.get('pdk_node', '')}, Platform={model.get('pdk_platform', '')}, "
                  f"Version={model.get('pdk_version', '')}, status={status}")
        add("PDK metadata", model_key, "PASS" if status == "OK" else "WARN", detail)

    templates_dir = resource_root / "templates"
    include_path = templates_dir / "include.param.tpl"
    if include_path.exists():
        add("Templates", "include.param.tpl", "PASS", str(include_path))
    else:
        add("Templates", "include.param.tpl", "ERROR", "Missing template")

    for deck in sorted(deck_counts):
        name = TEMPLATE_FILES.get(deck)
        path = templates_dir / name if name else None
        if path and path.exists():
            add("Templates", deck, "PASS", name)
        else:
            add("Templates", deck, "ERROR", f"Missing template mapping/file: {name}")

    # Dry-render every planned job in memory. This catches placeholders across
    # all corners/cells/modes without creating run directories.
    render_errors: list[str] = []
    if include_path.exists():
        include_tpl = include_path.read_text(encoding="utf-8")
        body_templates = {
            deck: (templates_dir / TEMPLATE_FILES[deck]).read_text(encoding="utf-8")
            for deck in deck_counts
            if deck in TEMPLATE_FILES and (templates_dir / TEMPLATE_FILES[deck]).exists()
        }
        for job in jobs:
            try:
                values = _placeholder_values(cfg, job)
                render_placeholders(include_tpl, values)
                render_placeholders(body_templates[job.deck], values)
            except Exception as exc:
                render_errors.append(f"{job.run_id}: {exc}")
                if len(render_errors) >= 20:
                    break
    if render_errors:
        add("Deck render", "Unresolved placeholders/render errors", "ERROR", " | ".join(render_errors))
    else:
        add("Deck render", "All planned jobs", "PASS", f"{len(jobs)} job(s) rendered in memory without unresolved placeholders")

    pending = pending_items()
    if pending:
        add("KPI Registry", "Pending measure definitions", "WARN", ", ".join(pending))
    else:
        add("KPI Registry", "Pending measure definitions", "PASS", "None")
    add("KPI Registry", "Registry version", "PASS", REGISTRY_VERSION)
    add("KPI Registry", "Corner-spec categories", "PASS", ", ".join(g.category for g in CORNER_SPEC_GROUPS))

    # Same-seed pairing is required only in comparison mode. In single-model mode
    # the same check still verifies that every MC condition has one deterministic seed.
    seed_pairs: dict[tuple, set[int]] = {}
    for job in jobs:
        if not job.mc_enabled:
            continue
        key = (job.cell, job.deck, job.purpose, job.corner, job.variation, job.temp, job.vop)
        seed_pairs.setdefault(key, set()).add(int(job.seed))
    bad_seed_pairs = [key for key, seeds in seed_pairs.items() if len(seeds) != 1]
    label = "Model A/B seed pairing" if is_comparison_mode(cfg) else "Single-model MC seed consistency"
    if bad_seed_pairs:
        add("Monte Carlo", label, "ERROR", f"{len(bad_seed_pairs)} condition(s) have inconsistent seeds")
    else:
        detail = (f"Same seed across {len(seed_pairs)} MC condition(s)" if is_comparison_mode(cfg)
                  else f"Deterministic seed across {len(seed_pairs)} MC condition(s)")
        add("Monte Carlo", label, "PASS", detail)

    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_path(output_dir, "precheck_report")
    write_csv(csv_path, ["Section", "Check", "Status", "Detail"], rows, archive_dir=archive_dir)

    counts = Counter(r["Status"] for r in rows)
    summary_path = output_path(output_dir, "precheck_summary")
    summary_lines = [
        f"Scope: {scope}",
        f"Jobs: {len(jobs)}",
        f"PASS: {counts.get('PASS', 0)}",
        f"WARN: {counts.get('WARN', 0)}",
        f"ERROR: {counts.get('ERROR', 0)}",
        f"Report: {csv_path}",
    ]
    summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
    return {
        "scope": scope,
        "jobs": len(jobs),
        "pass": counts.get("PASS", 0),
        "warn": counts.get("WARN", 0),
        "error": counts.get("ERROR", 0),
        "report": csv_path,
        "summary": summary_path,
        "rows": rows,
    }
