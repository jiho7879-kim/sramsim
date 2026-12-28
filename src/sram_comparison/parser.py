from __future__ import annotations

import gzip
import math
import re
from pathlib import Path

from .models import Job, ParsedRun
from .utils import safe_float, _csv_text


# PrimeSim/HSPICE measure-file families used by these decks:
#   TR / SNMR+Iread / ISB : DC analysis   -> out.md0 (or *.md*)
#   BWRM                  : TRAN analysis -> out.mt0 (or *.mt*)
_DC_GLOBS = ("out.md*", "*.md*")
_TRAN_GLOBS = ("out.mt*", "*.mt*")
_FALLBACK_GLOBS = ("out.ms*", "out.ma*", "*.ms*", "*.ma*")
_SUMMARY_LABELS = {"avg", "mean", "med", "median", "std", "sigma", "min", "max"}
_SUMMARY_CANONICAL = {"mean": "avg", "median": "med", "sigma": "std"}


def _tokenize(line: str) -> list[str]:
    text = line.strip().replace(",", " ")
    text = re.sub(r"(?i)\bnot\s+found\b", "not_found", text)
    text = re.sub(r"(?i)\bnot\s+available\b", "n/a", text)
    return text.split()


def _looks_like_header(tokens: list[str]) -> bool:
    return bool(tokens) and all(
        re.fullmatch(r"[A-Za-z_][A-Za-z0-9_#.$-]*", t) for t in tokens
    )


def _starts_data_record(tokens: list[str], header: list[str] | None) -> bool:
    return bool(header and tokens and safe_float(tokens[0]) is not None)


def _row_from_tokens(header: list[str], tokens: list[str]) -> dict[str, float]:
    row: dict[str, float] = {}
    for h, tok in zip(header, tokens[:len(header)]):
        v = safe_float(tok)
        row[h] = math.nan if v is None else float(v)
    return row


def _parse_table_file(path: Path) -> list[dict[str, float]]:
    """Full PrimeSim measure-table parser used for compatibility/debug mode."""
    lines = path.read_text(errors="ignore").splitlines()
    header: list[str] | None = None
    rows: list[dict[str, float]] = []
    pending: list[str] = []

    for line in lines:
        s = line.strip()
        if not s:
            continue
        if s.startswith("$DATA"):
            pending = []
            header = None
            continue
        if s.startswith("$") or s.startswith("*") or s.upper().startswith(".TITLE"):
            continue

        tokens = _tokenize(s)
        if not tokens:
            continue

        if pending:
            pending.extend(tokens)
        else:
            if _looks_like_header(tokens):
                # Summary labels are data records, not table headers.
                if tokens[0].lower() not in _SUMMARY_LABELS:
                    header = [t.lower() for t in tokens]
                    continue
            if header is None:
                continue
            if _starts_data_record(tokens, header):
                pending = list(tokens)
            else:
                # Full sample parser intentionally ignores avg/std/min/max rows.
                continue

        while header and len(pending) >= len(header):
            rows.append(_row_from_tokens(header, pending[:len(header)]))
            pending = pending[len(header):]

    return rows


def _find_measure_header(path: Path) -> list[str] | None:
    """Read only the beginning of a PrimeSim table and locate the column header."""
    try:
        with path.open("r", errors="ignore") as f:
            for _ in range(300):
                line = f.readline()
                if not line:
                    break
                s = line.strip()
                if not s or s.startswith("$") or s.startswith("*") or s.upper().startswith(".TITLE"):
                    continue
                tokens = _tokenize(s)
                if _looks_like_header(tokens) and tokens[0].lower() not in _SUMMARY_LABELS:
                    return [t.lower() for t in tokens]
    except OSError:
        return None
    return None


def _read_tail_text(path: Path, max_bytes: int = 2 * 1024 * 1024) -> str:
    """Read only the file tail where PrimeSim MC summary rows are emitted."""
    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            f.seek(max(0, size - max_bytes))
            data = f.read()
        # If we started in the middle of a line, drop that incomplete line.
        if size > max_bytes:
            pos = data.find(b"\n")
            if pos >= 0:
                data = data[pos + 1:]
        return data.decode(errors="ignore")
    except OSError:
        return ""


def _parse_summary_rows(path: Path, tail_bytes: int = 2 * 1024 * 1024) -> dict[str, dict[str, float]]:
    """Parse PrimeSim avg/med/std/min/max rows without scanning 10k MC samples.

    Returns {measure_name: {"avg": value, "std": value, ...}}.
    PrimeSim typically replaces the first `mc_index` field with the statistic label.
    """
    header = _find_measure_header(path)
    if not header:
        return {}

    measure_header = header[1:] if header and header[0] in {"mc_index", "index", "monte#", "monte_carlo"} else header
    target_n = len(measure_header)
    stats: dict[str, dict[str, float]] = {}
    pending_label: str | None = None
    pending_values: list[str] = []

    def flush() -> None:
        nonlocal pending_label, pending_values
        if pending_label is None:
            return
        label = _SUMMARY_CANONICAL.get(pending_label, pending_label)
        for name, tok in zip(measure_header, pending_values[:target_n]):
            val = safe_float(tok)
            if val is not None:
                stats.setdefault(name, {})[label] = float(val)
        pending_label = None
        pending_values = []

    for line in _read_tail_text(path, tail_bytes).splitlines():
        tokens = _tokenize(line)
        if not tokens:
            continue
        first = tokens[0].lower()
        if first in _SUMMARY_LABELS:
            flush()
            pending_label = first
            pending_values = tokens[1:]
            if len(pending_values) >= target_n:
                flush()
            continue
        if pending_label is not None:
            # Support wrapped summary rows.
            pending_values.extend(tokens)
            if len(pending_values) >= target_n:
                flush()
    flush()
    return stats


