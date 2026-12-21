from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any
import math
import re

import yaml

from .pdk_metadata import read_pdk_metadata


DEFAULTS: dict[str, Any] = {
    "simulator": {
        "executable": "primesim_sub",
        "version": "",
        "seed": 12345,
        "mc_events": 10000,
        "sigma_ddof": 1,
    },
    "submission": {
        "max_workers": 8,
        "stagger_sec": 0,
    },
    "parsing": {
        "mode": "summary",
        "max_workers": 8,
        "tail_bytes": 2 * 1024 * 1024,
        "write_raw_samples": False,
        "incremental": True,
        "cache_file": ".parsed_cache.json",
    },
    "report_review": {
        "enabled": True,
        "ranking": {"near_zero_fraction": 0.01},
        "trend": {
            "relative_noise_floor": 0.005,
            "jump_slope_ratio": 5.0,
            "jump_fraction_min": 0.45,
            "isolated_deviation_ratio": 1.6,
        },
    },
    # Cross-mode simulation reuse: skip PrimeSim submission when a completed run
    # with an identical effective simulation input already exists (see reuse.py).
    "reuse": {
        "enabled": True,
    },
    # Report preservation: before a stable-path report file is overwritten with
    # different content, the previous version is copied to results/<profile>/<mode>/_archive/.
    "reports": {
        "archive_previous": True,
    },
    "scheduler": {
        "enabled": True,
        "type": "lsf",
        "queue": "pss_short",
        "bjobs_executable": "bjobs",
        "poll_interval_sec": 30,
        "timeout_sec": 0,
        "settle_sec": 2,
        "initial_poll_delay_sec": 2,
        "visibility_timeout_sec": 60,
    },
    # Process-node-wide TR extraction length correction [nm]. Same for HD/HC/ULL.
    "tr": {"deltal_nm": {"PU": 2.0, "PG": 2.0, "PD": 2.0}},
    "comparison": {"baseline": "model_A", "target": "model_B"},
    "simulation": {
        "dependency_corners": ["TT"],
        "temperature": {"reference": 25, "points": [-40, 25, 125, 150]},
        "vop": {"reference": 0.75, "points": [0.4, 0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 1.0, 1.1, 1.2]},
        # SNMR/BWRM also get a low-V temperature dependency at reference VOP * scale.
        "margin_temperature": {
            "enabled": True, "vdd_scale": 0.9,
            # Grand -> mean, Local -> sigma (SNMR and BWRM); Iread sigma from both.
            "variations": {"snmr_iread": ["local", "grand"], "bwrm": ["local", "grand"]},
        },
        # Worst-corner low-V temperature dependency.
        # snmr_iread (Grand): jobs at iread_corners + snmr_corners; Iread is reported
        # only for iread_corners and SNMR only for snmr_corners.
        # bwrm: `bwrm_corners`, Local+Grand (Grand mean, Local sigma).
        "worst_margin_temperature": {
            "enabled": True, "iread_corners": ["SSG", "SFG"], "snmr_corners": ["FSG"],
            "bwrm_corners": ["SFG"], "vdd_scale": 0.9, "variation": "grand",
            "snmr_variations": ["local", "grand"], "bwrm_variations": ["local", "grand"],
        },
        # Fixed (nominal) TR dependency values. When the TR Grand MC job exists at
        # the same condition, its first MC sample (no variation) supplies the fixed
        # values and no separate fixed job is generated.
        "tr_fixed_dependency": {"enabled": True},
        # MC variations generated per deck for the normal Temp/VOP dependency.
        # Fixed tr/snmr_iread dependency jobs are generated only when "grand" is absent.
        "dependency_variations": {
            "tr": ["global", "local", "grand"],
            "snmr_iread": ["global", "local", "grand"],
            "bwrm": ["local", "grand"],
        },
    },
    "corner_spec": {
        "corners": ["TT", "FF", "SS", "FS", "SF", "FFG", "SSG", "FSG", "SFG", "FFPG", "SSPG"],
        "temperature": 25,
        "full_temperatures": [-40, 25, 125, 150],
        "vop": 0.75,
        "retention_vop": 0.52,
    },
    # Grand median option: corners listed here keep their fixed jobs and
    # first-sample Fixed values; every other corner runs Grand MC median.
    "grand_median": {
        "fixed_corners": ["TT"],
    },
    "variation": {
        "global": {"mc_global": 1, "local_rdf": 0, "local_geo": 0},
        "local": {"mc_global": 0, "local_rdf": 1, "local_geo": 1},
        "grand": {"mc_global": 1, "local_rdf": 1, "local_geo": 1},
    },
    "defaults": {
        "VTMSKEW": 0,
        "VTSGSKEW": 1,
        "VTSLSKEW": 1,
        "MOMSKEW": 1,
        "offset": 0,
        "TONSKEW": 0,
        "TOPSKEW": 0,
        "variableAvt": 0,
    },
    # Kept for backward-compatible special_report.csv.
    "special_kpi": {
        "iread_worst": {"corner": "SSG", "temperature": -40, "vdd_scale": 0.9, "sigma_multiplier": 6},
        "leakage_worst": {"corner": "FFPG", "temperatures": [125, 150], "vdd_scale": 1.1},
        "snmr_low_v": {"corner": "TT", "temperatures": [125, 150], "vdd_scale": 0.9},
        "bwrm_low_v": {"corner": "TT", "temperature": -40, "vdd_scale": 0.9},
    },
    # Compact management KPI table requested for model-update review.
    "summary_kpi": {
        "iread": {
            "nominal": {"corner": "TT", "temperature": 25, "vdd_scale": 1.0},
            "sigma_cases": {
                "SSG": {"corner": "SSG", "temperature": -40, "vdd_scale": 0.9},
                "SFG": {"corner": "SFG", "temperature": -40, "vdd_scale": 0.9},
            },
            "sigma_multipliers": [3, 6],
        },
        "isb": {
            "points": [
                {"id": "TT_25_VOP", "corner": "TT", "temperature": 25, "vdd_scale": 1.0, "label": "Isb, TT/25C/Vop"},
                {"id": "TT_125_VOP", "corner": "TT", "temperature": 125, "vdd_scale": 1.0, "label": "Isb, TT/125C/Vop"},
                {"id": "TT_150_VOP_AG1", "corner": "TT", "temperature": 150, "vdd_scale": 1.0, "label": "Isb, TT/150C/Vop, AG1", "tag": "AG1"},
                {"id": "FFPG_25_VOP", "corner": "FFPG", "temperature": 25, "vdd_scale": 1.0, "label": "Isb, FFPG/25C/Vop"},
                {"id": "FFPG_125_VOP", "corner": "FFPG", "temperature": 125, "vdd_scale": 1.0, "label": "Isb, FFPG/125C/Vop"},
                {"id": "FFPG_150_VOP", "corner": "FFPG", "temperature": 150, "vdd_scale": 1.0, "label": "Isb, FFPG/150C/Vop"},
                {"id": "FFPG_125_VOP_P10", "corner": "FFPG", "temperature": 125, "vdd_scale": 1.1, "label": "Isb, FFPG/125C/Vop+10%"},
                {"id": "FFPG_150_VOP_P10", "corner": "FFPG", "temperature": 150, "vdd_scale": 1.1, "label": "Isb, FFPG/150C/Vop+10%"},
            ]
        },
        "vtmm": {
            "source": "sat",  # sat -> Vtmm_sat, lin -> Vtmm_lin
            "corner": "TT",
            "temperature": 25,
            "vdd_scale": 1.0,
        },
        "cv_i": {
            "voltage_v": 0.1,
            "rpb_count": 256,
            # User input capacitance per RPB [fF]. Prefer cell-specific values.
            # Either use a scalar or a mapping such as {HD: 8.5, HC: 7.2}.
            "capacitance_ff": {},
        },
    },
}


