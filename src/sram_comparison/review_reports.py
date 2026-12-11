"""Post-processing review reports; no additional PrimeSim runs are needed.

The model-difference score is an effect-size heuristic, NOT a p-value.
Dependency alerts are deterministic heuristics for reviewer triage, NOT a
specification/failure verdict. They never assume a particular physical trend.
"""

from __future__ import annotations

from .output_layout import output_path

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


RANKING_COLUMNS = [
    "Rank", "Cell", "Category", "Item", "Device", "Statistic", "Purpose",
    "Corner", "Temp(C)", "VOP(V)", "Unit", "Model A", "Model B",
    "Model A Value", "Model B Value", "Gap Type", "Gap Value", "Gap Unit",
    "Absolute Difference", "Common Difference (%)", "Review Flag", *PAIR_FIELDS,
]

TREND_COLUMNS = [
    "Cell", "Model", "Category", "Item", "Device", "Statistic", "Purpose",
    "Corner", "Axis", "Fixed Temp(C)", "Fixed VOP(V)", "Unit",
    "Detected Direction", "Alert Type", "X Start", "X End", "Observed Values",
    "Severity", "Reason", *MODEL_FIELDS,
]


def _fmt(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return ""
    return f"{value:.10g}"


def _unique_key(r: KPIRecord) -> tuple:
    return (r.cell, r.category, r.item, r.device, r.statistic, r.purpose,
            r.corner, float(r.temp), float(r.vop))


def write_model_difference_ranking(
    out_dir: Path, records: list[KPIRecord], cfg: dict[str, Any],
    *, archive_dir: Path | None = None,
) -> None:
    """Rank comparable Model A/B observations by a symmetric % effect size.

    Symmetric change = 200*|B-A|/(|A|+|B|), bounded [0,200].
    Values near zero *relative to the other operating points for that KPI*
    are not ranked, to avoid misleadingly large percentages. The physical
    B-A skew or B/A ratio is retained separately in the original unit.
    """
    target = target_model_key(cfg)
    baseline = cfg["comparison"]["baseline"]
    if not target:
        write_csv(output_path(out_dir, "model_difference_ranking"), RANKING_COLUMNS, [], archive_dir=archive_dir)
        return

    pairs: dict[tuple, dict[str, KPIRecord]] = defaultdict(dict)
    magnitude_by_item: dict[tuple, list[float]] = defaultdict(list)
    for r in records:
        if r.model_key not in (baseline, target) or not math.isfinite(r.value_si):
            continue
        key = _unique_key(r)
        pairs[key][r.model_key] = r

    for key, models in pairs.items():
        if baseline not in models or target not in models:
            continue
        grouping = key[:6]  # same Cell, Category, Item, Device, Statistic and Purpose
        a, b = display_value(models[baseline]), display_value(models[target])
        magnitude_by_item[grouping].extend((abs(a), abs(b)))

    review_cfg = cfg.get("report_review", {}).get("ranking", {})
    near_zero_fraction = max(0.0, float(review_cfg.get("near_zero_fraction", 0.01)))
    group_scale = {
        group: statistics.median([v for v in values if v > 0])
        for group, values in magnitude_by_item.items()
        if any(v > 0 for v in values)
    }
    rows: list[dict[str, Any]] = []
    for key, models in pairs.items():
        if baseline not in models or target not in models:
            continue
        a_record, b_record = models[baseline], models[target]
        a, b = display_value(a_record), display_value(b_record)
        if not (math.isfinite(a) and math.isfinite(b)):
            continue
        cell, category, item, device, statistic, purpose, corner, temp, vop = key
        unit = display_scale(item)[1]
        gap_kind = gap_type(item)
        if gap_kind == "B-A":
            gap = b - a
            gap_unit = unit
        else:
            gap = b / a if a != 0 else None
            gap_unit = "ratio"
        denom = abs(a) + abs(b)
        typical = group_scale.get(key[:6], 0.0)
        near_zero = denom == 0 or (typical > 0 and max(abs(a), abs(b)) < typical * near_zero_fraction)
        score = 200 * abs(b - a) / denom if not near_zero else None
        flag = "NEAR_ZERO" if near_zero else ("SIGN_FLIP" if a * b < 0 else "")
        rows.append({
            "Cell": cell, "Category": category, "Item": item, "Device": device,
            "Statistic": statistic, "Purpose": purpose, "Corner": corner,
            "Temp(C)": _fmt(temp), "VOP(V)": _fmt(vop), "Unit": unit,
            "Model A": a_record.model_name, "Model B": b_record.model_name,
            "Model A Value": _fmt(a), "Model B Value": _fmt(b),
            "Gap Type": gap_kind, "Gap Value": _fmt(gap), "Gap Unit": gap_unit,
            "Absolute Difference": _fmt(abs(b - a)),
            "Common Difference (%)": _fmt(score), "Review Flag": flag,
            "_score": score,
            **pair_columns(cfg),
        })
    rows.sort(key=lambda r: (r["_score"] is None, -(r["_score"] or 0),
                             r["Cell"], r["Item"], r["Corner"], r["Temp(C)"], r["VOP(V)"]))
    for i, row in enumerate(rows, start=1):
        row["Rank"] = i if row["_score"] is not None else ""
    write_csv(output_path(out_dir, "model_difference_ranking"), RANKING_COLUMNS, rows, archive_dir=archive_dir)


def _current_like(item: str) -> bool:
    """Positive currents and current-variation data work well on a log axis."""
    return item.lower().startswith(("i", "abeta")) and item not in {"Iread_Minus3Sigma", "Iread_Minus6Sigma"}


def _detect_series(
    points: list[tuple[float, float]], item: str, cfg: dict[str, Any]
) -> list[tuple[str, float, float, str, float, str]]:
    """Return alert type, x-start, x-end, values, severity, explanation."""
    opt = cfg.get("report_review", {}).get("trend", {})
    rel_noise = max(0, float(opt.get("relative_noise_floor", 0.005)))
    slope_ratio = max(1.1, float(opt.get("jump_slope_ratio", 5.0)))
    jump_fraction = max(0, float(opt.get("jump_fraction_min", 0.45)))
    isolation_ratio = max(1.01, float(opt.get("isolated_deviation_ratio", 1.6)))
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    max_abs = max(abs(y) for y in ys)
    span = max(ys) - min(ys)
    # A flat or nearly flat series should not produce noise-driven alerts.
    tolerance = max(rel_noise * max_abs, 0.01 * span)
    dy = [ys[i+1] - ys[i] for i in range(len(ys)-1)]
    directions = [1 if d > tolerance else -1 if d < -tolerance else 0 for d in dy]
    pos, neg = directions.count(1), directions.count(-1)
    expected = (1 if pos > neg else -1 if neg > pos else
                (1 if ys[-1] > ys[0] + tolerance else -1 if ys[-1] < ys[0] - tolerance else 0))
    events: list[tuple[str, float, float, str, float, str]] = []
    if pos and neg:
        for i, d in enumerate(directions):
            if d and d != expected:
                severity = abs(dy[i]) / max(span, tolerance, 1e-300)
                events.append(("MONOTONIC_REVERSAL", xs[i], xs[i+1],
                               f"{_fmt(ys[i])} -> {_fmt(ys[i+1])}", severity,
                               "Local slope is opposite to the dominant trend"))

    # A one-point peak/dip distinct from both neighbors (on an appropriate scale).
    log_domain = _current_like(item) and all(y > 0 for y in ys)
    transformed = [math.log(y) for y in ys] if log_domain else ys
    for i in range(1, len(xs) - 1):
        left, center, right = ys[i-1], ys[i], ys[i+1]
        extremum = (center > left + tolerance and center > right + tolerance) or (
            center < left - tolerance and center < right - tolerance)
        if not extremum:
            continue
        alpha = (xs[i] - xs[i-1]) / (xs[i+1] - xs[i-1])
        baseline = transformed[i-1] + alpha * (transformed[i+1] - transformed[i-1])
        residual = abs(transformed[i] - baseline)
        if log_domain:
            significant = residual >= math.log(isolation_ratio)
            severity = residual / math.log(isolation_ratio)
        else:
            threshold = max(0.25 * span, 3 * tolerance)
            significant = residual > threshold
            severity = residual / max(threshold, 1e-300)
        if significant:
            events.append(("ISOLATED_SPIKE_DIP", xs[i], xs[i], _fmt(center), severity,
                           "Interior peak/dip differs strongly from its neighbors"))

    # An abrupt monotone step among much flatter adjacent segments. Use the
    # log-domain for positive currents to avoid false flags on exponentials.
    slopes = [abs((transformed[i+1] - transformed[i]) / (xs[i+1] - xs[i]))
              for i in range(len(xs)-1)]
    total_change = max(transformed) - min(transformed)
    for i in range(1, len(slopes) - 1):
        if total_change <= 0:
            continue
        ratio = slopes[i] / max(slopes[i-1], slopes[i+1], 1e-300)
        fraction = abs(transformed[i+1] - transformed[i]) / total_change
        if ratio >= slope_ratio and fraction >= jump_fraction:
            events.append(("DISCRETE_JUMP", xs[i], xs[i+1],
                           f"{_fmt(ys[i])} -> {_fmt(ys[i+1])}", ratio,
                           "One slope is much larger than both adjacent slopes"))

    # A zero crossing of a signed KPI is worth independent inspection.
    for i in range(len(xs)-1):
        if ys[i] * ys[i+1] < 0 and min(abs(ys[i]), abs(ys[i+1])) > tolerance:
            events.append(("SIGN_CHANGE", xs[i], xs[i+1],
                           f"{_fmt(ys[i])} -> {_fmt(ys[i+1])}", 1.0,
                           "KPI sign changes between operating points"))
    return events


def write_dependency_trend_alerts(
    out_dir: Path, records: list[KPIRecord], cfg: dict[str, Any],
    *, archive_dir: Path | None = None,
) -> None:
    """Detect non-monotonicity and isolated steps in each actual dependency curve.

    Neither increasing nor decreasing behavior is hard-coded as the correct
    direction; each measured curve establishes its own dominant tendency.
    Missing / nonfinite points cannot be filled or treated as zeros.
    """
    allowed_purposes = {"dependency", "fixed_dependency", "margin_temp_low_v", "worst_margin_temp_low_v", "corner_spec"}
    rows: list[dict[str, Any]] = []
    for axis in ("Temperature", "VDD"):
        groups: dict[tuple, dict[float, float]] = defaultdict(dict)
        models: dict[tuple, str] = {}
        for r in records:
            if r.purpose not in allowed_purposes or not math.isfinite(r.value_si):
                continue
            fixed = float(r.vop) if axis == "Temperature" else float(r.temp)
            x = float(r.temp) if axis == "Temperature" else float(r.vop)
            key = (r.model_key, r.cell, r.category, r.item, r.device, r.statistic,
                   r.purpose, r.corner, fixed)
            value = display_value(r)
            if not math.isfinite(value):
                continue
            groups[key][x] = value
            models[key] = r.model_name

        for key, xy in groups.items():
            if len(xy) < (3 if axis == "Temperature" else 4):
                continue
            points = sorted(xy.items())
            model_key, cell, category, item, device, statistic, purpose, corner, fixed = key
            scale, unit = display_scale(item)
            # _detect_series determines the majority direction independently.
            ys = [p[1] for p in points]
            tol = max(max(abs(y) for y in ys) * 0.005, 0.0)
            pos = sum(ys[i+1]-ys[i] > tol for i in range(len(ys)-1))
            neg = sum(ys[i]-ys[i+1] > tol for i in range(len(ys)-1))
            direction = "Increasing" if pos > neg else "Decreasing" if neg > pos else "Mixed/Flat"
            for alert_type, x_start, x_end, observed, severity, reason in _detect_series(points, item, cfg):
                rows.append({
                    "Cell": cell, "Model": models[key], "Category": category,
                    "Item": item, "Device": device, "Statistic": statistic,
                    "Purpose": purpose, "Corner": corner, "Axis": axis,
                    "Fixed Temp(C)": _fmt(fixed) if axis == "VDD" else "",
                    "Fixed VOP(V)": _fmt(fixed) if axis == "Temperature" else "",
                    "Unit": unit, "Detected Direction": direction,
                    "Alert Type": alert_type, "X Start": _fmt(x_start),
                    "X End": _fmt(x_end), "Observed Values": observed,
                    "Severity": _fmt(severity), "Reason": reason,
                    **model_columns(cfg, model_key),
                })
    rows.sort(key=lambda r: (-float(r["Severity"] or 0), r["Cell"], r["Item"], r["Axis"], r["X Start"]))
    write_csv(output_path(out_dir, "dependency_trend_alerts"), TREND_COLUMNS, rows, archive_dir=archive_dir)


def write_review_reports(
    out_dir: Path, records: list[KPIRecord], cfg: dict[str, Any],
    *, archive_dir: Path | None = None,
) -> None:
    """Write both post-processing reports for every mode, including single-model."""
    if not bool(cfg.get("report_review", {}).get("enabled", True)):
        return
    write_model_difference_ranking(out_dir, records, cfg, archive_dir=archive_dir)
    write_dependency_trend_alerts(out_dir, records, cfg, archive_dir=archive_dir)
