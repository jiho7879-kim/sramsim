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


def run_median(parsed: ParsedRun, measure: str) -> float:
    """MC median: PrimeSim `med` row, else the median of parsed full samples."""
    v = _prime_stat(parsed, measure, "med")
    if math.isfinite(v):
        return v
    vals = _clean(parsed.measures.get(measure, []))
    return float(statistics.median(vals)) if vals else math.nan


# source_measure suffixes of Fixed values read from an MC run.
MC_FIRST_SUFFIX = "@mc_first"
MC_MEDIAN_SUFFIX = "@mc_median"
# Grand median mode only: first-sample companion of a median value. The
# pipeline moves these into the skew report; they never reach kpi_results.csv.
MC_FIRST_REF_SUFFIX = "@mc_first_ref"


def grand_median_enabled(cfg: dict[str, Any]) -> bool:
    """True while collecting a grand median mode (set by pipeline.collect)."""
    return bool(cfg.get("_grand_median"))


def _fixed_records(parsed: ParsedRun, cfg: dict[str, Any], item: str, device: str, category: str,
                   statistic: str, meas: str, unit: str, *, magnitude: bool = False,
                   purpose: str | None = None) -> list[KPIRecord]:
    """Fixed value record(s) of one measure.

    Fixed run: its first data row. MC run: the first sample (no variation,
    equals the fixed run). Grand median mode (corners other than
    grand_median.fixed_corners, default TT): the MC median, followed by a
    companion first-sample record (source `...@mc_first_ref`) that the pipeline
    moves into the skew report instead of kpi_results.csv.
    """
    def conv(v: float) -> float:
        return abs(v) if magnitude else v

    if not parsed.job.mc_enabled:
        return [_record(parsed, item, device, category, statistic, conv(run_fixed(parsed, meas)), unit, meas, purpose)]
    first = _record(parsed, item, device, category, statistic, conv(run_nominal(parsed, meas)), unit,
                    f"{meas}{MC_FIRST_SUFFIX}", purpose)
    if not grand_median_enabled(cfg) or not _uses_grand_median(cfg, parsed.job.corner):
        return [first]
    median = _record(parsed, item, device, category, statistic, conv(run_median(parsed, meas)), unit,
                     f"{meas}{MC_MEDIAN_SUFFIX}", purpose)
    first.source_measure = f"{meas}{MC_FIRST_REF_SUFFIX}"
    return [median, first]


def _uses_grand_median(cfg: dict[str, Any], corner: str) -> bool:
    from .job_generator import uses_grand_median
    return uses_grand_median(cfg, corner)


def _fixed_from_grand(cfg: dict[str, Any], deck: str) -> bool:
    from .job_generator import fixed_from_grand
    return fixed_from_grand(cfg, deck)


def _tr_unit(item: str) -> str:
    """SI unit of a TR item; registry first, then the Vt=V / current=A convention."""
    definition = item_definition(item)
    return definition.unit_si if definition else ("V" if item.startswith("Vt") else "A")


