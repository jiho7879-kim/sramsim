"""Review reports derived only from existing KPI records (no PrimeSim jobs).

The model-difference score is an *effect size*, not a statistical p-value.
Trend detection is a conservative, explainable heuristic, not a device-model spec.
"""
from __future__ import annotations

import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from .config import target_model_key
from .kpi_registry import gap_type
from .models import KPIRecord
from .report_writer import display_scale, display_value
from .utils import write_csv
from .pdk_metadata import PAIR_FIELDS, MODEL_FIELDS, pair_columns, model_columns


RANK_FIELDS = [
    "Rank", "Cell", "Category", "Item", "Device", "Statistic", "Corner", "Purpose",
    "Matched Points", "Max Change (%)", "Mean Change (%)", "Worst Temp(C)", "Worst VOP(V)",
    "Unit", "Model A Name", "Model A", "Model B Name", "Model B", "Gap Type", "Model Gap", "Review Note", *PAIR_FIELDS,
]
TREND_FIELDS = [
    "Severity", "Anomaly", "Model", "Cell", "Category", "Item", "Device", "Statistic",
    "Corner", "Axis", "Fixed Axis", "Expected Direction", "From", "To", "From Value",
    "To Value", "Unit", "Detection Metric", "Observed Change", "Threshold", "Score", "Points", "Explanation", *MODEL_FIELDS,
]


def _fmt(v: float | None) -> str:
    if v is None or not math.isfinite(v):
        return ""
    return f"{v:.9g}"


def _valid(r: KPIRecord) -> bool:
    return isinstance(r.value_si, (int, float)) and math.isfinite(r.value_si)


def write_difference_ranking_report(out_dir: Path, records: list[KPIRecord], cfg: dict[str, Any]) -> None:
    """One ranked row per KPI/corner: worst matched operating point is shown.

    The symmetric relative difference (2*abs(B-A)/(abs(A)+abs(B))) works
    identically for B/A and B-A metrics; a small dynamic denominator floor
    prevents negligible near-zero results from dominating the ranking.
    """
    target = target_model_key(cfg)
    baseline = cfg["comparison"]["baseline"]
    if not target:
        write_csv(out_dir / "model_difference_rank_report.csv", RANK_FIELDS, [])
        return
    config = cfg.get("review_reports", {}).get("difference_ranking", {})
    min_scale_fraction = max(0.0, float(config.get("min_scale_fraction", 0.05)))
    pair_index: dict[tuple, dict[str, KPIRecord]] = defaultdict(dict)
    for r in records:
        if not _valid(r):
            continue
        key = (r.cell, r.category, r.item, r.device, r.statistic, r.corner,
               r.purpose, float(r.temp), float(r.vop))
        pair_index[key][r.model_key] = r

    grouped: dict[tuple, list[tuple[float, float, KPIRecord, KPIRecord]]] = defaultdict(list)
    for key, models in pair_index.items():
        a, b = models.get(baseline), models.get(target)
        if a is None or b is None:
            continue
        av, bv = display_value(a), display_value(b)
        if not (math.isfinite(av) and math.isfinite(bv)):
            continue
        grouped[key[:7]].append((av, bv, a, b))

    entries: list[dict[str, Any]] = []
    for group_key, values in grouped.items():
        typical = statistics.median(max(abs(a), abs(b)) for a, b, _, _ in values)
        scale_floor = typical * min_scale_fraction
        scored = []
        for av, bv, a, b in values:
            denom = max(abs(av) + abs(bv), 2 * scale_floor)
            score = 200 * abs(bv - av) / denom if denom > 0 else 0.0
            scored.append((score, av, bv, a, b))
        peak = max(scored, key=lambda x: x[0])
        score, av, bv, a, b = peak
        gap_rule = gap_type(a.item)
        gap = bv - av if gap_rule == "B-A" else (bv / av if av != 0 else None)
        item_unit = display_scale(a.item)[1]
        note = "Effect-size ranking, not a statistical significance test"
        if min_scale_fraction > 0 and abs(av) + abs(bv) < 2 * scale_floor:
            note += "; near-zero values use a scale floor"
        if av * bv < 0:
            note += "; sign change"
        entries.append({
            "Cell": a.cell, "Category": a.category, "Item": a.item, "Device": a.device,
            "Statistic": a.statistic, "Corner": a.corner, "Purpose": a.purpose,
            "Matched Points": len(scored), "Max Change (%)": _fmt(score),
            "Mean Change (%)": _fmt(statistics.fmean(x[0] for x in scored)),
            "Worst Temp(C)": _fmt(a.temp), "Worst VOP(V)": _fmt(a.vop),
            "Unit": item_unit, "Model A Name": a.model_name, "Model A": _fmt(av),
            "Model B Name": b.model_name, "Model B": _fmt(bv),
            "Gap Type": gap_rule, "Model Gap": _fmt(gap), "Review Note": note,
            "_score": score,
            **pair_columns(cfg),
        })
    entries.sort(key=lambda x: (-x["_score"], x["Cell"], x["Category"], x["Item"], x["Corner"]))
    for idx, entry in enumerate(entries, 1):
        entry["Rank"] = idx
        entry.pop("_score")
    write_csv(out_dir / "model_difference_rank_report.csv", RANK_FIELDS, entries)