def _parse_first_data_row(path: Path) -> dict[str, float] | None:
    """Fast fixed-run parser: stop immediately after the first complete data row."""
    header: list[str] | None = None
    pending: list[str] = []
    try:
        with path.open("r", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                if s.startswith("$DATA"):
                    header = None
                    pending = []
                    continue
                if s.startswith("$") or s.startswith("*") or s.upper().startswith(".TITLE"):
                    continue
                tokens = _tokenize(s)
                if not tokens:
                    continue
                if pending:
                    pending.extend(tokens)
                else:
                    if _looks_like_header(tokens) and tokens[0].lower() not in _SUMMARY_LABELS:
                        header = [t.lower() for t in tokens]
                        continue
                    if header and _starts_data_record(tokens, header):
                        pending = list(tokens)
                    else:
                        continue
                if header and len(pending) >= len(header):
                    return _row_from_tokens(header, pending[:len(header)])
    except OSError:
        return None
    return None


def _parse_lis_fallback(path: Path) -> list[dict[str, float]]:
    data: dict[str, float] = {}
    rx = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_.$-]*)\s*=\s*([^\s]+)")
    for line in path.read_text(errors="ignore").splitlines():
        m = rx.match(line)
        if not m:
            continue
        val = safe_float(m.group(2))
        if val is not None:
            data[m.group(1).lower()] = float(val)
    return [data] if data else []


def _glob_files(run_dir: Path, patterns: tuple[str, ...]) -> list[Path]:
    files: list[Path] = []
    for pat in patterns:
        files.extend(run_dir.glob(pat))
    return sorted(set(p for p in files if p.is_file()))


def _measurement_candidates(job: Job, run_dir: Path) -> list[Path]:
    if job.deck.lower() == "bwrm":
        preferred, secondary = _TRAN_GLOBS, _DC_GLOBS
    else:
        preferred, secondary = _DC_GLOBS, _TRAN_GLOBS

    files = _glob_files(run_dir, preferred)
    if files:
        return files
    files = _glob_files(run_dir, secondary)
    if files:
        return files
    return _glob_files(run_dir, _FALLBACK_GLOBS)


def parse_run(
    job: Job,
    run_dir: Path,
    *,
    mode: str = "summary",
    tail_bytes: int = 2 * 1024 * 1024,
) -> ParsedRun:
    """Parse one run.

    mode="summary" (default):
      * MC: read PrimeSim avg/std/min/max directly from the file tail.
      * fixed: read only the first data row.
      * if summary rows are missing, automatically fall back to full samples.

    mode="full": read every MC sample (legacy/debug behavior).
    """
    files = _measurement_candidates(job, run_dir)
    measures: dict[str, list[float]] = {}
    stats: dict[str, dict[str, float]] = {}

    full_mode = str(mode).lower() in {"full", "samples", "raw"}
    if files and not full_mode:
        if job.is_mc:
            for path in files:
                file_stats = _parse_summary_rows(path, tail_bytes=tail_bytes)
                for name, values in file_stats.items():
                    stats.setdefault(name, {}).update(values)
            # PrimeSim summary is expected for MC. Fall back only if it is absent.
            if not stats:
                full_mode = True
            else:
                # The first MC sample carries no variation (nominal). Keep it so
                # fixed dependency values can be taken from the Grand MC run.
                for path in files:
                    row = _parse_first_data_row(path)
                    if row:
                        for name, value in row.items():
                            if name in stats:
                                stats[name]["nominal"] = value
                        break
        else:
            for path in files:
                row = _parse_first_data_row(path)
                if row:
                    for name, value in row.items():
                        measures.setdefault(name, []).append(value)
                    break

    if full_mode:
        rows: list[dict[str, float]] = []
        for path in files:
            rows.extend(_parse_table_file(path))
        ignored = {"mc_index", "alter#", "monte_carlo", "monte#", "index", "temper", "temperature"}
        for row in rows:
            for name, value in row.items():
                if name in ignored:
                    continue
                measures.setdefault(name, []).append(value)

    if not measures and not stats:
        lis_candidates = sorted(run_dir.glob("out*.lis")) + sorted(run_dir.glob("*.lis"))
        for path in lis_candidates:
            rows = _parse_lis_fallback(path)
            if rows:
                files.append(path)
                for row in rows:
                    for name, value in row.items():
                        measures.setdefault(name, []).append(value)
                break

    status = "PASS" if (measures or stats) else "PARSE_ERROR"
    error = "" if status == "PASS" else "No measurement table could be parsed"
    return ParsedRun(
        job=job,
        measures=measures,
        statistics=stats,
        source_files=[str(p) for p in files],
        status=status,
        error=error,
    )


