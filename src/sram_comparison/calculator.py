from __future__ import annotations

import math
import statistics
from collections import defaultdict
from typing import Any

from .config import capacitance_ff_for_cell
from .models import KPIRecord, ParsedRun
from .kpi_registry import (
    TR_DEVICE_MEASURES, TR_LEAKAGE_MEASURES, MISMATCH_MEASURES,
    STANDBY_MEASURES, RETENTION_MEASURES, CELL_MEASURES, item_definition,
    CATEGORY_DEVICE_DC, CATEGORY_DEVICE_VARIATION, CATEGORY_LEAKAGE,
    CATEGORY_CELL_CURRENT, CATEGORY_CELL_CURRENT_VARIATION, CATEGORY_STANDBY,
    CATEGORY_RETENTION, CATEGORY_MARGIN, CATEGORY_MISMATCH,
)

# Compatibility aliases for older imports/tests. The definitions now live in
# kpi_registry.py and are shared by calculation, reporting and pre-check.
TR_MAP = TR_DEVICE_MEASURES
TR_FIXED_EXTRA_MAP = TR_LEAKAGE_MEASURES
MISMATCH_MAP = MISMATCH_MEASURES
STANDBY_MAP = STANDBY_MEASURES
RETENTION_MAP = RETENTION_MEASURES


def _clean(values: list[float]) -> list[float]:
    return [v for v in values if isinstance(v, (int, float)) and math.isfinite(v)]


def sigma(values: list[float], ddof: int = 1) -> float:
    vals = _clean(values)
    if len(vals) <= ddof:
        return math.nan
    avg = statistics.fmean(vals)
    return math.sqrt(sum((x - avg) ** 2 for x in vals) / (len(vals) - ddof))


def mean(values: list[float]) -> float:
    vals = _clean(values)
    return statistics.fmean(vals) if vals else math.nan


def fixed(values: list[float]) -> float:
    vals = _clean(values)
    return vals[0] if vals else math.nan




def _prime_stat(parsed: ParsedRun, measure: str, statistic: str) -> float:
    value = parsed.statistics.get(measure, {}).get(statistic)
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    return math.nan


def run_sigma(parsed: ParsedRun, measure: str, ddof: int = 1) -> float:
    # Fast path: use PrimeSim's own Monte Carlo std row. If unavailable,
    # fall back to Python calculation over full samples.
    v = _prime_stat(parsed, measure, "std")
    return v if math.isfinite(v) else sigma(parsed.measures.get(measure, []), ddof)


def run_mean(parsed: ParsedRun, measure: str) -> float:
    v = _prime_stat(parsed, measure, "avg")
    return v if math.isfinite(v) else mean(parsed.measures.get(measure, []))


def run_fixed(parsed: ParsedRun, measure: str) -> float:
    return fixed(parsed.measures.get(measure, []))


def run_nominal(parsed: ParsedRun, measure: str) -> float:
    """First MC sample (no variation) of an MC run; equals the fixed run value."""
    v = _prime_stat(parsed, measure, "nominal")
    if math.isfinite(v):
        return v
    values = parsed.measures.get(measure, [])
    if values and isinstance(values[0], (int, float)) and math.isfinite(values[0]):
        return float(values[0])
    return math.nan


def _fixed_from_grand(cfg: dict[str, Any], deck: str) -> bool:
    from .job_generator import fixed_from_grand
    return fixed_from_grand(cfg, deck)


def _record(run: ParsedRun, item: str, device: str, category: str, statistic: str,
            value: float, unit_si: str, source: str, purpose: str | None = None) -> KPIRecord:
    j = run.job
    return KPIRecord(
        model_key=j.model_key, model_name=j.model_name, cell=j.cell,
        item=item, device=device, category=category, statistic=statistic,
        corner=j.corner, temp=j.temp, vop=j.vop, value_si=value,
        unit_si=unit_si, source_measure=source, purpose=purpose or j.purpose,
        pdk_node=j.pdk_node, pdk_platform=j.pdk_platform, pdk_version=j.pdk_version,
        pdk_full_version=j.pdk_full_version, pdk_status=j.pdk_status,
    )


