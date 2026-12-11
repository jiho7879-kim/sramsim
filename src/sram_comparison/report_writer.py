from __future__ import annotations

from .output_layout import output_path

import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from .models import KPIRecord
from .config import target_model_key, retention_vop_for_cell
from .utils import write_csv
from .pdk_metadata import PAIR_FIELDS, MODEL_FIELDS, pair_columns, model_columns
from .kpi_registry import (
    corner_spec_categories, corner_spec_devices as registry_corner_devices,
    corner_spec_statistics as registry_corner_statistics, display_scale as registry_display_scale,
    gap_type as registry_gap_type, is_pending_item, ITEMS,
)


def display_scale(item: str) -> tuple[float, str]:
    return registry_display_scale(item)


# Compatibility names retained for downstream imports. Gap behavior is now
# registry-driven rather than maintained as duplicate item sets.
SKEW_ITEMS = {item for item in [
    "Vtsat", "Vtlin", "DIBL", "Ssat", "Vtmm_sat", "Vtmm_lin", "SNMR", "BWRM"
] if registry_gap_type(item) == "B-A"}
RATIO_ITEMS = {item for item in ITEMS if registry_gap_type(item) == "B/A"}


def display_value(r: KPIRecord) -> float:
    value = r.value_si
    # Report conventions: raw samples stay signed, while PU Vt and direct Iread
    # magnitudes are displayed as positive magnitudes. Minus-N-sigma derived
    # values are intentionally not abs-clamped because a negative result is
    # meaningful (margin has crossed zero).
    if r.device == "PU" and r.item in {"Vtsat", "Vtlin"}:
        value = abs(value)
    if r.item in {"Iread", "Iread_Fixed", "Iread_Sigma", "Iread_Center", "Iread_LocalSigma"}:
        value = abs(value)
    scale, _ = display_scale(r.item)
    return value * scale


def _fmt(x: float | None) -> str:
    if x is None or not math.isfinite(x):
        return ""
    if abs(x) >= 1000 or (0 < abs(x) < 1e-4):
        return f"{x:.6e}"
    return f"{x:.6g}"


def _same(a: float, b: float) -> bool:
    return abs(float(a) - float(b)) < 1e-12


def _skew_norm(value: float | None, ref: float | None) -> float | None:
    return value - ref if value is not None and ref is not None else None


def _ratio_norm(value: float | None, ref: float | None) -> float | None:
    return value / ref if value is not None and ref not in (None, 0) else None


def write_kpi_csv(
    path: Path, records: list[KPIRecord], *, archive_dir: Path | None = None
) -> None:
    fields = ["model_key", "model_name", "cell", "item", "device", "category", "statistic",
              "corner", "temp", "vop", "value_si", "unit_si", "source_measure", "purpose",
              "pdk_node", "pdk_platform", "pdk_version", "pdk_full_version", "pdk_status"]
    write_csv(path, fields, (r.to_dict() for r in records), archive_dir=archive_dir)