def _mismatch_unit(item: str) -> str:
    """SI unit of a mismatch item; registry first, then Vtmm=V / ratio."""
    definition = item_definition(item)
    return definition.unit_si if definition else ("V" if item.startswith("Vtmm") else "ratio")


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

    def add_fixed(item: str, device: str, category: str, statistic: str, meas: str, unit: str,
                  *, magnitude: bool = False, purpose: str | None = None) -> None:
        out.extend(_fixed_records(parsed, cfg, item, device, category, statistic, meas, unit,
                                  magnitude=magnitude, purpose=purpose))

    if j.deck == "tr":
        if j.purpose == "corner_spec":
            if j.mc_enabled:
                stat = f"{j.variation.capitalize()} 1sigma"
                for item, devices in TR_MAP.items():
                    for dev, meas in devices.items():
                        out.append(_record(parsed, item, dev, CATEGORY_DEVICE_VARIATION, stat, run_sigma(parsed, meas, ddof),
                                           _tr_unit(item), meas))
                if j.variation == "grand":
                    for item, devices in MISMATCH_MAP.items():
                        for dev, meas in devices.items():
                            unit = _mismatch_unit(item)
                            out.append(_record(parsed, item, dev, CATEGORY_MISMATCH, "Grand 1sigma",
                                               run_sigma(parsed, meas, ddof), unit, meas))
            if not j.mc_enabled or j.variation == "grand":
                # Fixed device DC / leakage. Corner Spec has no separate fixed TR job:
                # the Grand MC first sample (no variation) supplies it, or the
                # Grand MC median in grand median mode.
                for item, devices in TR_MAP.items():
                    for dev, meas in devices.items():
                        add_fixed(item, dev, CATEGORY_DEVICE_DC, "Fixed", meas, _tr_unit(item))
                for item, devices in TR_FIXED_EXTRA_MAP.items():
                    for dev, meas in devices.items():
                        add_fixed(item, dev, CATEGORY_LEAKAGE, "Fixed", meas, "A")
        elif j.purpose == "fixed_dependency" or not j.mc_enabled:
            # Fixed-corner absolute-value dependency. Preserve raw sign here;
            # report conventions (e.g. PU Vt magnitude) are applied downstream.
            for item, devices in TR_MAP.items():
                for dev, meas in devices.items():
                    add_fixed(item, dev, "Fixed", "fixed", meas, _tr_unit(item))
            for item, devices in TR_FIXED_EXTRA_MAP.items():
                for dev, meas in devices.items():
                    add_fixed(item, dev, "Fixed", "fixed", meas, "A")
        else:
            for item, devices in TR_MAP.items():
                for dev, meas in devices.items():
                    out.append(_record(parsed, item, dev, j.variation.capitalize(), "sigma", run_sigma(parsed, meas, ddof),
                                       _tr_unit(item), meas))
            # Mismatch KPI is defined only at TT + Grand for the normal dependency flow.
            if j.corner == "TT" and j.variation == "grand":
                for item, devices in MISMATCH_MAP.items():
                    for dev, meas in devices.items():
                        unit = _mismatch_unit(item)
                        out.append(_record(parsed, item, dev, "Grand", "sigma", run_sigma(parsed, meas, ddof), unit, meas))
            # Fixed dependency values from the Grand MC first sample (no variation).
            if (j.purpose == "dependency" and j.variation == "grand" and _fixed_from_grand(cfg, "tr")
                    and bool(cfg.get("simulation", {}).get("tr_fixed_dependency", {}).get("enabled", True))):
                for item, devices in TR_MAP.items():
                    for dev, meas in devices.items():
                        add_fixed(item, dev, "Fixed", "fixed", meas, _tr_unit(item), purpose="fixed_dependency")
                for item, devices in TR_FIXED_EXTRA_MAP.items():
                    for dev, meas in devices.items():
                        add_fixed(item, dev, "Fixed", "fixed", meas, "A", purpose="fixed_dependency")

    elif j.deck == "snmr_iread":
        meas = CELL_MEASURES["Iread"]
        if j.purpose == "corner_spec":
            if j.mc_enabled:
                stat = f"{j.variation.capitalize()} 1sigma"
                out.append(_record(parsed, "Iread", "CELL", CATEGORY_CELL_CURRENT_VARIATION, stat,
                                   abs(run_sigma(parsed, meas, ddof)), "A", meas))
            if not j.mc_enabled or j.variation == "grand":
                # Fixed Iread; from the Grand MC (first sample or median), no separate fixed job.
                add_fixed("Iread", "CELL", CATEGORY_CELL_CURRENT, "Fixed", meas, "A", magnitude=True)
            if j.mc_enabled and j.variation == "grand":
                snmr = CELL_MEASURES["SNMR"]
                out.append(_record(parsed, "SNMR", "CELL", CATEGORY_MARGIN, "Grand Mean",
                                   run_mean(parsed, snmr), "V", snmr))
                out.append(_record(parsed, "SNMR", "CELL", CATEGORY_MARGIN, "Grand 1sigma",
                                   run_sigma(parsed, snmr, ddof), "V", snmr))
        elif j.purpose == "fixed_dependency":
            # Non-MC job, or its Grand MC replacement in grand median mode.
            add_fixed("Iread", "CELL", "Fixed", "fixed", meas, "A", magnitude=True)
        elif j.purpose in {"iread_summary_nominal", "iread_summary_center"}:
            # Iread sign depends on current-direction convention in the deck/model.
            # Keep raw PrimeSim data signed, but normalize the KPI magnitude here.
            add_fixed("Iread_Fixed", "CELL", "Summary", "fixed", meas, "A", magnitude=True)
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
            # Summary fixed Iread (TT nominal, SSG/SFG center) from the Grand MC
            # at the same condition; the fixed summary job is then not generated.
            if j.variation == "grand" and j.mc_enabled:
                from .job_generator import iread_summary_fixed_purposes_at
                for summary_purpose in iread_summary_fixed_purposes_at(cfg, j):
                    add_fixed("Iread_Fixed", "CELL", "Summary", "fixed", meas, "A",
                              magnitude=True, purpose=summary_purpose)
            # Fixed Iread dependency from the Grand MC (first sample or median).
            if j.purpose == "dependency" and j.variation == "grand" and _fixed_from_grand(cfg, "snmr_iread"):
                add_fixed("Iread", "CELL", "Fixed", "fixed", meas, "A", magnitude=True, purpose="fixed_dependency")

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
            add_fixed(item, "CELL", CATEGORY_RETENTION, "Fixed", meas, "A")

    elif j.deck == "retention" and j.purpose == "retention_special":
        add_fixed("Retention", "CELL", "Special", "fixed", "retention", "A")

    elif j.deck == "iwrite" and j.purpose == "corner_spec":
        add_fixed("Iwrite", "CELL", CATEGORY_CELL_CURRENT, "Fixed", CELL_MEASURES["Iwrite"], "A", magnitude=True)

    elif j.deck == "isb" and j.purpose == "corner_spec":
        for item, meas in STANDBY_MAP.items():
            add_fixed(item, "CELL", CATEGORY_STANDBY, "Fixed", meas, "A")

    elif j.deck == "isb" and j.purpose == "fixed_dependency":
        add_fixed("Istby", "CELL", "Fixed", "fixed", STANDBY_MAP["Istby"], "A")

    elif j.deck == "isb" and j.purpose == "isb_summary":
        add_fixed("Isb", "CELL", "Summary", "fixed", "isb", "A")

        # Preserve legacy special_report KPI for FFPG Vop+10% / 125,150C.
        lw = cfg.get("special_kpi", {}).get("leakage_worst", {})
        vref = float(cfg["simulation"]["vop"]["reference"])
        lvop = vref * float(lw.get("vdd_scale", 1.1))
        if (j.corner == str(lw.get("corner", "FFPG"))
                and any(abs(j.temp - float(t)) < 1e-12 for t in lw.get("temperatures", [125, 150]))
                and abs(j.vop - lvop) < 1e-12):
            add_fixed("Leakage_Worst", "CELL", "Special", "fixed", "isb", "A")
    return out


def expected_measures_for_job(job) -> list[str]:
    """Return the minimum raw measures required to produce KPIs for one job.

    This is used by parse diagnostics only; it does not change KPI calculation.
    """
    if job.deck == "tr":
        names = [m for devices in TR_MAP.values() for m in devices.values()]
        if job.purpose == "fixed_dependency" or (job.purpose == "corner_spec" and not job.mc_enabled):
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