# In-process memo: one run is checked several times per invocation (build, reuse
# index, submit). Keyed by the files' size/mtime, so any rewrite re-checks.
_COMPLETE_MEMO: dict[tuple, bool] = {}
_SUMMARY_TAIL_BYTES = 256 * 1024


def measurements_complete(run_dir: Path, *, deck: str = "", mc_enabled: bool = False,
                          mc_events: int = 0) -> bool:
    """True when the measure tables hold a whole simulation, judged by content.

    MC: avg and std summary rows (PrimeSim writes them after the last sample),
    or at least ``mc_events`` sample rows when there is no summary.
    Fixed: at least one data row. Empty and truncated tables are not complete.
    """
    files: list[Path] = []
    # Same family order as _measurement_candidates.
    families = (_TRAN_GLOBS, _DC_GLOBS) if deck.lower() == "bwrm" else (_DC_GLOBS, _TRAN_GLOBS)
    for family in (*families, _FALLBACK_GLOBS):
        files = _glob_files(run_dir, family)
        if files:
            break
    if not files:
        return False
    try:
        stats = [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in files]
    except OSError:
        return False
    key = (tuple(stats), bool(mc_enabled), int(mc_events or 0))
    if key not in _COMPLETE_MEMO:
        _COMPLETE_MEMO[key] = _tables_complete(files, bool(mc_enabled), int(mc_events or 0))
    return _COMPLETE_MEMO[key]


def _tables_complete(files: list[Path], mc_enabled: bool, mc_events: int) -> bool:
    if not mc_enabled:
        return any(_parse_first_data_row(p) for p in files)
    for path in files:
        summary = _parse_summary_rows(path, tail_bytes=_SUMMARY_TAIL_BYTES)
        if any("avg" in v and "std" in v for v in summary.values()):
            return True
    try:
        return sum(len(_parse_table_file(p)) for p in files) >= max(1, mc_events)
    except OSError:
        return False


def write_run_raw(parsed: ParsedRun, run_dir: Path) -> Path:
    """Write full per-sample arrays only when they were actually parsed."""
    out = run_dir / "raw_measures.csv.gz"
    names = sorted(parsed.measures)
    max_n = max((len(v) for v in parsed.measures.values()), default=0)
    with gzip.open(out, "wt", newline="", encoding="utf-8") as f:
        # Use bounded pandas batches to keep memory use predictable when
        # multiple large MC runs are parsed in parallel. Emit the header once.
        for start in range(0, max(max_n, 1), 1000):
            rows = (
                {"mc_index": i + 1, **{
                    n: parsed.measures[n][i] if i < len(parsed.measures[n]) else ""
                    for n in names
                }}
                for i in range(start, min(start + 1000, max_n))
            )
            f.write(_csv_text(["mc_index", *names], rows, header=(start == 0)))
    return out

# Incremental-parse cache schema. Bump when parser semantics change in a way
# that should invalidate previously cached parsed summaries.
PARSER_CACHE_VERSION = "2026.12.11-summary-nominal-v2"


def missing_medians(parsed: ParsedRun) -> bool:
    """True when an MC summary parse has no `med` value for some measure."""
    return bool(parsed.statistics) and any("med" not in v for v in parsed.statistics.values())


def add_sample_medians(parsed: ParsedRun, run_dir: Path) -> int:
    """Fill missing `med` statistics from every MC sample of the run.

    PrimeSim output without a median row would otherwise leave Grand median
    values empty. Reads the full sample table once; returns how many
    measures got a median.
    """
    import statistics as _stats
    values: dict[str, list[float]] = {}
    for path in _measurement_candidates(parsed.job, run_dir):
        for row in _parse_table_file(path):
            for name, value in row.items():
                if name in parsed.statistics and isinstance(value, (int, float)) and math.isfinite(value):
                    values.setdefault(name, []).append(float(value))
    added = 0
    for name, stats in parsed.statistics.items():
        if "med" not in stats and values.get(name):
            stats["med"] = float(_stats.median(values[name]))
            added += 1
    return added


def parse_source_signature(job: Job, run_dir: Path) -> list[dict[str, int | str]]:
    """Return a cheap signature for files that can affect parsing of one run.

    size + nanosecond mtime avoids re-reading large MC files only to determine
    whether they changed.  LIS files are included because parse_run can use them
    as a fallback when the measure table is absent/unreadable.
    """
    candidates = list(_measurement_candidates(job, run_dir))
    lis = sorted(set([*run_dir.glob("out*.lis"), *run_dir.glob("*.lis")]))
    files = sorted(set(p for p in [*candidates, *lis] if p.is_file()))
    out: list[dict[str, int | str]] = []
    for path in files:
        try:
            st = path.stat()
        except OSError:
            continue
        out.append({
            "path": path.name,
            "size": int(st.st_size),
            "mtime_ns": int(st.st_mtime_ns),
        })
    return out
