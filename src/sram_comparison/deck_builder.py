from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import Job
from .reuse import (
    adopt_completed_fingerprint, compute_fingerprint, read_metadata,
    simulator_identity,
)
from .utils import render_placeholders, slug_float, write_json


TEMPLATE_FILES = {
    "tr": "tr.in.tpl",
    "snmr_iread": "snmr_iread.in.tpl",
    "bwrm": "bwrm.in.tpl",
    "isb": "isb.in.tpl",
    "retention": "retention.in.tpl",
    "iwrite": "iwrite.in.tpl",
}


def _placeholder_values(cfg: dict[str, Any], job: Job) -> dict[str, Any]:
    cell = job.cell_cfg
    d = cfg["defaults"]
    if job.mc_enabled:
        # Monte Carlo behavior is controlled exclusively by the existing YAML
        # variation profile. Keep Local/Global/Grand semantics unchanged.
        var = cfg["variation"].get(
            job.variation,
            {"mc_global": 0, "local_rdf": 0, "local_geo": 0},
        )
        mc_global = int(var.get("mc_global", 0))
        fet_dop_mm = int(var.get("local_rdf", 0))
        fet_geo_mm = int(var.get("local_geo", 0))
    else:
        # Fixed Corner has its own process-variation switch mapping; it must
        # not inherit Monte Carlo variation settings or the missing-key default.
        global_fixed_corners = {"FFG", "SSG", "SFG", "FSG"}
        if str(job.corner).strip().upper() in global_fixed_corners:
            mc_global, fet_dop_mm, fet_geo_mm = 1, 0, 0
        else:
            mc_global, fet_dop_mm, fet_geo_mm = 0, 1, 1

    # User rule: VDDA/VWL/VBL/VNW follow VOP; VPW/VSSA are 0.
    values: dict[str, Any] = {
        "SPICE_LIB": job.spice_lib,
        "CORNER": job.corner,
        "ARE_YOU_MONTE": 1 if job.mc_enabled else 0,
        "GLOBAL": mc_global,
        "LOCAL_RDF": fet_dop_mm,
        "LOCAL_GEO": fet_geo_mm,
        "MONTE_EVENT": int(job.mc_events),
        "SEED": int(job.seed),
        "TEMP": job.temp,
        "OFFSET_TEMP": 0,
        "VDDA": job.vop,
        "OFFSET_VDDA": 0,
        "VWL": job.vop,
        "VBL": job.vop,
        "VNW": job.vop,
        "VPW": 0,
        "VSSA": 0,
        "SPICE_MODEL_PU1": cell["PU"]["spice_model_1"],
        "SPICE_MODEL_PU2": cell["PU"]["spice_model_2"],
        "SPICE_MODEL_PG1": cell["PG"]["spice_model_1"],
        "SPICE_MODEL_PG2": cell["PG"]["spice_model_2"],
        "SPICE_MODEL_PD1": cell["PD"]["spice_model_1"],
        "SPICE_MODEL_PD2": cell["PD"]["spice_model_2"],
        "PU_W": cell["PU"]["W"], "PU_L": cell["PU"]["L"], "NFIN_PU": cell["PU"]["nfin"],
        "PG_W": cell["PG"]["W"], "PG_L": cell["PG"]["L"], "NFIN_PG": cell["PG"]["nfin"],
        "PD_W": cell["PD"]["W"], "PD_L": cell["PD"]["L"], "NFIN_PD": cell["PD"]["nfin"],
        "PGR_NFIN": cell.get("RPG", {}).get("nfin", cell["PG"]["nfin"]),
        "PDR_NFIN": cell.get("RPD", {}).get("nfin", cell["PD"]["nfin"]),
        # Process-node-wide TR Delta-L [nm]. Consumed by tr.in.tpl only.
        "TR_DELTAL_PU_NM": cfg["tr"]["deltal_nm"]["PU"],
        "TR_DELTAL_PG_NM": cfg["tr"]["deltal_nm"]["PG"],
        "TR_DELTAL_PD_NM": cfg["tr"]["deltal_nm"]["PD"],
        "SZOFFSET_PUW": 0, "SZOFFSET_PUL": 0,
        "SZOFFSET_PGW": 0, "SZOFFSET_PGL": 0,
        "SZOFFSET_PDW": 0, "SZOFFSET_PDL": 0,
        "TONSKEW": d.get("TONSKEW", 0), "TOPSKEW": d.get("TOPSKEW", 0),
        "VTMSKEW_PU": d["VTMSKEW"], "VTMSKEW_PG": d["VTMSKEW"], "VTMSKEW_PD": d["VTMSKEW"],
        "VTSGSKEW_PU": d["VTSGSKEW"], "VTSGSKEW_PG": d["VTSGSKEW"], "VTSGSKEW_PD": d["VTSGSKEW"],
        "VTSLSKEW_PU": d["VTSLSKEW"], "VTSLSKEW_PG": d["VTSLSKEW"], "VTSLSKEW_PD": d["VTSLSKEW"],
        "MOMSKEW_PU": d["MOMSKEW"], "MOMSKEW_PG": d["MOMSKEW"], "MOMSKEW_PD": d["MOMSKEW"],
    }
    for stem in ("VTMSKEW", "VTSGSKEW", "VTSLSKEW", "MOMSKEW"):
        for dev in ("PU", "PG", "PD"):
            values[f"OFFSET_{stem}_{dev}"] = 0
    return values