def _merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for k, v in overlay.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = deepcopy(v)
    return out


def load_config(
    path: str | Path,
    *,
    workspace_root: str | Path | None = None,
    resource_root: str | Path | None = None,
) -> dict[str, Any]:
    path = Path(path).expanduser().resolve()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cfg = _merge(DEFAULTS, raw)
    cfg["_config_path"] = str(path)
    cfg["_workspace_root"] = str(Path(workspace_root or Path.cwd()).expanduser().resolve())
    cfg["_resource_root"] = str(
        Path(resource_root).expanduser().resolve()
        if resource_root is not None
        else Path(__file__).resolve().parents[2]
    )
    profile_id = str(cfg.get("profile", {}).get("id") or path.stem)
    profile_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", profile_id).strip("._") or "default"
    cfg["_profile_id"] = profile_id
    validate_config(cfg)
    # Resolve PDK provenance once during config loading; no GUI dependency.
    # Missing/unreadable remote libraries are allowed during planning/precheck.
    for key in configured_model_keys(cfg):
        cfg["models"][key].update(read_pdk_metadata(
            str(cfg["models"][key].get("spice_lib") or ""), base_dir=path.parent
        ))
    return cfg


def target_model_key(cfg: dict[str, Any]) -> str | None:
    """Return the configured comparison target, or None for single-model mode.

    A blank/missing target model block (e.g. ``BB:`` or ``BB: {}``)
    intentionally switches the workflow to single-model extraction/reporting.
    """
    target = str(cfg.get("comparison", {}).get("target") or "").strip()
    if not target:
        return None
    model = cfg.get("models", {}).get(target)
    if not isinstance(model, dict):
        return None
    if not str(model.get("spice_lib") or "").strip():
        return None
    return target


