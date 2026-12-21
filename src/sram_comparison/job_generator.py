from __future__ import annotations

from typing import Any

from .config import configured_model_keys, effective_cell_cfg, retention_vop_for_cell
from .models import Job
from .utils import run_id, slug_float


def _unique_operating_points(cfg: dict[str, Any]) -> list[tuple[float, float]]:
    tref = float(cfg["simulation"]["temperature"]["reference"])
    vref = float(cfg["simulation"]["vop"]["reference"])
    points: set[tuple[float, float]] = set()
    for t in cfg["simulation"]["temperature"]["points"]:
        points.add((float(t), vref))
    for v in cfg["simulation"]["vop"]["points"]:
        points.add((tref, float(v)))
    return sorted(points, key=lambda x: (x[0], x[1]))


def _clean_number(value: float) -> float:
    """Drop binary floating-point noise, e.g. 0.75*1.1 -> 0.825 (not 0.8250000000000001)."""
    return float(f"{float(value):.10g}")


def _make_job(cfg: dict[str, Any], model_key: str, cell: str, deck: str, purpose: str,
              corner: str, variation: str, temp: float, vop: float,
              mc_enabled: bool, mc_events: int | None = None) -> Job:
    temp = _clean_number(temp)
    vop = _clean_number(vop)
    model = cfg["models"][model_key]
    model_name = model.get("name", model_key)
    rid = run_id([
        model_key, cell, deck, purpose, corner, variation,
        f"T{slug_float(temp)}", f"V{slug_float(vop)}"
    ])
    return Job(
        run_id=rid,
        model_key=model_key,
        model_name=model_name,
        spice_lib=str(model["spice_lib"]),
        cell=cell,
        deck=deck,
        purpose=purpose,
        corner=corner,
        variation=variation,
        temp=temp,
        vop=vop,
        mc_enabled=mc_enabled,
        mc_events=int(mc_events if mc_events is not None else cfg["simulator"]["mc_events"]),
        seed=int(cfg["simulator"]["seed"]),
        cell_cfg=effective_cell_cfg(cfg, model_key, cell),
        pdk_node=str(model.get("pdk_node") or ""),
        pdk_platform=str(model.get("pdk_platform") or ""),
        pdk_version=str(model.get("pdk_version") or ""),
        pdk_full_version=str(model.get("pdk_full_version") or ""),
        pdk_status=str(model.get("pdk_status") or ""),
    )


_DEFAULT_DEPENDENCY_VARIATIONS = {
    "tr": ("global", "local", "grand"),
    "snmr_iread": ("global", "local", "grand"),
    "bwrm": ("local", "grand"),
}
_DEFAULT_MARGIN_TEMP_VARIATIONS = {"snmr_iread": ("local", "grand"), "bwrm": ("local", "grand")}


def dependency_variations(cfg: dict[str, Any], deck: str) -> list[str]:
    """MC variations generated for the normal Temp/VOP dependency of one deck."""
    configured = cfg.get("simulation", {}).get("dependency_variations", {}) or {}
    values = configured.get(deck, _DEFAULT_DEPENDENCY_VARIATIONS.get(deck, ()))
    return [str(v).strip().lower() for v in values]


def margin_temperature_variations(cfg: dict[str, Any], deck: str) -> list[str]:
    margin_temp = cfg.get("simulation", {}).get("margin_temperature", {}) or {}
    configured = margin_temp.get("variations", {}) or {}
    values = configured.get(deck, _DEFAULT_MARGIN_TEMP_VARIATIONS.get(deck, ()))
    return [str(v).strip().lower() for v in values]


def _worst_cfg(cfg: dict[str, Any]) -> dict[str, Any]:
    return cfg.get("simulation", {}).get("worst_margin_temperature", {}) or {}


def worst_margin_iread_corners(cfg: dict[str, Any]) -> list[str]:
    return [str(c) for c in _worst_cfg(cfg).get("iread_corners", ["SSG", "SFG"])]


def worst_margin_snmr_corners(cfg: dict[str, Any]) -> list[str]:
    return [str(c) for c in _worst_cfg(cfg).get("snmr_corners", ["FSG"])]