def calculate_run_kpis(parsed: ParsedRun, cfg: dict[str, Any]) -> list[KPIRecord]:
    if parsed.status != "PASS":
        return []
    j = parsed.job
    ddof = int(cfg["simulator"].get("sigma_ddof", 1))
    out: list[KPIRecord] = []

    if j.deck == "tr":
        if j.purpose == "corner_spec":
            if not j.mc_enabled:
                for item, devices in TR_MAP.items():
                    for dev, meas in devices.items():
                        out.append(_record(parsed, item, dev, CATEGORY_DEVICE_DC, "Fixed", run_fixed(parsed, meas),
                                           (item_definition(item).unit_si if item_definition(item) else ("V" if item.startswith("Vt") else "A")), meas))
                for item, devices in TR_FIXED_EXTRA_MAP.items():
                    for dev, meas in devices.items():
                        out.append(_record(parsed, item, dev, CATEGORY_LEAKAGE, "Fixed", run_fixed(parsed, meas), "A", meas))
            else:
                stat = f"{j.variation.capitalize()} 1sigma"
                for item, devices in TR_MAP.items():
                    for dev, meas in devices.items():
                        out.append(_record(parsed, item, dev, CATEGORY_DEVICE_VARIATION, stat, run_sigma(parsed, meas, ddof),
                                           (item_definition(item).unit_si if item_definition(item) else ("V" if item.startswith("Vt") else "A")), meas))
                if j.variation == "grand":
                    for item, devices in MISMATCH_MAP.items():
                        for dev, meas in devices.items():
                            unit = item_definition(item).unit_si if item_definition(item) else ("V" if item.startswith("Vtmm") else "ratio")
                            out.append(_record(parsed, item, dev, CATEGORY_MISMATCH, "Grand 1sigma",
                                               run_sigma(parsed, meas, ddof), unit, meas))
                    # Fixed device DC / leakage from the Grand MC first sample (no variation);
                    # Corner Spec has no separate fixed TR job.
                    for item, devices in TR_MAP.items():
                        for dev, meas in devices.items():
                            out.append(_record(parsed, item, dev, CATEGORY_DEVICE_DC, "Fixed", run_nominal(parsed, meas),
                                               (item_definition(item).unit_si if item_definition(item) else ("V" if item.startswith("Vt") else "A")),
                                               f"{meas}@mc_first"))
                    for item, devices in TR_FIXED_EXTRA_MAP.items():
                        for dev, meas in devices.items():
                            out.append(_record(parsed, item, dev, CATEGORY_LEAKAGE, "Fixed", run_nominal(parsed, meas), "A",
                                               f"{meas}@mc_first"))
        elif j.purpose == "fixed_dependency" or not j.mc_enabled:
            # Fixed-corner absolute-value dependency. Preserve raw sign here;
            # report conventions (e.g. PU Vt magnitude) are applied downstream.
            for item, devices in TR_MAP.items():
                for dev, meas in devices.items():
                    out.append(_record(parsed, item, dev, "Fixed", "fixed", run_fixed(parsed, meas),
                                       (item_definition(item).unit_si if item_definition(item) else ("V" if item.startswith("Vt") else "A")), meas))
            for item, devices in TR_FIXED_EXTRA_MAP.items():
                for dev, meas in devices.items():
                    out.append(_record(parsed, item, dev, "Fixed", "fixed", run_fixed(parsed, meas), "A", meas))
        else:
            for item, devices in TR_MAP.items():
                for dev, meas in devices.items():
                    out.append(_record(parsed, item, dev, j.variation.capitalize(), "sigma", run_sigma(parsed, meas, ddof),
                                       (item_definition(item).unit_si if item_definition(item) else ("V" if item.startswith("Vt") else "A")), meas))
            # Mismatch KPI is defined only at TT + Grand for the normal dependency flow.
            if j.corner == "TT" and j.variation == "grand":
                for item, devices in MISMATCH_MAP.items():
                    for dev, meas in devices.items():
                        unit = item_definition(item).unit_si if item_definition(item) else ("V" if item.startswith("Vtmm") else "ratio")
                        out.append(_record(parsed, item, dev, "Grand", "sigma", run_sigma(parsed, meas, ddof), unit, meas))
            # Fixed dependency values from the Grand MC first sample (no variation).
            if (j.purpose == "dependency" and j.variation == "grand" and _fixed_from_grand(cfg, "tr")
                    and bool(cfg.get("simulation", {}).get("tr_fixed_dependency", {}).get("enabled", True))):
                for item, devices in TR_MAP.items():
                    for dev, meas in devices.items():
                        out.append(_record(parsed, item, dev, "Fixed", "fixed", run_nominal(parsed, meas),
                                           (item_definition(item).unit_si if item_definition(item) else ("V" if item.startswith("Vt") else "A")),
                                           f"{meas}@mc_first", purpose="fixed_dependency"))
                for item, devices in TR_FIXED_EXTRA_MAP.items():
                    for dev, meas in devices.items():
                        out.append(_record(parsed, item, dev, "Fixed", "fixed", run_nominal(parsed, meas), "A",
                                           f"{meas}@mc_first", purpose="fixed_dependency"))

    elif j.deck == "snmr_iread":
        meas = CELL_MEASURES["Iread"]
        if j.purpose == "corner_spec":
            if not j.mc_enabled:
                out.append(_record(parsed, "Iread", "CELL", CATEGORY_CELL_CURRENT, "Fixed",
                                   abs(run_fixed(parsed, meas)), "A", meas))
            else:
                stat = f"{j.variation.capitalize()} 1sigma"
                out.append(_record(parsed, "Iread", "CELL", CATEGORY_CELL_CURRENT_VARIATION, stat,
                                   abs(run_sigma(parsed, meas, ddof)), "A", meas))
                if j.variation == "grand":
                    # Fixed Iread from the Grand MC first sample; no separate fixed job.
                    out.append(_record(parsed, "Iread", "CELL", CATEGORY_CELL_CURRENT, "Fixed",
                                       abs(run_nominal(parsed, meas)), "A", f"{meas}@mc_first"))
                    snmr = CELL_MEASURES["SNMR"]
                    out.append(_record(parsed, "SNMR", "CELL", CATEGORY_MARGIN, "Grand Mean",
                                       run_mean(parsed, snmr), "V", snmr))
                    out.append(_record(parsed, "SNMR", "CELL", CATEGORY_MARGIN, "Grand 1sigma",
                                       run_sigma(parsed, snmr, ddof), "V", snmr))
        elif j.purpose == "fixed_dependency" and not j.mc_enabled:
            out.append(_record(parsed, "Iread", "CELL", "Fixed", "fixed",
                               abs(run_fixed(parsed, meas)), "A", meas))
        elif j.purpose in {"iread_summary_nominal", "iread_summary_center"}:
            # Iread sign depends on current-direction convention in the deck/model.
            # Keep raw PrimeSim data signed, but normalize the KPI magnitude here.
            out.append(_record(parsed, "Iread_Fixed", "CELL", "Summary", "fixed",
                               abs(run_fixed(parsed, meas)), "A", meas))
        elif j.purpose == "iread_summary_sigma":
            out.append(_record(parsed, "Iread_Sigma", "CELL", "Summary", "sigma",
                               abs(run_sigma(parsed, meas, ddof)), "A", meas))
        else:
            iread_allowed = snmr_allowed = True
            if j.purpose == "worst_margin_temp_low_v":
                from .job_generator import worst_margin_iread_corners, worst_margin_snmr_corners
                corner = str(j.corner).upper()
                iread_allowed = corner in {c.upper() for c in worst_margin_iread_corners(cfg)}
                snmr_allowed = corner in {c.upper() for c in worst_margin_snmr_corners(cfg)}
            if iread_allowed:
                out.append(_record(parsed, "Iread", "CELL", j.variation.capitalize(), "sigma",
                                   abs(run_sigma(parsed, meas, ddof)), "A", meas))
            # SNMR: mean from Grand MC, sigma from Local MC. Global is used for Iread only.
            meas2 = CELL_MEASURES["SNMR"]
            if not snmr_allowed:
                pass
            elif j.variation == "grand":
                out.append(_record(parsed, "SNMR", "CELL", "Grand", "mean",
                                   run_mean(parsed, meas2), "V", meas2))
            elif j.variation == "local":
                out.append(_record(parsed, "SNMR", "CELL", "Local", "sigma",
                                   run_sigma(parsed, meas2, ddof), "V", meas2))
            # Summary fixed Iread (TT nominal, SSG/SFG center) from the Grand MC first
            # sample at the same condition; the fixed summary job is then not generated.
            if j.variation == "grand" and j.mc_enabled:
                from .job_generator import iread_summary_fixed_purposes_at
                for summary_purpose in iread_summary_fixed_purposes_at(cfg, j):
                    out.append(_record(parsed, "Iread_Fixed", "CELL", "Summary", "fixed",
                                       abs(run_nominal(parsed, meas)), "A", f"{meas}@mc_first",
                                       purpose=summary_purpose))
            # Fixed Iread dependency from the Grand MC first sample (no variation).
            if j.purpose == "dependency" and j.variation == "grand" and _fixed_from_grand(cfg, "snmr_iread"):
                out.append(_record(parsed, "Iread", "CELL", "Fixed", "fixed",
                                   abs(run_nominal(parsed, meas)), "A", f"{meas}@mc_first",
                                   purpose="fixed_dependency"))

    elif j.deck == "bwrm" and j.purpose == "corner_spec" and j.variation == "grand":
        meas = CELL_MEASURES["BWRM"]
        out.append(_record(parsed, "BWRM", "CELL", CATEGORY_MARGIN, "Grand Mean", run_mean(parsed, meas), "V", meas))
        out.append(_record(parsed, "BWRM", "CELL", CATEGORY_MARGIN, "Grand 1sigma", run_sigma(parsed, meas, ddof), "V", meas))

    elif j.deck == "bwrm" and j.purpose != "corner_spec" and j.mc_enabled:
        # BWRM: mean from Grand MC, sigma from Local MC.
        meas = CELL_MEASURES["BWRM"]
        if j.variation == "grand":
            out.append(_record(parsed, "BWRM", "CELL", "Grand", "mean",
                               run_mean(parsed, meas), "V", meas))
        elif j.variation == "local":
            out.append(_record(parsed, "BWRM", "CELL", "Local", "sigma",
                               run_sigma(parsed, meas, ddof), "V", meas))

    elif j.deck == "retention" and j.purpose == "corner_spec":
        for item, meas in RETENTION_MAP.items():
            out.append(_record(parsed, item, "CELL", CATEGORY_RETENTION, "Fixed", run_fixed(parsed, meas), "A", meas))

    elif j.deck == "retention" and j.purpose == "retention_special":
        meas = "retention"
        val = run_fixed(parsed, meas)
        out.append(_record(parsed, "Retention", "CELL", "Special", "fixed", val, "A", meas))

    elif j.deck == "iwrite" and j.purpose == "corner_spec":
        meas = CELL_MEASURES["Iwrite"]
        out.append(_record(parsed, "Iwrite", "CELL", CATEGORY_CELL_CURRENT, "Fixed", abs(run_fixed(parsed, meas)), "A", meas))

    elif j.deck == "isb" and j.purpose == "corner_spec":
        for item, meas in STANDBY_MAP.items():
            out.append(_record(parsed, item, "CELL", CATEGORY_STANDBY, "Fixed", run_fixed(parsed, meas), "A", meas))

    elif j.deck == "isb" and j.purpose == "fixed_dependency" and not j.mc_enabled:
        meas = STANDBY_MAP["Istby"]
        out.append(_record(parsed, "Istby", "CELL", "Fixed", "fixed",
                           run_fixed(parsed, meas), "A", meas))

    elif j.deck == "isb" and j.purpose == "isb_summary":
        meas = "isb"
        val = run_fixed(parsed, meas)
        out.append(_record(parsed, "Isb", "CELL", "Summary", "fixed", val, "A", meas))

        # Preserve legacy special_report KPI for FFPG Vop+10% / 125,150C.
        lw = cfg.get("special_kpi", {}).get("leakage_worst", {})
        vref = float(cfg["simulation"]["vop"]["reference"])
        lvop = vref * float(lw.get("vdd_scale", 1.1))
        if (j.corner == str(lw.get("corner", "FFPG"))
                and any(abs(j.temp - float(t)) < 1e-12 for t in lw.get("temperatures", [125, 150]))
                and abs(j.vop - lvop) < 1e-12):
            out.append(_record(parsed, "Leakage_Worst", "CELL", "Special", "fixed", val, "A", meas))
    return out



