from __future__ import annotations

import hashlib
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
    for stem in ("VTMSKEW", "VTSGSKW", "VTSLSKW", "MOMSKEW"):
        for dev in ("PU", "PG", "PD"):
            values[f"OFFSET_{stem}_{dev}"] = 0
    return values


def _write_immutable(path: Path, text: str) -> None:
    """Write a content-addressed shared file once.

    Shared file names include a digest of their contents, so an existing file should
    already be identical.  Never rewrite it while jobs may still be using it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return
    path.write_text(text, encoding="utf-8")


def _slug(value: Any) -> str:
    text = str(value).strip().replace("/", "_").replace(" ", "")
    return text or "na"


def _readable_include_name(job: Job, content_hash: str) -> str:
    # Temp/VOP/seed/MC live in the include, so they belong in its readable name.
    # Fixed jobs have no variation/seed effect on the include content; the
    # shared content hash still guarantees uniqueness.
    variation = job.variation if job.mc_enabled else "fixed"
    mc = f"mc{job.mc_events}" if job.mc_enabled else "nomc"
    seed = f"seed{job.seed}" if job.mc_enabled else "noseed"
    return "__".join([
        "include", _slug(job.model_key), _slug(job.cell), variation,
        f"T{slug_float(job.temp)}C", f"V{slug_float(job.vop)}", mc, seed,
        content_hash[:12],
    ]) + ".param"


def _readable_deck_name(job: Job, content_hash: str) -> str:
    # Corner/SPICE library/device models live in the deck body.
    return "__".join([
        job.deck, _slug(job.model_key), _slug(job.cell), _slug(job.corner),
        content_hash[:12],
    ]) + ".in"


def _find_existing_by_content(directory: Path, text: str, content_hash: str) -> Path | None:
    """Locate an already-written shared file with identical content.

    Matches both the current readable names and the older hash-only names
    (``include_<hash16>.param`` / ``<deck>_<hash16>.in``) because both embed
    the same sha256, so legacy files are reused rather than duplicated.
    """
    if not directory.exists():
        return None
    for path in sorted(directory.glob(f"*{content_hash[:12]}*")):
        if not path.is_file():
            continue
        try:
            if hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest() == content_hash:
                return path
        except OSError:
            continue
    return None


def _store_shared(shared_dir: Path, readable_name: str, text: str) -> Path:
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    existing = _find_existing_by_content(shared_dir, text, content_hash)
    if existing is not None:
        return existing
    path = shared_dir / readable_name
    _write_immutable(path, text)
    return path


def build_job(cfg: dict[str, Any], job: Job, runs_root: Path, templates_root: Path) -> Path:
    run_dir = runs_root / job.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    # Remove per-run duplicates produced by older package versions.
    for legacy_name in ("include.param", "deck_body.in"):
        legacy = run_dir / legacy_name
        if legacy.exists() and legacy.is_file():
            legacy.unlink()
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

    # Deduplicate rendered inputs across runs.  Temp/VOP/geometry-compatible jobs reuse
    # one include file, while deck/model/corner/variation-compatible jobs reuse one deck.
    shared_root = runs_root / "_shared"
    include_hash = hashlib.sha256(include_text.encode("utf-8")).hexdigest()
    deck_hash = hashlib.sha256(body_text.encode("utf-8")).hexdigest()
    include_path = _store_shared(
        shared_root / "includes", _readable_include_name(job, include_hash), include_text
    )
    deck_path = _store_shared(
        shared_root / "decks", _readable_deck_name(job, deck_hash), body_text
    )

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