def configured_model_keys(cfg: dict[str, Any]) -> list[str]:
    baseline = str(cfg.get("comparison", {}).get("baseline") or "").strip()
    keys = [baseline] if baseline else []
    target = target_model_key(cfg)
    if target and target != baseline:
        keys.append(target)
    return keys


def is_comparison_mode(cfg: dict[str, Any]) -> bool:
    return len(configured_model_keys(cfg)) > 1


def validate_config(cfg: dict[str, Any]) -> None:
    for key in ("models", "cells"):
        if key not in cfg or not cfg[key]:
            raise ValueError(f"Missing required config section: {key}")
    baseline = str(cfg.get("comparison", {}).get("baseline") or "").strip()
    if not baseline or baseline not in cfg["models"] or not isinstance(cfg["models"].get(baseline), dict):
        raise ValueError(f"comparison baseline references unknown/blank model: {baseline or '<blank>'}")
    if not str(cfg["models"][baseline].get("spice_lib") or "").strip():
        raise ValueError(f"models.{baseline}.spice_lib is required")
    # The target is optional. A missing/blank model block means single-model mode.
    # If a target has a spice_lib, it is treated as a normal comparison model.
    target = target_model_key(cfg)
    for cell_name, cell in cfg["cells"].items():
        for dev in ("PU", "PG", "PD"):
            if dev not in cell:
                raise ValueError(f"cells.{cell_name}.{dev} is required")
            for p in ("spice_model_1", "spice_model_2", "W", "L", "nfin"):
                if p not in cell[dev]:
                    raise ValueError(f"cells.{cell_name}.{dev}.{p} is required")
    seed = int(cfg["simulator"]["seed"])
    if not 1 <= seed <= 259200:
        raise ValueError("simulator.seed must be between 1 and 259200 for .OPTION SEED")
    workers = int(cfg.get("submission", {}).get("max_workers", 8))
    if workers < 1:
        raise ValueError("submission.max_workers must be >= 1")
    # Only the cells listed under `cells` are simulated. Per-cell entries for
    # other cells (e.g. cell_vop: {ULL: 0.50} in an HD/HC-only profile) are
    # ignored here and reported as a precheck WARN by unused_cell_entries(),
    # so a misspelling (cell_vop: {UL: 0.50}) is still visible.
    retention_cfg = cfg.get("special_kpi", {}).get("retention", {})
    per_cell_vop = retention_cfg.get("cell_vop") or {}
    if not isinstance(per_cell_vop, dict):
        raise ValueError("special_kpi.retention.cell_vop must be a mapping of cell names to VOP values")
    for cell_name, value in per_cell_vop.items():
        if cell_name not in cfg["cells"]:
            continue
        try:
            vop_value = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"special_kpi.retention.cell_vop.{cell_name} must be a positive voltage") from exc
        if not math.isfinite(vop_value) or vop_value <= 0:
            raise ValueError(f"special_kpi.retention.cell_vop.{cell_name} must be a positive finite voltage")
    # TR length correction is a node/profile setting, not a cell setting.
    # Defaults are merged into older YAML profiles for backward compatibility.
    tr_cfg = cfg.get("tr")
    if not isinstance(tr_cfg, dict):
        raise ValueError("tr must be a mapping with deltal_nm settings")
    delta_cfg = tr_cfg.get("deltal_nm")
    if not isinstance(delta_cfg, dict):
        raise ValueError("tr.deltal_nm must map PU/PG/PD to length values in nm")
    for dev in ("PU", "PG", "PD"):
        try:
            delta_nm = float(delta_cfg[dev])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"tr.deltal_nm.{dev} must be a non-negative number (nm)") from exc
        if not math.isfinite(delta_nm) or delta_nm < 0:
            raise ValueError(f"tr.deltal_nm.{dev} must be a finite, non-negative number (nm)")
    # The constant-current VT measurement divides by (L - Delta-L).
    # Reject nonphysical corrected lengths when L is numerically configured;
    # placeholder strings are detected by unconfigured_fields() before running.
    for cell_name, cell in cfg["cells"].items():
        for dev in ("PU", "PG", "PD"):
            try:
                length_nm = float(cell[dev]["L"])
            except (ValueError, TypeError):
                continue
            if math.isfinite(length_nm) and length_nm <= float(delta_cfg[dev]):
                raise ValueError(
                    f"cells.{cell_name}.{dev}.L ({length_nm:g} nm) must exceed "
                    f"tr.deltal_nm.{dev} ({float(delta_cfg[dev]):g} nm)"
                )
    vtmm_source = str(cfg.get("summary_kpi", {}).get("vtmm", {}).get("source", "sat")).lower()
    if vtmm_source not in {"sat", "lin"}:
        raise ValueError("summary_kpi.vtmm.source must be 'sat' or 'lin'")


