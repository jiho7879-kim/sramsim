"""Read-only, conservative cost/reuse preview for an exact Job selection.

Only **verified** results count as completed or reusable. Missing fingerprints
mean build is required; these are never claimed to be fresh simulations.
This module does not alter or create run directories.
"""
from __future__ import annotations
from collections import Counter
from pathlib import Path
from typing import Any, Sequence
from .models import Job
from .reuse import (ReuseIndex, completed_run_matches, current_fingerprint,
                    read_status, reuse_enabled)


def estimate_matrix(jobs: Sequence[Job], runs_root: Path, *, reuse: bool = True) -> dict[str, Any]:
    states: dict[str, str] = {}
    counts: Counter[str] = Counter()
    index: ReuseIndex | None = None
    for job in jobs:
        run_dir = runs_root / job.run_id
        old = read_status(run_dir) or {}
        intended = current_fingerprint(run_dir)
        if intended is not None and completed_run_matches(run_dir, old, intended):
            state = 'VERIFIED_COMPLETED'
        elif (old.get('state') == 'SUBMITTED' and old.get('job_ids')
              and intended is not None
              and old.get('simulation_fingerprint') == intended['fingerprint']):
            state = 'ALREADY_SUBMITTED'
        elif intended is not None and reuse:
            if index is None:
                index = ReuseIndex(runs_root)
            # An index lookup is side-effect free; run_all re-verifies candidates
            # at submission time, so this is deliberately only a candidate.
            candidates = [path for path in index._by_fp.get(intended['fingerprint'], [])
                          if path.name != job.run_id]
            state = ('REUSE_CANDIDATE' if candidates else 'SUBMIT_AFTER_BUILD')
        else:
            state = 'NEEDS_BUILD_CHECK'
        states[job.run_id] = state
    # Same-batch dedup (runner.run_all): only one of several pending jobs with an
    # identical rendered input is submitted; the rest adopt its result.
    seen_pending: set[str] = set()
    for job in jobs:
        if states[job.run_id] != 'SUBMIT_AFTER_BUILD':
            continue
        intended = current_fingerprint(runs_root / job.run_id)
        if intended is None or not reuse:
            continue
        if intended['fingerprint'] in seen_pending:
            states[job.run_id] = 'SAME_BATCH_DUPLICATE'
        else:
            seen_pending.add(intended['fingerprint'])
    for job in jobs:
        counts[states[job.run_id]] += 1
    pending = sum(n for state,n in counts.items() if state in ('SUBMIT_AFTER_BUILD', 'NEEDS_BUILD_CHECK'))
    mc_pending = sum(j.mc_events for j in jobs if j.mc_enabled
                     and states[j.run_id] in ('SUBMIT_AFTER_BUILD','NEEDS_BUILD_CHECK'))
    return {'status_by_run':states,'counts':dict(counts), 'total':len(jobs),
            'requires_build_or_submit':pending,
            'upper_bound_mc_events':mc_pending,
            'note':('Conservative upper bound: unbuilt jobs need a rendered fingerprint to know '
                    'whether a simulation can be reused. MC events are not a runtime prediction.')}