def expected_measures_for_job(job) -> list[str]:
    """Return the minimum raw measures required to produce KPIs for one job.

    This is used by parse diagnostics only; it does not change KPI calculation.
    """
    if job.deck == "tr":
        names = [m for devices in TR_MAP.values() for m in devices.values()]
        if job.purpose in {"fixed_dependency", "corner_spec"} and not job.mc_enabled:
            names.extend(m for devices in TR_FIXED_EXTRA_MAP.values() for m in devices.values())
        elif (job.purpose == "corner_spec" and job.variation == "grand") or (job.corner == "TT" and job.variation == "grand"):
            names.extend(m for devices in MISMATCH_MAP.values() for m in devices.values())
        if job.purpose == "corner_spec" and job.variation == "grand":
            # Fixed leakage values come from the Grand first sample.
            names.extend(m for devices in TR_FIXED_EXTRA_MAP.values() for m in devices.values())
        if job.purpose == "dependency" and job.variation == "grand":
            # Grand also supplies fixed leakage values through its first MC sample.
            names.extend(m for devices in TR_FIXED_EXTRA_MAP.values() for m in devices.values())
        return sorted(set(names))
    if job.deck == "snmr_iread":
        names = [CELL_MEASURES["Iread"]]
        worst_iread_only = False
        if job.purpose == "worst_margin_temp_low_v":
            from .job_generator import worst_margin_snmr_corners
            worst_iread_only = str(job.corner).upper() not in {c.upper() for c in worst_margin_snmr_corners({})}
        if (job.mc_enabled and job.purpose not in {"corner_spec", "iread_summary_sigma"}
                and job.variation in {"local", "grand"} and not worst_iread_only) or (job.purpose == "corner_spec" and job.variation == "grand"):
            names.append(CELL_MEASURES["SNMR"])
        return names
    if job.deck == "bwrm":
        return [CELL_MEASURES["BWRM"]]
    if job.deck == "isb":
        if job.purpose == "corner_spec":
            return sorted(set(STANDBY_MAP.values()))
        return ["isb"]
    if job.deck == "retention":
        if job.purpose == "corner_spec":
            return sorted(set(RETENTION_MAP.values()))
        return ["retention"]
    if job.deck == "iwrite":
        return [CELL_MEASURES["Iwrite"]]
    return []