def _report_rows(records: list[KPIRecord], cfg: dict[str, Any], axis: str) -> tuple[list[str], list[dict[str, Any]]]:
    baseline_key = cfg["comparison"]["baseline"]
    target_key = target_model_key(cfg)
    comparison_mode = target_key is not None
    baseline_name = cfg["models"][baseline_key].get("name", baseline_key)
    target_name = cfg["models"][target_key].get("name", target_key) if target_key else None
    tref = float(cfg["simulation"]["temperature"]["reference"])
    vref = float(cfg["simulation"]["vop"]["reference"])

    if axis == "temp":
        axis_values = [float(x) for x in cfg["simulation"]["temperature"]["points"]]
        axis_labels = [f"{x:g}C" for x in axis_values]
        selected = [
            r for r in records
            if (r.purpose in {"dependency", "mismatch_tt", "fixed_dependency"} and _same(r.vop, vref))
            or (r.purpose in {"margin_temp_low_v", "worst_margin_temp_low_v"} and r.item in {"SNMR", "BWRM"})
        ]
        ref_value = tref
        get_axis = lambda r: r.temp
    else:
        axis_values = [float(x) for x in cfg["simulation"]["vop"]["points"]]
        axis_labels = [f"{x:g}V" for x in axis_values]
        # SNMR/BWRM VDD dependency is already part of the normal dependency sweep
        # at the reference temperature, so no additional jobs are needed here.
        selected = [r for r in records if r.purpose in {"dependency", "mismatch_tt", "fixed_dependency"} and _same(r.temp, tref)]
        ref_value = vref
        get_axis = lambda r: r.vop

    groups: dict[tuple, dict[str, dict[float, KPIRecord]]] = defaultdict(lambda: defaultdict(dict))
    for r in selected:
        group_vop = float(r.vop) if axis == "temp" else None
        key = (r.cell, r.item, r.device, r.category, r.corner, group_vop)
        groups[key][r.model_key][float(get_axis(r))] = r

    rows: list[dict[str, Any]] = []
    for (cell, item, device, category, corner, group_vop), models in sorted(groups.items()):
        unit = display_scale(item)[1]
        b = models.get(baseline_key, {})
        t = models.get(target_key, {}) if target_key else {}

        def vals(model_map: dict[float, KPIRecord]) -> dict[float, float]:
            return {x: display_value(r) for x, r in model_map.items()}

        bv, tv = vals(b), vals(t)
        bref = bv.get(ref_value)
        trefv = tv.get(ref_value) if comparison_mode else None

        ref_label = f'{tref:g}C' if axis == 'temp' else f'{vref:g}V'
        # The reference normalization follows the item's Model Gap rule:
        # voltage-family items (Vt/Vtmm/SNMR/BWRM) use skew versus the reference
        # operating point; current/ratio items keep the ratio normalization.
        if registry_gap_type(item) == "B-A":
            norm, norm_sep, norm_unit = _skew_norm, "-", unit
        else:
            norm, norm_sep, norm_unit = _ratio_norm, "/", "ratio"
        b_norm_row = f"{baseline_name} {norm_sep} {ref_label}"
        norm_rows = {b_norm_row}
        row_specs: list[tuple[str, dict[float, float | None]]] = [
            (f"{baseline_name} Abs", {x: bv.get(x) for x in axis_values}),
            (b_norm_row, {x: norm(bv.get(x), bref) for x in axis_values}),
        ]
        if comparison_mode:
            t_norm_row = f"{target_name} {norm_sep} {ref_label}"
            norm_rows.add(t_norm_row)
            row_specs.insert(1, (f"{target_name} Abs", {x: tv.get(x) for x in axis_values}))
            row_specs.insert(3, (t_norm_row, {x: norm(tv.get(x), trefv) for x in axis_values}))
            if registry_gap_type(item) == "B-A":
                gap_label = "Model Gap (B-A)"
                gap = {x: _skew_norm(tv.get(x), bv.get(x)) for x in axis_values}
            else:
                gap_label = "Model Gap (B/A)"
                gap = {x: _ratio_norm(tv.get(x), bv.get(x)) for x in axis_values}
            row_specs.append((gap_label, gap))

        for row_type, row_values in row_specs:
            # Absolute rows keep the physical KPI unit. A skew-normalized row and
            # Model B-A keep the physical unit; ratio-normalized rows and Model B/A
            # are dimensionless.
            if row_type in norm_rows:
                row_unit = norm_unit
            elif row_type == "Model Gap (B/A)":
                row_unit = "ratio"
            else:
                row_unit = unit
            row = {"Cell": cell, "Item": item, "Device": device, "Category": category,
                   "Corner": corner, "Unit": row_unit, "Row Type": row_type}
            if axis == "temp":
                row["VOP(V)"] = f"{float(group_vop):g}"
            row.update({label: _fmt(row_values.get(x)) for x, label in zip(axis_values, axis_labels)})
            row.update(pair_columns(cfg))
            rows.append(row)

    fields = ["Cell", "Item", "Device", "Category", "Corner", *PAIR_FIELDS]
    if axis == "temp":
        fields.append("VOP(V)")
    fields.extend(["Unit", "Row Type", *axis_labels])
    return fields, rows


