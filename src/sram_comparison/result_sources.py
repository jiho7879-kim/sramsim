"""Mode-aware discovery of previously generated KPI CSVs (no simulation needed)."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

_BASE_MODES = ('all','device','margin','special','corner_spec','corner_spec_full_temp')
# Grand median results live in results/<profile>/<mode>_grand_median/.
MODES = frozenset(_BASE_MODES + tuple(f'{m}_grand_median' for m in _BASE_MODES))


def scope_from_csv(csv_path: str | Path) -> str:
    """Identify scope from a canonical kpi_results.csv path.

    Current layout (v1.2.7+): results/<profile>/<mode>/kpi_results.csv.
    Legacy layout, still readable: results/<profile>/kpi_results.csv (ALL) and
    results/<profile>/modes/<mode>/kpi_results.csv.
    """
    path = Path(csv_path)
    if path.name != 'kpi_results.csv':
        raise ValueError('Expected a file named kpi_results.csv')
    if path.parent.parent.name == 'modes' and path.parent.name in frozenset(_BASE_MODES) - {'all'}:
        return path.parent.name
    if path.parent.name in MODES:
        return path.parent.name
    return 'all'


def kpi_candidates(profile_root: Path) -> list[tuple[Path, str]]:
    """Current per-mode files first, then legacy locations."""
    candidates = [(profile_root / mode / 'kpi_results.csv', mode) for mode in sorted(MODES)]
    candidates.append((profile_root / 'kpi_results.csv', 'all'))
    candidates.extend((profile_root / 'modes' / mode / 'kpi_results.csv', mode)
                      for mode in sorted(frozenset(_BASE_MODES) - {'all'}))
    return candidates


def discover_kpi_sources(workspace: str | Path, profile_id: str | None = None) -> list[dict[str, Any]]:
    """Return canonical sources, optionally across all known profiles.

    No recursive glob: _archive and run-internal files must not be imported as
    current snapshots. All IO is intended for a GUI background worker.
    """
    results = Path(workspace).expanduser().resolve() / 'results'
    profiles = ([results / profile_id] if profile_id else
                sorted(p for p in results.iterdir() if p.is_dir()) if results.is_dir() else [])
    discovered: list[dict[str, Any]] = []
    for root in profiles:
        if (root.is_symlink() or not root.is_dir() or root.name.startswith('_')
                or (profile_id is not None and (not profile_id or '/' in profile_id or '\\' in profile_id
                                               or profile_id in ('.','..')))):
            continue
        for path, mode in kpi_candidates(root):
            if not path.is_file():
                continue
            try:
                stat = path.stat()
                with path.open('r', encoding='utf-8-sig', newline='') as stream:
                    fields = csv.reader(stream)
                    header = next(fields, [])
                valid = {'model_key','cell','item','value_si'}.issubset(header)
                discovered.append({'profile_id':root.name, 'scope':mode,
                    'path':str(path.resolve()),'bytes':stat.st_size,
                    'mtime_ns':stat.st_mtime_ns,'valid':valid})
            except OSError:
                continue
    return discovered


def ensure_discovered_source(workspace: str | Path, csv_path: str | Path) -> dict[str, Any]:
    """Reject arbitrary paths and recheck in worker immediately before import."""
    source = Path(csv_path).expanduser().resolve()
    for row in discover_kpi_sources(workspace):
        if Path(row['path']) == source and row['valid']:
            return row
    raise ValueError('Source is not a valid current KPI CSV below workspace/results/')