def worst_margin_corners(cfg: dict[str, Any]) -> list[str]:
    """snmr_iread worst low-V job corners: union of the Iread and SNMR corners."""
    corners: list[str] = []
    for c in worst_margin_iread_corners(cfg) + worst_margin_snmr_corners(cfg):
        if c.upper() not in {x.upper() for x in corners}:
            corners.append(c)
    return corners


def fixed_from_grand(cfg: dict[str, Any], deck: str) -> bool:
    """True when fixed dependency values come from the Grand MC first sample.

    The first MC sample carries no variation, so it equals the fixed run. A
    separate fixed job is generated only when no Grand dependency job exists.
    """
    return deck in {"tr", "snmr_iread"} and "grand" in dependency_variations(cfg, deck)


JOB_SCOPES = ("all", "device", "margin", "special", "corner_spec", "corner_spec_full_temp")

# Grand median option: any scope + this suffix (e.g. corner_spec_grand_median).
# Every fixed (MC=1) job becomes a Grand MC job and every Fixed value is the
# Grand MC median instead of the first (no-variation) sample. Used when the
# model shows a skew between the fixed corner and the MC distribution.
GRAND_MEDIAN_SUFFIX = "_grand_median"


def split_job_scope(scope: str | None) -> tuple[str, bool]:
    """Return (base scope, grand_median flag) for a normalized or raw scope."""
    value = normalize_job_scope(scope)
    if value.endswith(GRAND_MEDIAN_SUFFIX):
        return value[: -len(GRAND_MEDIAN_SUFFIX)], True
    return value, False


def is_grand_median_scope(scope: str | None) -> bool:
    return split_job_scope(scope)[1]


def with_grand_median(scope: str | None, enabled: bool = True) -> str:
    """Scope string with the grand median option switched on or off."""
    base, _ = split_job_scope(scope)
    return base + GRAND_MEDIAN_SUFFIX if enabled else base


def all_job_scopes() -> tuple[str, ...]:
    """Every valid normalized scope, base scopes first."""
    return JOB_SCOPES + tuple(s + GRAND_MEDIAN_SUFFIX for s in JOB_SCOPES)


def normalize_job_scope(scope: str | None) -> str:
    value = str(scope or "all").strip().lower()
    if value in {"grand_median", "median"}:
        value = "all" + GRAND_MEDIAN_SUFFIX
    for suffix in (GRAND_MEDIAN_SUFFIX, "_median"):
        if value.endswith(suffix):
            return normalize_job_scope(value[: -len(suffix)]) + GRAND_MEDIAN_SUFFIX
    aliases = {
        "tr": "device",
        "device_tr": "device",
        "snmr": "margin",
        "bwrm": "margin",
        "iread": "margin",
        "istby": "margin",
        "summary": "special",
        "spec": "corner_spec",
        "corner": "corner_spec",
        "corner_spec_temp": "corner_spec_full_temp",
        "spec_temp": "corner_spec_full_temp",
    }
    value = aliases.get(value, value)
    if value not in JOB_SCOPES:
        raise ValueError(f"Unknown job scope '{scope}'. Choose one of: {', '.join(JOB_SCOPES)}")
    return value


def job_matches_scope(job: Job, scope: str, cfg: dict[str, Any] | None = None) -> bool:
    scope, _ = split_job_scope(scope)
    if scope == "all":
        return True
    if scope == "device":
        return job.deck == "tr"
    if scope == "margin":
        return job.deck in {"snmr_iread", "bwrm"} or (
            job.deck == "isb" and job.purpose == "fixed_dependency"
        )
    if scope in {"corner_spec", "corner_spec_full_temp"}:
        return job.purpose == "corner_spec"
    # Special/report-management points. Include mismatch_tt because the compact
    # KPI summary contains VTMM in addition to Iread/ISB/Retention/margin points.
    if scope == "special":
        if job.purpose in {
            "iread_summary_nominal",
            "iread_summary_center",
            "iread_summary_sigma",
            "isb_summary",
            "retention_special",
            "margin_temp_low_v",
            "worst_margin_temp_low_v",
            "mismatch_tt",
        }:
            return True
        # When TT is already part of the normal dependency set there is no separate
        # mismatch_tt job. Reuse the exact TT/reference TR runs (Global/Local/Grand)
        # for the special TR point; Grand also supplies VTMM.
        if cfg is not None and job.deck == "tr" and job.purpose == "dependency":
            tref = float(cfg["simulation"]["temperature"]["reference"])
            vref = float(cfg["simulation"]["vop"]["reference"])
            return (
                job.corner == "TT"
                and job.variation in {"global", "local", "grand"}
                and abs(float(job.temp) - tref) < 1e-12
                and abs(float(job.vop) - vref) < 1e-12
            )
        return False
    return False