def write_dependency_reports(
    out_dir: Path, records: list[KPIRecord], cfg: dict[str, Any],
    *, archive_dir: Path | None = None, temperature: bool = True, vdd: bool = True,
) -> None:
    if temperature:
        fields, rows = _report_rows(records, cfg, "temp")
        write_csv(output_path(out_dir, "temperature_report"), fields, rows, archive_dir=archive_dir)
    if vdd:
        fields, rows = _report_rows(records, cfg, "vop")
        write_csv(output_path(out_dir, "vdd_report"), fields, rows, archive_dir=archive_dir)


def write_special_report(
    out_dir: Path, records: list[KPIRecord], cfg: dict[str, Any],
    *, archive_dir: Path | None = None,
) -> None:
    baseline_key = cfg["comparison"]["baseline"]
    target_key = target_model_key(cfg)
    comparison_mode = target_key is not None
    baseline_name = cfg["models"][baseline_key].get("name", baseline_key)
    target_name = cfg["models"][target_key].get("name", target_key) if target_key else None
    special = [r for r in records if r.category == "Special"]
    groups: dict[tuple, dict[str, KPIRecord]] = defaultdict(dict)
    for r in special:
        groups[(r.cell, r.item, r.corner, r.temp, r.vop)][r.model_key] = r

    rows = []
    for (cell, item, corner, temp, vop), models in sorted(groups.items()):
        b = models.get(baseline_key)
        t = models.get(target_key) if target_key else None
        bv = display_value(b) if b else None
        tv = display_value(t) if t else None
        _, unit = display_scale(item)
        row = {
            "Cell": cell, "Item": item, "Corner": corner, "Temp(C)": f"{temp:g}", "VOP(V)": f"{vop:g}",
            "Unit": unit, baseline_name: _fmt(bv),
        }
        if comparison_mode:
            if registry_gap_type(item) == "B-A":
                gap_type = "B-A"
                gap = tv - bv if tv is not None and bv is not None else None
            else:
                gap_type = "B/A"
                gap = tv / bv if tv is not None and bv not in (None, 0) else None
            row.update({target_name: _fmt(tv), "Gap Type": gap_type, "Model Gap": _fmt(gap)})
        row.update(pair_columns(cfg))
        rows.append(row)
    fields = ["Cell", "Item", "Corner", "Temp(C)", "VOP(V)", "Unit", *PAIR_FIELDS, baseline_name]
    if comparison_mode:
        fields.extend([target_name, "Gap Type", "Model Gap"])
    write_csv(output_path(out_dir, "special_report"), fields, rows, archive_dir=archive_dir)


def _lookup(
    records: list[KPIRecord], *, model_key: str, cell: str, item: str,
    corner: str, temp: float, vop: float, device: str | None = None,
    category: str | None = None,
) -> KPIRecord | None:
    for r in records:
        if r.model_key != model_key or r.cell != cell or r.item != item:
            continue
        if r.corner != corner or not _same(r.temp, temp) or not _same(r.vop, vop):
            continue
        if device is not None and r.device != device:
            continue
        if category is not None and r.category != category:
            continue
        return r
    return None