def _is_mc_variation(r: KPIRecord) -> bool:
    # MC sigmas need not be monotonic; they are opt-in for trend inspection.
    return "sigma" in r.statistic.lower() or r.category in {"Global", "Local", "Grand"} and r.statistic.lower() == "sigma"


def _find_anomalies(points: list[tuple[float, float]], config: dict[str, Any]) -> list[dict[str, Any]]:
    """Return explicit pairwise events on a sorted x/y curve."""
    if len(points) < max(3, int(config.get("min_points", 4))):
        return []
    xs, ys = zip(*points)
    n = len(xs)
    typical = statistics.median(abs(y) for y in ys)
    span = max(ys) - min(ys)
    noise = max(1e-30, float(config.get("noise_fraction", 0.015)) * typical)
    reversal_tol = max(noise, float(config.get("reversal_span_fraction", 0.08)) * span)
    endpoint = ys[-1] - ys[0]
    direction = "Increasing" if endpoint > reversal_tol else ("Decreasing" if endpoint < -reversal_tol else "Flat/uncertain")
    events: list[dict[str, Any]] = []

    # Large opposite-direction adjacent changes are visible even for four temps.
    if direction != "Flat/uncertain":
        dsign = 1 if direction == "Increasing" else -1
        for i in range(n - 1):
            delta = ys[i + 1] - ys[i]
            if delta * dsign < -reversal_tol:
                score = abs(delta) / reversal_tol
                events.append({
                    "anomaly": "MONOTONIC_REVERSAL", "direction": direction, "metric": "Absolute change",
                    "from": xs[i], "to": xs[i + 1], "from_value": ys[i], "to_value": ys[i + 1],
                    "observed": abs(delta), "threshold": reversal_tol, "score": score,
                    "severity": "HIGH" if score >= 3 else "CHECK",
                    "explanation": "Adjacent point moves against the dominant endpoint trend beyond the noise/span tolerance",
                })

    # When the endpoints are effectively equal, a large interior peak/dip is
    # still an unusual non-monotonic dependency and merits review.
    if direction == "Flat/uncertain":
        for i in range(1, n - 1):
            left = ys[i] - ys[i - 1]
            right = ys[i] - ys[i + 1]
            prominence = min(abs(left), abs(right))
            peak_tol = max(noise, float(config.get("reversal_span_fraction", 0.08)) * span)
            if left * right > 0 and prominence > peak_tol:
                events.append({
                    "anomaly": "LOCAL_PEAK_OR_DIP", "direction": direction,
                    "metric": "Minimum peak prominence",
                    "from": xs[i - 1], "to": xs[i + 1],
                    "from_value": ys[i], "to_value": (ys[i - 1] + ys[i + 1]) / 2,
                    "observed": prominence, "threshold": peak_tol,
                    "score": prominence / peak_tol,
                    "severity": "HIGH" if prominence >= 3 * peak_tol else "CHECK",
                    "explanation": "Endpoints look flat, but an interior local peak/dip exceeds the allowed deviation",
                })

    # Check for an isolated large step. Log magnitude accommodates smooth
    # exponential currents, for which linear-amplitude slope tests false-alarm.
    same_nonzero_sign = all(y > 0 for y in ys) or all(y < 0 for y in ys)
    zs = [math.log(abs(y)) for y in ys] if same_nonzero_sign else list(ys)
    slopes = [(zs[i + 1] - zs[i]) / (xs[i + 1] - xs[i]) for i in range(n - 1)]
    transformed_span = max(zs) - min(zs)
    jump_ratio = float(config.get("jump_slope_ratio", 4.0))
    minimum_jump = float(config.get("jump_span_fraction", 0.25)) * transformed_span
    if transformed_span > 1e-12 and direction != "Flat/uncertain":
        for i in range(1, len(slopes) - 1):
            current = abs(slopes[i])
            neighbors = max(abs(slopes[i - 1]), abs(slopes[i + 1]), 1e-30)
            ratio = current / neighbors
            if ratio >= jump_ratio and abs(zs[i + 1] - zs[i]) >= minimum_jump:
                events.append({
                    "anomaly": "ISOLATED_STEP", "direction": direction,
                    "metric": "Log-slope" if same_nonzero_sign else "Slope",
                    "from": xs[i], "to": xs[i + 1], "from_value": ys[i], "to_value": ys[i + 1],
                    "observed": current, "threshold": jump_ratio * neighbors, "score": ratio,
                    "severity": "HIGH" if ratio >= 2 * jump_ratio else "CHECK",
                    "explanation": "Local slope exceeds both adjacent slopes; log-magnitude used when all values share one nonzero sign",
                })
    # A polarity reversal can indicate a measure convention or bias issue.
    for i in range(n - 1):
        if ys[i] * ys[i + 1] < 0 and min(abs(ys[i]), abs(ys[i + 1])) > noise:
            events.append({
                "anomaly": "SIGN_CHANGE", "direction": direction, "metric": "Absolute change",
                "from": xs[i], "to": xs[i + 1], "from_value": ys[i], "to_value": ys[i + 1],
                "observed": abs(ys[i + 1] - ys[i]), "threshold": noise,
                "score": abs(ys[i + 1] - ys[i]) / noise, "severity": "HIGH",
                "explanation": "Measured quantity changes polarity; check deck and measurement sign convention",
            })
    return events