def _generate_corner_spec_jobs(cfg: dict[str, Any], scope: str) -> list[Job]:
    """Generate opt-in corner specification jobs.

    `corner_spec` evaluates the reference temperature only. `corner_spec_full_temp`
    evaluates -40/25/125/150C (configurable).  Both use purpose=corner_spec so the
    25C runs have identical run IDs and can be reused across the two modes.
    """
    spec = cfg.get("corner_spec", {})
    corners = [str(x) for x in spec.get(
        "corners", ["TT", "FF", "SS", "FS", "SF", "FFG", "SSG", "FSG", "SFG", "FFPG", "SSPG"]
    )]
    if scope == "corner_spec_full_temp":
        temps = [float(x) for x in spec.get("full_temperatures", [-40, 25, 125, 150])]
    else:
        temps = [float(spec.get("temperature", cfg["simulation"]["temperature"]["reference"]))]
    vop = float(spec.get("vop", cfg["simulation"]["vop"]["reference"]))
    model_keys = configured_model_keys(cfg)
    cells = list(cfg["cells"].keys())
    jobs: dict[tuple, Job] = {}

    def add(job: Job) -> None:
        key = (job.model_key, job.cell, job.deck, job.purpose, job.corner, job.variation,
               job.temp, job.vop, job.mc_enabled)
        jobs.setdefault(key, job)

    for model_key in model_keys:
        for cell in cells:
            for corner in corners:
                for temp in temps:
                    # Device variation/mismatch MC. Fixed device DC values come from the
                    # Grand MC first sample (no variation), so no separate fixed job.
                    for variation in ("global", "local", "grand"):
                        add(_make_job(cfg, model_key, cell, "tr", "corner_spec", corner, variation, temp, vop, True))

                    # Iread Global/Local/Grand 1sigma. Grand also supplies SNMR mean/sigma
                    # and the fixed Iread through its first MC sample.
                    for variation in ("global", "local", "grand"):
                        add(_make_job(cfg, model_key, cell, "snmr_iread", "corner_spec", corner, variation, temp, vop, True))

                    # BWRM spec is Grand mean + Grand sigma.
                    add(_make_job(cfg, model_key, cell, "bwrm", "corner_spec", corner, "grand", temp, vop, True))

                    # Fixed cell-current / standby-current components.
                    add(_make_job(cfg, model_key, cell, "iwrite", "corner_spec", corner, "fixed", temp, vop, False, 1))
                    add(_make_job(cfg, model_key, cell, "isb", "corner_spec", corner, "fixed", temp, vop, False, 1))

                    # Retention uses its own default voltage, with optional per-cell override.
                    ret_vop = retention_vop_for_cell(cfg, cell, corner_spec=True)
                    add(_make_job(cfg, model_key, cell, "retention", "corner_spec", corner, "fixed", temp, ret_vop, False, 1))

    return sorted(jobs.values(), key=lambda j: j.run_id)

def generate_jobs(cfg: dict[str, Any], scope: str | None = None) -> list[Job]:
    selected_scope, grand_median = split_job_scope(scope or cfg.get("_job_scope", "all"))
    jobs = _generate_base_jobs(cfg, selected_scope)
    return to_grand_median_jobs(cfg, jobs) if grand_median else jobs