def write_kpi_summary_report(
    out_dir: Path, records: list[KPIRecord], cfg: dict[str, Any],
    *, archive_dir: Path | None = None,
) -> None:
    """Write the compact cross-condition KPI table requested for model-update review."""
    baseline_key = cfg["comparison"]["baseline"]
    target_key = target_model_key(cfg)
    comparison_mode = target_key is not None
    baseline_name = cfg["models"][baseline_key].get("name", baseline_key)
    target_name = cfg["models"][target_key].get("name", target_key) if target_key else None
    vref = float(cfg["simulation"]["vop"]["reference"])
    summary = cfg["summary_kpi"]
    cells = list(cfg["cells"].keys())
    rows: list[dict[str, Any]] = []

    def add_row(cell: str, kpi: str, condition: str, item: str, corner: str, temp: float, vop: float,
                *, device: str | None = None, category: str | None = None,
                gap_type: str = "B/A", unit_override: str | None = None) -> None:
        b = _lookup(records, model_key=baseline_key, cell=cell, item=item, corner=corner, temp=temp, vop=vop,
                    device=device, category=category)
        t = (_lookup(records, model_key=target_key, cell=cell, item=item, corner=corner, temp=temp, vop=vop,
                    device=device, category=category) if target_key else None)
        bv = display_value(b) if b else None
        tv = display_value(t) if t else None
        unit = unit_override or (display_scale(item)[1] if (b or t) else "")
        row = {
            "Cell": cell,
            "KPI": kpi,
            "Condition": condition,
            "Unit": unit,
            baseline_name: _fmt(bv),
        }
        if comparison_mode:
            if gap_type == "B-A":
                gap = tv - bv if tv is not None and bv is not None else None
            else:
                gap = tv / bv if tv is not None and bv not in (None, 0) else None
            row.update({target_name: _fmt(tv), "Gap Type": gap_type, "Model Gap": _fmt(gap)})
        row.update(pair_columns(cfg))
        rows.append(row)

    # Iread nominal and SSG/SFG sigma-derived rows.
    iread_cfg = summary["iread"]
    nominal = iread_cfg["nominal"]
    nominal_vop = vref * float(nominal.get("vdd_scale", 1.0))
    for cell in cells:
        add_row(
            cell, "Iread", f"{nominal['corner']}/{float(nominal['temperature']):g}C/{nominal_vop:g}V",
            "Iread_Fixed", str(nominal["corner"]), float(nominal["temperature"]), nominal_vop,
            category="Summary", gap_type="B/A",
        )

        for case_name, case in iread_cfg["sigma_cases"].items():
            corner = str(case["corner"])
            temp = float(case["temperature"])
            vop = vref * float(case.get("vdd_scale", 1.0))
            cond = f"{corner}/{temp:g}C/{vop:g}V"
            add_row(cell, "Iread", cond, "Iread_Fixed", corner, temp, vop, category="Summary", gap_type="B/A")
            add_row(cell, "Iread 1sigma", cond, "Iread_Sigma", corner, temp, vop, category="Summary", gap_type="B/A")
            add_row(cell, "Iread-3sigma", cond, "Iread_Minus3Sigma", corner, temp, vop, category="Summary", gap_type="B/A")
            add_row(cell, "Iread-6sigma", cond, "Iread_Minus6Sigma", corner, temp, vop, category="Summary", gap_type="B/A")

    # ISB fixed-point summary. AG1 is currently a report tag only; no electrical parameter was defined for it.
    for cell in cells:
        for point in summary["isb"]["points"]:
            corner = str(point["corner"])
            temp = float(point["temperature"])
            vop = vref * float(point.get("vdd_scale", 1.0))
            label = str(point.get("label") or f"Isb, {corner}/{temp:g}C/{vop:g}V")
            condition = label.removeprefix("Isb, ")
            add_row(cell, "Isb", condition, "Isb", corner, temp, vop, category="Summary", gap_type="B/A", unit_override="pA")

    # VTMM compact rows. Source can be switched in YAML between sat and lin.
    vtmm_cfg = summary["vtmm"]
    vtmm_source = str(vtmm_cfg.get("source", "sat")).lower()
    vtmm_item = "Vtmm_sat" if vtmm_source == "sat" else "Vtmm_lin"
    vtmm_corner = str(vtmm_cfg.get("corner", "TT"))
    vtmm_temp = float(vtmm_cfg.get("temperature", 25))
    vtmm_vop = vref * float(vtmm_cfg.get("vdd_scale", 1.0))
    source_text = "Vtsat pair" if vtmm_source == "sat" else "Vtlin pair"
    for cell in cells:
        for dev in ("PD", "PG", "PU"):
            add_row(
                cell, f"{dev} VTMM", f"{vtmm_corner}/{vtmm_temp:g}C/{vtmm_vop:g}V, {source_text}",
                vtmm_item, vtmm_corner, vtmm_temp, vtmm_vop, device=dev, category="Grand", gap_type="B-A",
                unit_override="mV",
            )

    # CV/I 6sigma for the same SSG/SFG Iread conditions.
    cv_cfg = summary["cv_i"]
    if "voltage_v" in cv_cfg:
        voltage_v = float(cv_cfg.get("voltage_v", 0.1))
    else:
        voltage_v = float(cv_cfg.get("voltage_mv", 100)) / 1000.0
    rpb_count = int(cv_cfg.get("rpb_count", 256))
    for cell in cells:
        for case_name, case in iread_cfg["sigma_cases"].items():
            corner = str(case["corner"])
            temp = float(case["temperature"])
            vop = vref * float(case.get("vdd_scale", 1.0))
            cond = f"{corner}/{temp:g}C/{vop:g}V, V={voltage_v:g}V, RPB={rpb_count}"
            add_row(cell, "CV/I 6sigma", cond, "CV_I_6Sigma", corner, temp, vop,
                    category="Summary", gap_type="B/A", unit_override="ps")

    fields = ["Cell", "KPI", "Condition", "Unit", *PAIR_FIELDS, baseline_name]
    if comparison_mode:
        fields.extend([target_name, "Gap Type", "Model Gap"])
    write_csv(output_path(out_dir, "kpi_summary_report"), fields, rows, archive_dir=archive_dir)