def write_dependency_anomaly_report(out_dir: Path, records: list[KPIRecord], cfg: dict[str, Any]) -> None:
    """Scan each model's dependency curves, not model-gap ratio curves."""
    config = cfg.get("review_reports", {}).get("trend", {})
    include_mc = bool(config.get("include_mc_sigma", False))
    temp_axis = {float(x) for x in cfg["simulation"]["temperature"]["points"]}
    vdd_axis = {float(x) for x in cfg["simulation"]["vop"]["points"]}
    tref = float(cfg["simulation"]["temperature"]["reference"])
    runs: dict[tuple, dict[float, KPIRecord]] = defaultdict(dict)
    for r in records:
        if r.purpose not in {"dependency", "fixed_dependency", "margin_temp_low_v", "corner_spec"} or not _valid(r):
            continue
        if not include_mc and _is_mc_variation(r):
            continue
        # Keep different VOP-temperature branches separate and do not mix
        # dependency sweeps with special points at the same corner.
        if float(r.temp) in temp_axis:
            key = ("Temperature", r.model_key, r.model_name, r.cell, r.category, r.item,
                   r.device, r.statistic, r.corner, float(r.vop))
            runs[key][float(r.temp)] = r
        if float(r.vop) in vdd_axis and math.isclose(r.temp, tref, abs_tol=1e-10):
            key = ("VDD", r.model_key, r.model_name, r.cell, r.category, r.item,
                   r.device, r.statistic, r.corner, float(r.temp))
            runs[key][float(r.vop)] = r

    anomalies: list[dict[str, Any]] = []
    for key, xitems in runs.items():
        axis, model_key, model_name, cell, category, item, device, stat, corner, fixed_axis = key
        configured_x = temp_axis if axis == "Temperature" else vdd_axis
        points = sorted((x, display_value(r)) for x, r in xitems.items() if x in configured_x)
        points = [(x, y) for x, y in points if math.isfinite(y)]
        for event in _find_anomalies(points, config):
            anomalies.append({
                "Severity": event["severity"], "Anomaly": event["anomaly"],
                "Model": model_name, "Cell": cell, "Category": category, "Item": item,
                "Device": device, "Statistic": stat, "Corner": corner, "Axis": axis,
                "Fixed Axis": f"VOP={fixed_axis:g}V" if axis == "Temperature" else f"Temp={fixed_axis:g}C",
                "Expected Direction": event["direction"], "From": _fmt(event["from"]),
                "To": _fmt(event["to"]), "From Value": _fmt(event["from_value"]),
                "To Value": _fmt(event["to_value"]), "Unit": display_scale(item)[1],
                "Detection Metric": event["metric"], "Observed Change": _fmt(event["observed"]), "Threshold": _fmt(event["threshold"]),
                "Score": _fmt(event["score"]), "Points": len(points), "Explanation": event["explanation"],
                "_score": event["score"],
                **model_columns(cfg, model_key),
            })
    anomalies.sort(key=lambda row: (row["Severity"] != "HIGH", -row["_score"], row["Cell"], row["Item"]))
    for row in anomalies:
        row.pop("_score")
    write_csv(out_dir / "dependency_anomaly_report.csv", TREND_FIELDS, anomalies)
