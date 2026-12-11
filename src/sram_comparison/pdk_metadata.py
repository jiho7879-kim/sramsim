"""Non-destructive, bounded read of the PDK header in a SPICE .lib file.

The library is never changed or traversed in full.  Failure to read the header
is represented as missing metadata, not as a fabricated Node/Platform/Version.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

HEADER_PATTERN = re.compile(r"^\s*\*\s*PDK\s+Version\s*:\s*(\S+)", re.IGNORECASE)
VERSION_PATTERN = re.compile(r"^(?P<node>[A-Za-z0-9][A-Za-z0-9_.]*)_(?P<platform>[A-Za-z0-9.]+)-(?P<version>V[A-Za-z0-9._-]+)$", re.IGNORECASE)
HEADER_BYTE_LIMIT = 128 * 1024
HEADER_LINE_LIMIT = 1500


def parse_pdk_version(value: str) -> dict[str, str]:
    """AAA_B-V0.0.0.1 -> Node AAA, Platform B, Version V0.0.0.1.

    The last underscore before '-V' separates node and platform so process
    node names may contain earlier underscores.
    """
    token = value.strip()
    match = VERSION_PATTERN.fullmatch(token)
    if not match:
        return {"pdk_node": "", "pdk_platform": "", "pdk_version": "", "pdk_full_version": token,
                "pdk_status": "INVALID_FORMAT"}
    return {"pdk_node": match.group("node"), "pdk_platform": match.group("platform"),
            "pdk_version": match.group("version"), "pdk_full_version": token, "pdk_status": "OK"}


@lru_cache(maxsize=512)
def _read_header_cached(filename: str, size: int, mtime_ns: int) -> dict[str, str]:
    try:
        with open(filename, "rb") as handle:
            chunk = handle.read(HEADER_BYTE_LIMIT)
        for raw_line in chunk.splitlines()[:HEADER_LINE_LIMIT]:
            line = raw_line.decode("utf-8", errors="replace")
            match = HEADER_PATTERN.search(line)
            if match:
                return parse_pdk_version(match.group(1))
    except OSError:
        return {"pdk_node": "", "pdk_platform": "", "pdk_version": "",
                "pdk_full_version": "", "pdk_status": "UNREADABLE"}
    return {"pdk_node": "", "pdk_platform": "", "pdk_version": "",
            "pdk_full_version": "", "pdk_status": "NOT_FOUND_IN_HEADER"}


def read_pdk_metadata(spice_lib: str, *, base_dir: Path | None = None) -> dict[str, str]:
    """Best-effort PDK header extraction, independent of GUI/CLI.

    Relative lib paths resolve against the YAML directory for metadata lookup.
    This does not rewrite the path submitted to PrimeSim.
    """
    result = {"pdk_node": "", "pdk_platform": "", "pdk_version": "",
              "pdk_full_version": "", "pdk_status": "MISSING_FILE"}
    filename = str(spice_lib or "").strip()
    if not filename:
        return result
    path = Path(filename).expanduser()
    if not path.is_absolute() and base_dir is not None:
        path = base_dir / path
    try:
        stat = path.stat()
        if not path.is_file():
            return result
        return dict(_read_header_cached(str(path.resolve()), stat.st_size, stat.st_mtime_ns))
    except OSError:
        return result


def model_pdk(cfg: dict[str, Any], model_key: str | None) -> dict[str, str]:
    if not model_key:
        return {"pdk_node": "", "pdk_platform": "", "pdk_version": "",
                "pdk_full_version": "", "pdk_status": "NOT_CONFIGURED"}
    model = cfg.get("models", {}).get(model_key, {})
    return {key: str(model.get(key) or "") for key in
            ("pdk_node", "pdk_platform", "pdk_version", "pdk_full_version", "pdk_status")}


def pair_columns(cfg: dict[str, Any]) -> dict[str, str]:
    """Stable machine-readable columns for cross-model CSV reports."""
    from .config import target_model_key
    columns: dict[str, str] = {}
    for label, key in (("Baseline", cfg["comparison"]["baseline"]),
                       ("Target", target_model_key(cfg))):
        info = model_pdk(cfg, key)
        columns.update({f"{label} PDK Node": info["pdk_node"],
                        f"{label} PDK Platform": info["pdk_platform"],
                        f"{label} PDK Version": info["pdk_version"],
                        f"{label} PDK Status": info["pdk_status"]})
    return columns


PAIR_FIELDS = [f"{who} PDK {field}" for who in ("Baseline", "Target")
               for field in ("Node", "Platform", "Version", "Status")]
MODEL_FIELDS = ["PDK Node", "PDK Platform", "PDK Version", "PDK Status"]


def model_columns(cfg: dict[str, Any], model_key: str) -> dict[str, str]:
    info = model_pdk(cfg, model_key)
    return {"PDK Node": info["pdk_node"], "PDK Platform": info["pdk_platform"],
            "PDK Version": info["pdk_version"], "PDK Status": info["pdk_status"]}