def _slug(value: Any) -> str:
    text = str(value).strip().replace("/", "_").replace(" ", "")
    return text or "na"


def readable_include_name(job: Job) -> str:
    """Include content = temperature, VOP, seed and model/cell geometry.

    No MC/variation information lives in the include, so the name carries none
    and every job at the same condition shares one include file.
    """
    return "__".join([
        "inc", _slug(job.model_key), _slug(job.cell),
        f"T{slug_float(job.temp)}C", f"V{slug_float(job.vop)}", f"seed{int(job.seed)}",
    ]) + ".param"


def readable_deck_name(job: Job) -> str:
    """Deck content = deck type, SPICE library (model), cell devices, corner and
    variation (global/local/grand for MC, fixed otherwise) plus MC event count."""
    variation = _slug(job.variation) if job.mc_enabled else "fixed"
    parts = [_slug(job.deck), _slug(job.model_key), _slug(job.cell), _slug(job.corner), variation]
    if job.mc_enabled:
        parts.append(f"mc{int(job.mc_events)}")
    return "__".join(parts) + ".in"


def _store_shared(shared_dir: Path, readable_name: str, text: str) -> Path:
    """Store a shared include/deck under its readable name.

    The same name with the same content is reused as is. If the name already
    holds different content (e.g. YAML geometry or the .lib changed), the
    existing file is never overwritten while jobs may use it; a revision
    suffix (__r2, __r3, ...) is added instead.
    """
    shared_dir.mkdir(parents=True, exist_ok=True)
    stem, suffix = readable_name.rsplit(".", 1)
    revision = 1
    while True:
        name = readable_name if revision == 1 else f"{stem}__r{revision}.{suffix}"
        path = shared_dir / name
        if not path.exists():
            path.write_text(text, encoding="utf-8")
            return path
        try:
            if path.read_text(encoding="utf-8") == text:
                return path
        except OSError:
            pass
        revision += 1