def grand_median_fixed_corners(cfg: dict[str, Any]) -> set[str]:
    """Corners that stay fixed in grand median mode (default TT)."""
    gm = cfg.get("grand_median", {}) or {}
    return {str(c).strip().upper() for c in gm.get("fixed_corners", ["TT"])}


def uses_grand_median(cfg: dict[str, Any], corner: str) -> bool:
    """True when this corner's Fixed values come from the Grand MC median."""
    return str(corner).strip().upper() not in grand_median_fixed_corners(cfg)


def to_grand_median_jobs(cfg: dict[str, Any], jobs: list[Job]) -> list[Job]:
    """Replace fixed (MC=1) jobs by Grand MC jobs at the same condition.

    Corners in `grand_median.fixed_corners` (default TT) keep their fixed jobs.
    Global/Local sigma jobs are unchanged. Purpose is kept, so the calculator still files the value under the same
    KPI; it then takes the Grand MC median (and keeps the first sample for the
    skew report). Grand MC jobs that already exist keep their run IDs, so runs
    shared with the normal modes are reused as they are.
    """
    out: dict[str, Job] = {}
    for job in jobs:
        if not job.mc_enabled and uses_grand_median(cfg, job.corner):
            job = _make_job(cfg, job.model_key, job.cell, job.deck, job.purpose, job.corner,
                            "grand", job.temp, job.vop, True)
        out.setdefault(job.run_id, job)
    return sorted(out.values(), key=lambda j: j.run_id)


