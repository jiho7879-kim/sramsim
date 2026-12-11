"""Read-only summary built exclusively from observed KPI CSV rows.

No spec decisions, fabricated datapoints, background scheduler, or DB writes.
"""
from __future__ import annotations
import csv
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from .kpi_registry import display_scale, gap_type


def _value(row: dict[str, str]) -> float | None:
    try:
        v=float(row['value_si'])
    except (KeyError,ValueError,TypeError):
        return None
    if not math.isfinite(v):
        return None
    item=row.get('item','')
    if (row.get('device')=='PU' and item in ('Vtsat','Vtlin')
            or item in ('Iread','Iread_Fixed','Iread_Sigma','Iread_Center','Iread_LocalSigma')):
        v=abs(v)
    return v*display_scale(item)[0]


def summarize_kpi_csv(filename: str | Path, baseline: str, target: str,
                      *, max_rows: int = 250000, top: int = 100) -> dict[str, Any]:
    """Bounded analysis of observed finite rows; never equate missing with 0."""
    path=Path(filename)
    empty={'rows':0,'valid_rows':0,'invalid_rows':0,'models':[], 'items':[],
           'compared':0,'ranked':[], 'truncated':False}
    if not path.is_file():
        return {**empty,'message':'No KPI CSV exists. Run Parse + Report first.'}
    pairs: dict[tuple, dict[str, tuple[float, str, str]]] = defaultdict(dict)
    model_count=Counter();items=Counter();valid=0;invalid=0;n=0;truncated=False
    with path.open(newline='',encoding='utf-8-sig') as stream:
        for r in csv.DictReader(stream):
            n+=1
            if n>max_rows:
                truncated=True
                n=max_rows
                break
            value=_value(r)
            if value is None:
                invalid+=1
                continue
            valid+=1
            model=r.get('model_key','')
            model_count[model]+=1
            items[r.get('item','')]+=1
            key=tuple(r.get(x,'') for x in ('cell','item','device','category','statistic',
                                           'purpose','corner','temp','vop'))
            if model in (baseline,target) and baseline!=target:
                pairs[key][model]=(value,r.get('pdk_version',''),r.get('pdk_node',''))
    scored=[]
    for k,by_model in pairs.items():
        if baseline not in by_model or target not in by_model:
            continue
        a,a_ver,a_node=by_model[baseline];b,b_ver,b_node=by_model[target]
        denom=abs(a)+abs(b)
        pct=200*abs(b-a)/denom if denom else None
        item=k[1]
        mode=gap_type(item)
        gap=(b-a if mode=='B-A' else (b/a if a else None))
        scored.append({'cell':k[0],'item':item,'device':k[2],
                       'category':k[3],'statistic':k[4],'purpose':k[5],
                       'corner':k[6],'temp':k[7],'vop':k[8],
                       'baseline':a,'target':b,'unit':display_scale(item)[1],
                       'gap':gap,'gap_type':mode,'symmetric_difference_pct':pct,
                       'baseline_pdk':a_ver,'target_pdk':b_ver,
                       'flag':('CROSS_NODE' if a_node and b_node and a_node!=b_node
                                else 'BOTH_ZERO' if not denom
                                else 'SIGN_CHANGE' if a*b<0 else '')})
    scored.sort(key=lambda x:(x['symmetric_difference_pct'] is None,
                               -(x['symmetric_difference_pct'] or 0),x['item']))
    return {'rows':n,'valid_rows':valid,'invalid_rows':invalid,
            'models':sorted(model_count.items()),'items':sorted(items),
            'compared':len(scored),'ranked':scored[:top],
            'truncated':truncated,'message':('Processed first '+str(max_rows)+' rows only' if truncated
                                            else 'Available KPI observations'),
            'warning':'Ranked effect size is review-only: not a failure/spec verdict or p-value.'}
