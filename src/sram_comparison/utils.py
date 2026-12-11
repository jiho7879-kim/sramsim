from __future__ import annotations

import csv
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any, Iterable


_PLACEHOLDER_RE = re.compile(r"#([A-Z0-9_]+)#")


def render_placeholders(text: str, values: dict[str, Any]) -> str:
    missing: set[str] = set()

    def repl(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            missing.add(key)
            return match.group(0)
        value = values[key]
        if isinstance(value, float):
            return f"{value:.12g}"
        return str(value)

    out = _PLACEHOLDER_RE.sub(repl, text)
    if missing:
        raise KeyError(f"Unresolved placeholders: {', '.join(sorted(missing))}")
    return out


def slug_float(value: float) -> str:
    sign = "m" if value < 0 else ""
    v = abs(value)
    s = f"{v:g}".replace(".", "p")
    return sign + s


def run_id(parts: Iterable[str]) -> str:
    return "__".join(str(x).replace("/", "_").replace(" ", "") for x in parts)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def safe_float(token: str) -> float | None:
    t = token.strip().strip(",")
    if not t:
        return None
    lower = t.lower()
    if lower in {"failed", "fail", "nan", "n/a", "not_found", "notfound"}:
        return math.nan
    # HSPICE occasionally emits engineering suffixes. Keep common forms supported.
    suffix = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3,
              "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18}
    try:
        return float(t)
    except ValueError:
        pass
    m = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(meg|[tgkmunpfa])", lower)
    if m:
        return float(m.group(1)) * suffix[m.group(2)]
    return None


def _csv_text(fieldnames: list[str], rows: Iterable[dict[str, Any]], *, header: bool = True) -> str:
    # Preserve the previous DictWriter representation (including NaN, integer
    # identifiers, numeric precision and empty fields) before pandas can infer
    # dtypes or coerce integer columns with missing values to floats.
    import pandas as pd

    def cell_text(value: Any) -> str:
        return "" if value is None else str(value)

    frame = pd.DataFrame.from_records(
        ([cell_text(row.get(name)) for name in fieldnames] for row in rows),
        columns=fieldnames,
    )
    # LF is the physical record separator on every platform. QUOTE_ALL is only
    # necessary for the uncommon literal CR embedded in a field: a minimal
    # LF-based writer would otherwise leave that CR unquoted.
    has_cr = any("\r" in name for name in fieldnames) or any(
        "\r" in value for column in frame.columns for value in frame[column]
    )
    return frame.to_csv(index=False, header=header, lineterminator="\n",
                        quoting=csv.QUOTE_ALL if has_cr else csv.QUOTE_MINIMAL)


def write_csv(
    path: Path,
    fieldnames: list[str],
    rows: Iterable[dict[str, Any]],
    *,
    archive_dir: Path | None = None,
) -> None:
    """Write a report CSV, preserving any previous different version.

    CSV is serialized with pandas and LF record separators, without an index.
    When the new content is byte-identical, the file is left untouched. When it
    changed and ``archive_dir`` is given, the previous file is copied there
    before being overwritten, so earlier runs are never silently lost.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    new_text = _csv_text(fieldnames, rows)
    if path.exists():
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            old_text = f.read()
        if old_text == new_text:
            return
        if archive_dir is not None:
            archive_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, archive_dir / path.name)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        f.write(new_text)