def _generate_base_jobs(cfg: dict[str, Any], selected_scope: str) -> list[Job]:
    if selected_scope in {"corner_spec", "corner_spec_full_temp"}:
        return _generate_corner_spec_jobs(cfg, selected_scope)

    model_keys = configured_model_keys(cfg)
    cells = list(cfg["cells"].keys())
    ops = _unique_operating_points(cfg)
    dependency_corners = [str(c) for c in cfg["simulation"]["dependency_corners"]]
    jobs: dict[tuple, Job] = {}

    def add(job: Job) -> None:
        # Purpose is part of the key because calculator semantics differ between fixed summary
        # and normal dependency runs even when the electrical condition is identical.
        key = (job.model_key, job.cell, job.deck, job.purpose, job.corner, job.variation,
               job.temp, job.vop, job.mc_enabled)
        jobs.setdefault(key, job)

    vref = float(cfg["simulation"]["vop"]["reference"])

    for model_key in model_keys:
        for cell in cells:
            # Normal Temp/VOP dependency jobs.
            fixed_tr_enabled = bool(cfg.get("simulation", {}).get("tr_fixed_dependency", {}).get("enabled", True))
            tr_variations = dependency_variations(cfg, "tr")
            snmr_variations = dependency_variations(cfg, "snmr_iread")
            bwrm_variations = dependency_variations(cfg, "bwrm")
            for corner in dependency_corners:
                for temp, vop in ops:
                    for variation in tr_variations:
                        add(_make_job(cfg, model_key, cell, "tr", "dependency", corner, variation, temp, vop, True))
                    for variation in snmr_variations:
                        add(_make_job(cfg, model_key, cell, "snmr_iread", "dependency", corner, variation, temp, vop, True))
                    # Fixed cell read dependency: taken from the Grand MC first sample
                    # when Grand exists, otherwise a dedicated non-MC job.
                    if not fixed_from_grand(cfg, "snmr_iread"):
                        add(_make_job(cfg, model_key, cell, "snmr_iread", "fixed_dependency", corner, "fixed", temp, vop, False, 1))
                    add(_make_job(cfg, model_key, cell, "isb", "fixed_dependency", corner, "fixed", temp, vop, False, 1))
                    if fixed_tr_enabled and not fixed_from_grand(cfg, "tr"):
                        add(_make_job(cfg, model_key, cell, "tr", "fixed_dependency", corner, "fixed", temp, vop, False, 1))
                    for variation in bwrm_variations:
                        add(_make_job(cfg, model_key, cell, "bwrm", "dependency", corner, variation, temp, vop, True))

            # SNMR/BWRM low-V temperature dependency at reference VOP * scale.
            margin_temp = cfg.get("simulation", {}).get("margin_temperature", {})
            if bool(margin_temp.get("enabled", True)):
                margin_vop = vref * float(margin_temp.get("vdd_scale", 0.9))
                for corner in dependency_corners:
                    for temp in cfg["simulation"]["temperature"]["points"]:
                        for deck in ("snmr_iread", "bwrm"):
                            for variation in margin_temperature_variations(cfg, deck):
                                add(_make_job(cfg, model_key, cell, deck, "margin_temp_low_v", corner, variation, float(temp), margin_vop, True))

            # Worst-corner low-V temperature dependency (default SFG+SSG, VOP*0.9).
            worst_temp = cfg.get("simulation", {}).get("worst_margin_temperature", {})
            if bool(worst_temp.get("enabled", True)):
                worst_vop = vref * float(worst_temp.get("vdd_scale", 0.9))
                worst_variation = str(worst_temp.get("variation", "grand")).strip().lower()
                # Iread corners: Grand only (Iread Grand sigma). SNMR corners also get
                # Local so SNMR has Grand mean + Local sigma.
                snmr_corners = {c.upper() for c in worst_margin_snmr_corners(cfg)}
                snmr_vars = [str(v).strip().lower() for v in worst_temp.get("snmr_variations", ["local", "grand"])]
                for worst_corner in worst_margin_corners(cfg):
                    variations = [worst_variation]
                    if worst_corner.upper() in snmr_corners:
                        variations += [v for v in snmr_vars if v not in variations]
                    for variation in variations:
                        for temp in cfg["simulation"]["temperature"]["points"]:
                            add(_make_job(cfg, model_key, cell, "snmr_iread", "worst_margin_temp_low_v",
                                          worst_corner, variation, float(temp), worst_vop, True))
                bwrm_corners = [str(c) for c in worst_temp.get("bwrm_corners", ["SFG"])]
                bwrm_vars = [str(v).strip().lower() for v in worst_temp.get("bwrm_variations", ["local", "grand"])]
                for worst_corner in bwrm_corners:
                    for variation in bwrm_vars:
                        for temp in cfg["simulation"]["temperature"]["points"]:
                            add(_make_job(cfg, model_key, cell, "bwrm", "worst_margin_temp_low_v",
                                          worst_corner, variation, float(temp), worst_vop, True))

            # Vtmm / Abeta are defined at TT + Grand even if another dependency corner is selected.
            # The special TR point (TT / reference temp / reference VOP) also needs Global/Local.
            if "TT" not in dependency_corners:
                tref = float(cfg["simulation"]["temperature"]["reference"])
                for temp, vop in ops:
                    add(_make_job(cfg, model_key, cell, "tr", "mismatch_tt", "TT", "grand", temp, vop, True))
                for variation in ("global", "local"):
                    add(_make_job(cfg, model_key, cell, "tr", "mismatch_tt", "TT", variation, tref, vref, True))

            # KPI summary: nominal fixed Iread.
            iread_cfg = cfg["summary_kpi"]["iread"]
            nominal = iread_cfg["nominal"]
            add(_make_job(
                cfg, model_key, cell, "snmr_iread", "iread_summary_nominal",
                str(nominal["corner"]), "fixed", float(nominal["temperature"]),
                vref * float(nominal.get("vdd_scale", 1.0)), False, 1,
            ))

            # KPI summary: SSG/SFG center + local sigma at the same fixed condition.
            for case_name, case in iread_cfg["sigma_cases"].items():
                corner = str(case["corner"])
                temp = float(case["temperature"])
                vop = vref * float(case.get("vdd_scale", 1.0))
                add(_make_job(cfg, model_key, cell, "snmr_iread", "iread_summary_center", corner, "fixed", temp, vop, False, 1))
                add(_make_job(cfg, model_key, cell, "snmr_iread", "iread_summary_sigma", corner, "local", temp, vop, True))

            # KPI summary ISB points. Identical electrical points are deduplicated automatically.
            seen_isb: set[tuple[str, float, float]] = set()
            for point in cfg["summary_kpi"]["isb"]["points"]:
                corner = str(point["corner"])
                temp = float(point["temperature"])
                vop = vref * float(point.get("vdd_scale", 1.0))
                physical = (corner, temp, vop)
                if physical in seen_isb:
                    continue
                seen_isb.add(physical)
                add(_make_job(cfg, model_key, cell, "isb", "isb_summary", corner, "fixed", temp, vop, False, 1))

            # Retention special KPI: ISB-like standby bias with BL/BLB floating.
            # Keep the original TT points and optionally add hot FFPG points.
            retention_cfg = cfg.get("special_kpi", {}).get("retention", {})
            if bool(retention_cfg.get("enabled", True)):
                ret_vop = retention_vop_for_cell(cfg, cell)
                retention_points: list[tuple[str, float]] = []

                ret_corner = str(retention_cfg.get("corner", "TT"))
                for ret_temp in retention_cfg.get("temperatures", [25, 125, 150]):
                    retention_points.append((ret_corner, float(ret_temp)))

                ffpg_cfg = retention_cfg.get("ffpg", {})
                if bool(ffpg_cfg.get("enabled", True)):
                    ffpg_corner = str(ffpg_cfg.get("corner", "FFPG"))
                    for ret_temp in ffpg_cfg.get("temperatures", [125, 150]):
                        retention_points.append((ffpg_corner, float(ret_temp)))

                for corner, ret_temp in sorted(set(retention_points)):
                    add(_make_job(
                        cfg, model_key, cell, "retention", "retention_special",
                        corner, "fixed", ret_temp, ret_vop, False, 1,
                    ))

    selected = [j for j in jobs.values() if job_matches_scope(j, selected_scope, cfg)]
    return sorted(drop_fixed_iread_summary_covered_by_grand(selected), key=lambda j: j.run_id)


