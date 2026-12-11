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


def _make_job(cfg: dict[str, Any], model_key: str, cell: str, deck: str, purpose: str,
              corner: str, variation: str, temp: float, vop: float,
              mc_enabled: bool, mc_events: int | None = None) -> Job:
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


JOB_SCOPES = ("all", "device", "margin", "special", "corner_spec", "corner_spec_full_temp")


def normalize_job_scope(scope: str | None) -> str:
    value = str(scope or "all").strip().lower()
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
    scope = normalize_job_scope(scope)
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
            "mismatch_tt",
        }:
            return True
        # When TT is already part of the normal dependency set there is no separate
        # mismatch_tt job. Reuse the exact TT/Grand/reference TR run needed for VTMM.
        if cfg is not None and job.deck == "tr" and job.purpose == "dependency":
            tref = float(cfg["simulation"]["temperature"]["reference"])
            vref = float(cfg["simulation"]["vop"]["reference"])
            return (
                job.corner == "TT"
                and job.variation == "grand"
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
                    # Device DC fixed + device variation/mismatch MC.
                    add(_make_job(cfg, model_key, cell, "tr", "corner_spec", corner, "fixed", temp, vop, False, 1))
                    for variation in ("global", "local", "grand"):
                        add(_make_job(cfg, model_key, cell, "tr", "corner_spec", corner, variation, temp, vop, True))

                    # Iread fixed and Global/Local/Grand 1sigma. Grand also supplies SNMR mean/sigma.
                    add(_make_job(cfg, model_key, cell, "snmr_iread", "corner_spec", corner, "fixed", temp, vop, False, 1))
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
    selected_scope = normalize_job_scope(scope or cfg.get("_job_scope", "all"))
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
            for corner in dependency_corners:
                for temp, vop in ops:
                    for variation in ("global", "local", "grand"):
                        add(_make_job(cfg, model_key, cell, "tr", "dependency", corner, variation, temp, vop, True))
                        add(_make_job(cfg, model_key, cell, "snmr_iread", "dependency", corner, variation, temp, vop, True))
                    # Fixed cell read/standby dependency: no Monte Carlo.
                    add(_make_job(cfg, model_key, cell, "snmr_iread", "fixed_dependency", corner, "fixed", temp, vop, False, 1))
                    add(_make_job(cfg, model_key, cell, "isb", "fixed_dependency", corner, "fixed", temp, vop, False, 1))
                    if fixed_tr_enabled:
                        add(_make_job(cfg, model_key, cell, "tr", "fixed_dependency", corner, "fixed", temp, vop, False, 1))
                    add(_make_job(cfg, model_key, cell, "bwrm", "dependency", corner, "grand", temp, vop, True))

            # SNMR/BWRM low-V temperature dependency at reference VOP * scale.
            margin_temp = cfg.get("simulation", {}).get("margin_temperature", {})
            if bool(margin_temp.get("enabled", True)):
                margin_vop = vref * float(margin_temp.get("vdd_scale", 0.9))
                for corner in dependency_corners:
                    for temp in cfg["simulation"]["temperature"]["points"]:
                        add(_make_job(cfg, model_key, cell, "snmr_iread", "margin_temp_low_v", corner, "grand", float(temp), margin_vop, True))
                        add(_make_job(cfg, model_key, cell, "bwrm", "margin_temp_low_v", corner, "grand", float(temp), margin_vop, True))

            # Vtmm / Abeta are defined at TT + Grand even if another dependency corner is selected.
            if "TT" not in dependency_corners:
                for temp, vop in ops:
                    add(_make_job(cfg, model_key, cell, "tr", "mismatch_tt", "TT", "grand", temp, vop, True))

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

    return sorted((j for j in jobs.values() if job_matches_scope(j, selected_scope, cfg)), key=lambda j: j.run_id)