def unused_cell_entries(cfg: dict[str, Any]) -> list[str]:
    """Config paths of per-cell settings whose cell is not listed under `cells`.

    These entries are ignored by the engine (the run covers exactly the
    configured cells); precheck reports them so typos stay visible.
    """
    cells = set(cfg.get("cells") or {})
    found: list[str] = []

    def scan(prefix: str, mapping: Any) -> None:
        if isinstance(mapping, dict):
            found.extend(f"{prefix}.{name}" for name in mapping if name not in cells)

    scan("special_kpi.retention.cell_vop", cfg.get("special_kpi", {}).get("retention", {}).get("cell_vop"))
    scan("summary_kpi.cv_i.capacitance_ff", cfg.get("summary_kpi", {}).get("cv_i", {}).get("capacitance_ff"))
    for model_key, model in (cfg.get("models") or {}).items():
        if isinstance(model, dict):
            scan(f"models.{model_key}.cell_overrides", model.get("cell_overrides"))
    return found


def effective_cell_cfg(cfg: dict[str, Any], model_key: str, cell_name: str) -> dict[str, Any]:
    cell = deepcopy(cfg["cells"][cell_name])
    overrides = cfg["models"][model_key].get("cell_overrides", {}).get(cell_name, {})
    return _merge(cell, overrides)


def retention_vop_for_cell(cfg: dict[str, Any], cell_name: str, *, corner_spec: bool = False) -> float:
    """Resolve the Retention voltage for a cell, with a per-cell override.

    cell_vop overrides apply to both Special Retention and Corner Spec. Without
    an override, preserve each mode's existing default (retention.vop for
    Special, corner_spec.retention_vop for Corner Spec).
    """
    retention_cfg = cfg.get("special_kpi", {}).get("retention", {})
    overrides = retention_cfg.get("cell_vop", {}) or {}
    if isinstance(overrides, dict) and cell_name in overrides:
        return float(overrides[cell_name])
    default_vop = retention_cfg.get("vop", 0.52)
    if corner_spec:
        default_vop = cfg.get("corner_spec", {}).get("retention_vop", default_vop)
    return float(default_vop)


def capacitance_ff_for_cell(cfg: dict[str, Any], cell_name: str) -> float | None:
    raw = cfg.get("summary_kpi", {}).get("cv_i", {}).get("capacitance_ff")
    if isinstance(raw, dict):
        raw = raw.get(cell_name)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def unconfigured_fields(cfg: dict[str, Any]) -> list[str]:
    """Return obvious example/sentinel values that should be edited before a real run."""
    issues: list[str] = []
    version = str(cfg.get("simulator", {}).get("version", ""))
    if (not version or "*" in version or version.startswith(("YOUR_", "REPLACE_", "CHANGE_ME"))):
        issues.append("simulator.version")
    for model_key in configured_model_keys(cfg):
        lib = str(cfg["models"][model_key].get("spice_lib", ""))
        if (not lib or "*" in lib or lib.startswith(("/path/to/", "REPLACE_", "YOUR_", "CHANGE_ME"))):
            issues.append(f"models.{model_key}.spice_lib")
    sentinel_models = {
        "PU_HD_MODEL1", "PU_HD_MODEL2", "PG_HD_MODEL1", "PG_HD_MODEL2", "PD_HD_MODEL1", "PD_HD_MODEL2",
        "PU_HC_MODEL1", "PU_HC_MODEL2", "PG_HC_MODEL1", "PG_HC_MODEL2", "PD_HC_MODEL1", "PD_HC_MODEL2",
    }
    for cell_name, cell in cfg["cells"].items():
        for dev in ("PU", "PG", "PD"):
            for p in ("spice_model_1", "spice_model_2"):
                val = str(cell[dev][p])
                if not val or "*" in val or val.startswith(("REPLACE_", "YOUR_", "CHANGE_ME")) or val in sentinel_models:
                    issues.append(f"cells.{cell_name}.{dev}.{p}")
            for p in ("W", "L", "nfin"):
                try:
                    number = float(cell[dev][p])
                    if not math.isfinite(number) or number <= 0 or (p == "nfin" and not number.is_integer()):
                        issues.append(f"cells.{cell_name}.{dev}.{p}")
                except (TypeError, ValueError, KeyError):
                    issues.append(f"cells.{cell_name}.{dev}.{p}")
        if capacitance_ff_for_cell(cfg, cell_name) is None:
            issues.append(f"summary_kpi.cv_i.capacitance_ff.{cell_name}")
    return issues