def render_job(cfg: dict[str, Any], job: Job, templates_root: Path) -> tuple[str, str]:
    """Render (include, deck) text for one job without writing any file."""
    values = _placeholder_values(cfg, job)
    include_tpl = (templates_root / "include.param.tpl").read_text(encoding="utf-8")
    body_tpl = (templates_root / TEMPLATE_FILES[job.deck]).read_text(encoding="utf-8")
    include_text = render_placeholders(include_tpl, values)
    body_text = render_placeholders(body_tpl, values)
    # The actual PDK header version is part of the source provenance.  Embedding
    # it as a SPICE comment ensures that an in-place .lib version update changes
    # the rendered deck hash and invalidates stale cross-mode simulation reuse.
    if job.pdk_status == "OK":
        body_text = f"* PDK Version: {job.pdk_full_version}\n" + body_text
    return include_text, body_text


def intended_fingerprint(cfg: dict[str, Any], job: Job, templates_root: Path) -> dict[str, Any]:
    """Fingerprint build_job would record for this job. Read-only."""
    return compute_fingerprint(*render_job(cfg, job, templates_root), simulator_identity(cfg))


def build_job(cfg: dict[str, Any], job: Job, runs_root: Path, templates_root: Path) -> Path:
    run_dir = runs_root / job.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    # Remove per-run duplicates produced by older package versions.
    for legacy_name in ("include.param", "deck_body.in"):
        legacy = run_dir / legacy_name
        if legacy.exists() and legacy.is_file():
            legacy.unlink()
    include_text, body_text = render_job(cfg, job, templates_root)

    # Deduplicate rendered inputs across runs.  Temp/VOP/geometry-compatible jobs reuse
    # one include file, while deck/model/corner/variation-compatible jobs reuse one deck.
    shared_root = runs_root / "_shared"
    include_path = _store_shared(shared_root / "includes", readable_include_name(job), include_text)
    deck_path = _store_shared(shared_root / "decks", readable_deck_name(job), body_text)

    # run_dir is a direct child of runs_root, therefore ../_shared/... is stable and
    # relocatable together with the whole profile run tree.
    include_rel = Path("..") / "_shared" / "includes" / include_path.name
    deck_rel = Path("..") / "_shared" / "decks" / deck_path.name
    run_text = (
        f"SRAM comparison {job.run_id}\n"
        f".include '{include_rel.as_posix()}'\n"
        f".include '{deck_rel.as_posix()}'\n"
    )
    (run_dir / "run.in").write_text(run_text, encoding="utf-8")

    fingerprint = compute_fingerprint(include_text, body_text, simulator_identity(cfg))

    # This metadata write replaces any previous version. Capture the verified
    # results fingerprint of an already completed run FIRST, so a rebuild can
    # never destroy the evidence of what actually produced its measure files.
    completed_fp = adopt_completed_fingerprint(run_dir)

    # A reuse block from a previous run_all() stays valid only when the newly
    # built inputs match the fingerprint recorded inside that block; otherwise
    # collect() must not keep resolving this run to a now-stale source.
    previous_reuse = None
    old_metadata = read_metadata(run_dir)
    if isinstance(old_metadata, dict):
        old_reuse = old_metadata.get("reuse")
        if (
            isinstance(old_reuse, dict)
            and old_reuse.get("reused")
            and old_reuse.get("simulation_fingerprint") == fingerprint["fingerprint"]
        ):
            previous_reuse = old_reuse

    # Keep metadata compact: no full duplicate placeholder dictionary per run.
    metadata = {
        **job.to_dict(),
        "shared_include": include_rel.as_posix(),
        "shared_deck": deck_rel.as_posix(),
        "build_format": "shared-v1",
        "simulation_fingerprint": fingerprint,
        "completed_fingerprint": completed_fp,
    }
    if previous_reuse is not None:
        metadata["reuse"] = previous_reuse
    write_json(run_dir / "run_metadata.json", metadata)
    return run_dir


def build_all(
    cfg: dict[str, Any],
    jobs: list[Job],
    runs_root: Path,
    resource_root: Path,
) -> list[Path]:
    templates_root = resource_root / "templates"
    runs_root.mkdir(parents=True, exist_ok=True)
    return [build_job(cfg, job, runs_root, templates_root) for job in jobs]
