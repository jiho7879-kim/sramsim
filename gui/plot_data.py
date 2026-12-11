"""Qt-independent KPI dependency plot preparation for Plot Explorer.

No synthetic samples: only parsed finite KPI records in kpi_results.csv.
"""
from __future__ import annotations

import csv
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from sram_comparison.kpi_registry import display_scale, gap_type

PLOT_PURPOSES = {'dependency', 'fixed_dependency', 'margin_temp_low_v', 'worst_margin_temp_low_v', 'mismatch_tt', 'corner_spec'}


def build_plot_catalog(filename: str) -> dict[str, Any]:
    """Build separate curves for different purpose/statistic/fixed conditions."""
    path = Path(filename)
    if not path.is_file():
        return {'curves': [], 'source': str(path), 'message': 'No kpi_results.csv yet'}
    groups: dict[tuple, dict[str, dict[float, float]]] = defaultdict(lambda: defaultdict(dict))
    names: dict[str, str] = {}
    with path.open(newline='', encoding='utf-8-sig') as stream:
        for row in csv.DictReader(stream):
            if row.get('purpose') not in PLOT_PURPOSES:
                continue
            try:
                y = float(row.get('value_si', 'nan'))
                temp, vop = float(row['temp']), float(row['vop'])
            except (TypeError, ValueError, KeyError):
                continue
            if not all(map(math.isfinite, (y,temp,vop))):
                continue
            item = row.get('item','')
            scale, _ = display_scale(item)
            if row.get('device') == 'PU' and item in {'Vtsat', 'Vtlin'}:
                y = abs(y)
            if item in {'Iread','Iread_Fixed','Iread_Sigma','Iread_Center','Iread_LocalSigma'}:
                y = abs(y)
            y *= scale
            model = row.get('model_key', '')
            names[model] = row.get('model_name') or model
            common = (row.get('cell',''), item, row.get('device',''),
                      row.get('category',''), row.get('statistic',''),
                      row.get('corner',''), row.get('purpose',''))
            for axis, fixed, x in (('Temperature', vop, temp), ('VOP', temp, vop)):
                groups[common+(axis, fixed)][model][x] = y
    curves = []
    for key, models in groups.items():
        x_values = sorted(set(x for points in models.values() for x in points))
        if len(x_values) < 2:
            continue
        cell, item, device, category, statistic, corner, purpose, axis, fixed = key
        _, unit = display_scale(item)
        curves.append({'cell':cell,'item':item,'device':device,'category':category,
                       'statistic':statistic,'corner':corner,'purpose':purpose,
                       'axis':axis,'fixed':fixed,'unit':unit,'gap_type':gap_type(item),
                       'names':names,'data':{m: sorted(points.items()) for m,points in models.items()},
                       'label':f'{cell} / {item} / {device} / {category} / {statistic} / '
                               f'{corner} / {purpose} / {fixed:g}{"V" if axis == "Temperature" else "°C"}'})
    curves.sort(key=lambda a: (a['cell'],a['item'],a['axis'],a['corner'],a['purpose'],a['fixed']))
    return {'curves':curves,'source':str(path),'message':f'{len(curves)} available curves'}


def selected_series(curve: dict[str, Any], mode: str, baseline: str, target: str) -> dict[str, Any]:
    """Return plot-ready series, with B-A/B/A only at identical X points."""
    sources = curve['data']
    if mode == 'Absolute':
        result = [{'name':curve['names'].get(m,m),'points':list(points)}
                  for m,points in sources.items()]
        return {'series':result,'unit':curve['unit']}
    if baseline not in sources or target not in sources:
        return {'series':[],'unit':'ratio' if mode=='B/A' else curve['unit']}
    a, b = dict(sources[baseline]), dict(sources[target])
    common = sorted(set(a) & set(b))
    values = []
    for x in common:
        if mode == 'B/A':
            if a[x] != 0:
                values.append((x,b[x]/a[x]))
        else:
            values.append((x,b[x]-a[x]))
    return {'series':[{'name':f'{target} {mode} {baseline}','points':values}],
            'unit':'ratio' if mode=='B/A' else curve['unit']}


def overlay_corner_series(curves: list[dict[str, Any]], selected: dict[str, Any],
                          mode: str, baseline: str, target: str,
                          *, max_series: int = 8) -> dict[str, Any]:
    """Overlay matching corners without crossing unlike statistics/operating points.

    The only varying dimension is corner. Missing pairs are skipped, never filled.
    No simulation or synthetic interpolation is performed.
    """
    shape = ('cell','item','device','category','statistic','purpose','axis','fixed')
    shared = tuple(selected.get(k) for k in shape)
    compatible = [c for c in curves if tuple(c.get(k) for k in shape) == shared]
    compatible.sort(key=lambda c:c['corner'])
    output = []
    for c in compatible:
        inner = selected_series(c, mode, baseline, target)
        for series in inner['series']:
            if series['points']:
                output.append({'name':f"{c['corner']} / {series['name']}",
                               'points':series['points']})
        if len(output) > max_series:
            break
    return {'series':output[:max_series],
            'unit':'ratio' if mode=='B/A' else selected['unit'],
            'corners':len(compatible),
            'truncated':len(output)>max_series}


def write_plot_csv(filename: str | Path, series: list[dict[str, Any]],
                   axis: str, unit: str) -> int:
    """Export only points actually shown by Plot Explorer, with explicit units."""
    from sram_comparison.utils import write_csv
    rows=[]
    for s in series:
        for x,y in s.get('points',[]):
            if math.isfinite(float(x)) and math.isfinite(float(y)):
                rows.append({'series':s.get('name',''),axis:f'{float(x):.12g}',
                             'value':f'{float(y):.12g}','unit':unit})
    write_csv(Path(filename), ['series',axis,'value','unit'], rows)
    return len(rows)