IREAD_SUMMARY_FIXED_PURPOSES = ("iread_summary_nominal", "iread_summary_center")


def _condition_key(job: Job) -> tuple:
    return (job.model_key, job.cell, str(job.corner).upper(), float(job.temp), float(job.vop))


def drop_fixed_iread_summary_covered_by_grand(jobs: list[Job]) -> list[Job]:
    """Remove fixed Iread summary jobs whose value the selected set already has.

    The Grand MC first sample carries no variation and equals the fixed run
    (all corners, G corners included). When a snmr_iread Grand job at the same
    model/cell/corner/temperature/VOP is in the same selection, the calculator
    takes the summary fixed Iread from that job. A mode without such a Grand
    job (e.g. Special alone for the TT nominal point) keeps its fixed job.
    """
    grand = {_condition_key(j) for j in jobs
             if j.deck == "snmr_iread" and j.mc_enabled and j.variation == "grand"
             and j.purpose != "corner_spec"}
    return [j for j in jobs
            if not (j.deck == "snmr_iread" and not j.mc_enabled
                    and j.purpose in IREAD_SUMMARY_FIXED_PURPOSES
                    and _condition_key(j) in grand)]


def iread_summary_fixed_purposes_at(cfg: dict[str, Any], job: Job) -> list[str]:
    """Summary purposes (nominal/center) whose fixed Iread condition equals this job's."""
    iread_cfg = cfg.get("summary_kpi", {}).get("iread", {})
    vref = float(cfg["simulation"]["vop"]["reference"])
    cases = []
    nominal = iread_cfg.get("nominal")
    if nominal:
        cases.append(("iread_summary_nominal", nominal))
    for case in (iread_cfg.get("sigma_cases") or {}).values():
        cases.append(("iread_summary_center", case))
    out: list[str] = []
    for purpose, case in cases:
        corner = str(case["corner"]).upper()
        temp = _clean_number(float(case["temperature"]))
        vop = _clean_number(vref * float(case.get("vdd_scale", 1.0)))
        if (corner == str(job.corner).upper() and abs(temp - float(job.temp)) < 1e-12
                and abs(vop - float(job.vop)) < 1e-12 and purpose not in out):
            out.append(purpose)
    return out