def add_derived_special(records: list[KPIRecord], cfg: dict[str, Any]) -> list[KPIRecord]:
    out = list(records)

    # Pair fixed Iread with local 1-sigma by exact condition for SSG/SFG summary cases.
    summary_groups: dict[tuple, dict[str, KPIRecord]] = defaultdict(dict)
    for r in records:
        if r.category != "Summary" or r.item not in {"Iread_Fixed", "Iread_Sigma"}:
            continue
        key = (r.model_key, r.cell, r.corner, r.temp, r.vop)
        summary_groups[key][r.item] = r

    multipliers = [float(x) for x in cfg["summary_kpi"]["iread"].get("sigma_multipliers", [3, 6])]
    derived_by_key: dict[tuple, dict[float, KPIRecord]] = defaultdict(dict)
    for key, group in summary_groups.items():
        center = group.get("Iread_Fixed")
        sig = group.get("Iread_Sigma")
        if not center or not sig:
            continue
        # Defensive normalization for old KPI CSVs created before Iread ABS convention.
        center_mag = abs(center.value_si)
        sigma_mag = abs(sig.value_si)
        for mult in multipliers:
            label = f"Iread_Minus{mult:g}Sigma"
            rec = KPIRecord(
                model_key=center.model_key, model_name=center.model_name, cell=center.cell,
                item=label, device="CELL", category="Summary", statistic="calculated",
                corner=center.corner, temp=center.temp, vop=center.vop,
                value_si=center_mag - mult * sigma_mag, unit_si="A",
                source_measure=f"Iread_Fixed-{mult:g}*Iread_Sigma", purpose="iread_summary",
            )
            out.append(rec)
            derived_by_key[key][mult] = rec

    # Backward-compatible Special SSG center / local sigma / 6-sigma rows.
    iw = cfg.get("special_kpi", {}).get("iread_worst", {})
    vref = float(cfg["simulation"]["vop"]["reference"])
    iw_corner = str(iw.get("corner", "SSG"))
    iw_temp = float(iw.get("temperature", -40))
    iw_vop = vref * float(iw.get("vdd_scale", 0.9))
    iw_mult = float(iw.get("sigma_multiplier", 6))
    for key, group in summary_groups.items():
        model_key, cell, corner, temp, vop = key
        if corner != iw_corner or abs(temp - iw_temp) > 1e-12 or abs(vop - iw_vop) > 1e-12:
            continue
        center = group.get("Iread_Fixed")
        sig = group.get("Iread_Sigma")
        if not center or not sig:
            continue
        center_mag = abs(center.value_si)
        sigma_mag = abs(sig.value_si)
        out.extend([
            KPIRecord(center.model_key, center.model_name, center.cell, "Iread_Center", "CELL", "Special", "fixed",
                      center.corner, center.temp, center.vop, center_mag, "A", center.source_measure, "iread_worst"),
            KPIRecord(sig.model_key, sig.model_name, sig.cell, "Iread_LocalSigma", "CELL", "Special", "sigma",
                      sig.corner, sig.temp, sig.vop, sigma_mag, "A", sig.source_measure, "iread_worst"),
        ])
        worst = center_mag - iw_mult * sigma_mag
        out.append(KPIRecord(
            center.model_key, center.model_name, center.cell, "Iread_Worst", "CELL", "Special", "calculated",
            center.corner, center.temp, center.vop, worst, "A",
            f"Iread_Center-{iw_mult:g}*Iread_LocalSigma", "iread_worst",
        ))

    # Special low-V SNMR/BWRM rows. Source data comes from the dedicated
    # 0.9*VOP temperature-dependency Grand MC jobs.
    snmr_sp = cfg.get("special_kpi", {}).get("snmr_low_v", {})
    bwrm_sp = cfg.get("special_kpi", {}).get("bwrm_low_v", {})
    vref = float(cfg["simulation"]["vop"]["reference"])
    snmr_corner = str(snmr_sp.get("corner", "TT"))
    snmr_temps = [float(x) for x in snmr_sp.get("temperatures", [125, 150])]
    snmr_vop = vref * float(snmr_sp.get("vdd_scale", 0.9))
    bwrm_corner = str(bwrm_sp.get("corner", "TT"))
    bwrm_temp = float(bwrm_sp.get("temperature", -40))
    bwrm_vop = vref * float(bwrm_sp.get("vdd_scale", 0.9))

    for r in records:
        if r.purpose != "margin_temp_low_v" or r.category != "Grand":
            continue
        if (r.item == "SNMR" and r.corner == snmr_corner
                and any(abs(r.temp - t) < 1e-12 for t in snmr_temps)
                and abs(r.vop - snmr_vop) < 1e-12):
            out.append(KPIRecord(
                r.model_key, r.model_name, r.cell, "SNMR", "CELL", "Special", "mean",
                r.corner, r.temp, r.vop, r.value_si, r.unit_si, r.source_measure, "snmr_low_v",
            ))
        if (r.item == "BWRM" and r.corner == bwrm_corner
                and abs(r.temp - bwrm_temp) < 1e-12 and abs(r.vop - bwrm_vop) < 1e-12):
            out.append(KPIRecord(
                r.model_key, r.model_name, r.cell, "BWRM", "CELL", "Special", "mean",
                r.corner, r.temp, r.vop, r.value_si, r.unit_si, r.source_measure, "bwrm_low_v",
            ))

    # CV/I 6-sigma = (C_per_RPB * RPB_count) * deltaV / Iread_6sigma.
    # Use voltage in volts. C is configured in fF per RPB, Iread in A internally.
    # Legacy voltage_mv is still accepted and converted to volts.
    cv_cfg = cfg.get("summary_kpi", {}).get("cv_i", {})
    if "voltage_v" in cv_cfg:
        voltage_v = float(cv_cfg.get("voltage_v", 0.1))
    else:
        voltage_v = float(cv_cfg.get("voltage_mv", 100)) / 1000.0
    rpb_count = int(cv_cfg.get("rpb_count", 256))
    for key, by_mult in derived_by_key.items():
        six = by_mult.get(6.0)
        if six is None:
            continue
        c_ff = capacitance_ff_for_cell(cfg, six.cell)
        i_a = six.value_si
        cv_i_ps = math.nan
        if c_ff is not None and math.isfinite(i_a) and i_a > 0:
            # Project reporting convention requested by the user:
            #   CV/I = C[fF/RPB] * RPB_count * V[V] / I[uA]
            # The numeric result is reported directly as ps (no extra x1000).
            i_ua = i_a * 1e6
            cv_i_ps = c_ff * rpb_count * voltage_v / i_ua
        out.append(KPIRecord(
            model_key=six.model_key, model_name=six.model_name, cell=six.cell,
            item="CV_I_6Sigma", device="CELL", category="Summary", statistic="calculated",
            corner=six.corner, temp=six.temp, vop=six.vop,
            value_si=cv_i_ps if math.isfinite(cv_i_ps) else math.nan, unit_si="ps",
            source_measure=f"C={c_ff}fF/RPB,RPB={rpb_count},V={voltage_v}V,I=Iread-6sigma[uA]", purpose="cv_i_summary",
        ))

    return out