CORNER_SPEC_CATEGORIES = corner_spec_categories()


def _corner_spec_statistics(category: str, item: str) -> list[str]:
    return registry_corner_statistics(category)


def _corner_spec_devices(category: str, item: str) -> list[str]:
    return registry_corner_devices(category)


def _corner_spec_unit(item: str) -> str:
    return display_scale(item)[1]


def _corner_spec_gap_type(item: str) -> str:
    return registry_gap_type(item)


def write_corner_spec_reports(
    out_dir: Path, records: list[KPIRecord], cfg: dict[str, Any],
    *, full_temp: bool = False, archive_dir: Path | None = None,
) -> None:
    """Write corner-spec wide and long tables.

    DIBL/Ssat rows are deliberately present as a schema placeholder, but left blank
    until their exact PrimeSim .measure definitions are supplied.
    """
    spec = cfg.get("corner_spec", {})
    corners = [str(x) for x in spec.get(
        "corners", ["TT", "FF", "SS", "FS", "SF", "FFG", "SSG", "FSG", "SFG", "FFPG", "SSPG"]
    )]
    if full_temp:
        temps = [float(x) for x in spec.get("full_temperatures", [-40, 25, 125, 150])]
    else:
        temps = [float(spec.get("temperature", cfg["simulation"]["temperature"]["reference"]))]
    vop = float(spec.get("vop", cfg["simulation"]["vop"]["reference"]))
    baseline_key = cfg["comparison"]["baseline"]
    target_key = target_model_key(cfg)
    comparison_mode = target_key is not None
    baseline_name = cfg["models"][baseline_key].get("name", baseline_key)
    target_name = cfg["models"][target_key].get("name", target_key) if target_key else None
    cells = list(cfg["cells"].keys())

    index: dict[tuple, KPIRecord] = {}
    selected = [r for r in records if r.purpose == "corner_spec"]
    for r in selected:
        index[(r.model_key, r.cell, r.category, r.item, r.device, r.statistic, r.corner, float(r.temp), float(r.vop))] = r

    rows: list[dict[str, Any]] = []
    for temp in temps:
        for cell in cells:
            for category, items in CORNER_SPEC_CATEGORIES:
                for item in items:
                    item_vop = retention_vop_for_cell(cfg, cell, corner_spec=True) if category == "Retention Current" else vop
                    for device in _corner_spec_devices(category, item):
                        for statistic in _corner_spec_statistics(category, item):
                            bvals: dict[str, float | None] = {}
                            tvals: dict[str, float | None] = {}
                            for corner in corners:
                                br = index.get((baseline_key, cell, category, item, device, statistic, corner, temp, item_vop))
                                tr = (index.get((target_key, cell, category, item, device, statistic, corner, temp, item_vop))
                                      if target_key else None)
                                bvals[corner] = display_value(br) if br else None
                                tvals[corner] = display_value(tr) if tr else None
                            pending_definition = is_pending_item(item)
                            available_values = [*bvals.values(), *tvals.values()] if comparison_mode else [*bvals.values()]
                            status = "Pending measure definition" if pending_definition else (
                                "Available" if any(v is not None for v in available_values) else "No parsed result"
                            )
                            row_specs = [
                                (f"{baseline_name} Abs", bvals, _corner_spec_unit(item)),
                            ]
                            if comparison_mode:
                                gap_type = _corner_spec_gap_type(item)
                                gap = {
                                    c: ((tvals[c] - bvals[c]) if gap_type == "B-A" else
                                        (tvals[c] / bvals[c] if bvals[c] not in (None, 0) else None))
                                    if tvals[c] is not None and bvals[c] is not None else None
                                    for c in corners
                                }
                                row_specs.extend([
                                    (f"{target_name} Abs", tvals, _corner_spec_unit(item)),
                                    (f"Model Gap ({gap_type})", gap, _corner_spec_unit(item) if gap_type == "B-A" else "ratio"),
                                ])
                            for row_type, values, unit in row_specs:
                                row = {
                                    "Cell": cell, "Category": category, "Item": item, "Device": device,
                                    "Statistic": statistic, "Temp(C)": f"{temp:g}", "VOP(V)": f"{item_vop:g}",
                                    "Unit": unit, "Row Type": row_type, "Source Status": status,
                                }
                                row.update(pair_columns(cfg))
                                row.update({c: _fmt(values.get(c)) for c in corners})
                                rows.append(row)

    fields = ["Cell", "Category", "Item", "Device", "Statistic", "Temp(C)", "VOP(V)", "Unit", "Row Type", "Source Status", *PAIR_FIELDS, *corners]
    write_csv(output_path(out_dir, "corner_spec_report"), fields, rows, archive_dir=archive_dir)

    # Long-format parsed data for filtering/plotting. Pending schema-only items remain
    # represented in the wide report above.
    long_rows = []
    for r in sorted(selected, key=lambda x: (x.cell, x.category, x.item, x.device, x.statistic, x.temp, x.corner, x.model_key)):
        long_rows.append({
            "Cell": r.cell, "Category": r.category, "Item": r.item, "Device": r.device,
            "Statistic": r.statistic, "Temp(C)": f"{r.temp:g}", "VOP(V)": f"{r.vop:g}",
            "Corner": r.corner, "Model": r.model_name, "Value": _fmt(display_value(r)),
            "Unit": display_scale(r.item)[1], "Source Measure": r.source_measure,
            **model_columns(cfg, r.model_key),
        })
    write_csv(output_path(out_dir, "corner_spec_long"),
              ["Cell", "Category", "Item", "Device", "Statistic", "Temp(C)", "VOP(V)", "Corner", "Model", "Value", "Unit", "Source Measure", *MODEL_FIELDS],
              long_rows, archive_dir=archive_dir)
