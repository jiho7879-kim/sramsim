"""Simulation reuse across modes based on the effective simulation input.

A simulation fingerprint is derived from what actually reaches the simulator:
the rendered include content (temperature, VOP, MC settings, seed, geometry),
the rendered deck content (corner, SPICE library, device models, deck type),
and the simulator executable/version. Mode names, run IDs, and the run.in
title line are intentionally excluded, so two jobs from different modes with
identical electrical inputs share one fingerprint and one PrimeSim execution.

Two fingerprints exist per run directory:

* ``simulation_fingerprint`` in run_metadata.json is the *intended* input of
  the latest build. build_job overwrites it on every rebuild.
* The *results* fingerprint describes the input that actually ran and produced
  the measure outputs. Its evidence lives in run_status.json (recorded at
  submit time) or, for runs whose metadata was rebuilt afterwards, in the
  ``completed_fingerprint`` block that build_job adopted from the previous
  status right before overwriting the metadata.

Reuse decisions always use the results fingerprint, in this priority order:

1. ``run_status.json["simulation_fingerprint"]``, verified by recomputing the
   fingerprint from the run's shared include/deck files and the simulator
   command recorded in the same status file.
2. ``run_metadata.json["completed_fingerprint"]``, adopted by the builder from
   the pre-rebuild status of a completed run.
3. Legacy reconstruction from the shared files plus the status command, only
   for untouched legacy metadata that carries neither fingerprint key.
4. A fingerprint key that exists but is null or fails verification marks the
   results unverifiable and forces a fresh simulation.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from .parser import measurements_complete
from .utils import write_json


FINGERPRINT_VERSION = 1

# Same PrimeSim measure-file families the runner treats as proof of completion.
MEASURE_GLOBS = ("out.md*", "out.mt*", "out.ms*", "out.ma*", "*.md*", "*.mt*", "*.ms*", "*.ma*")

STATUS_FILE = "run_status.json"
METADATA_FILE = "run_metadata.json"


def reuse_enabled(cfg: dict[str, Any]) -> bool:
    return bool(cfg.get("reuse", {}).get("enabled", True))


def simulator_identity(cfg: dict[str, Any]) -> dict[str, str]:
    sim = cfg.get("simulator", {})
    return {
        "executable": str(sim.get("executable", "primesim_sub")),
        "version": str(sim.get("version", "")).strip(),
    }


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fingerprint_from_hashes(
    include_sha256: str, deck_sha256: str, simulator: dict[str, str]
) -> dict[str, Any]:
    combined = _sha256(
        "|".join((include_sha256, deck_sha256, simulator["executable"], simulator["version"]))
    )
    return {
        "version": FINGERPRINT_VERSION,
        "fingerprint": combined,
        "include_sha256": include_sha256,
        "deck_sha256": deck_sha256,
        "simulator": dict(simulator),
    }


def compute_fingerprint(
    include_text: str, deck_body_text: str, simulator: dict[str, str]
) -> dict[str, Any]:
    return fingerprint_from_hashes(_sha256(include_text), _sha256(deck_body_text), simulator)


def has_measure_outputs(run_dir: Path) -> bool:
    for pattern in MEASURE_GLOBS:
        if any(p.is_file() for p in run_dir.glob(pattern)):
            return True
    return False


def has_results(run_dir: Path) -> bool:
    """True when this run has complete measure outputs, judged by content.

    An empty or truncated table (killed simulation) does not count.

    Reused runs hold no measure files of their own; their results live in the
    source directory recorded in the metadata reuse block, so resolution goes
    through resolved_result_dir().
    """
    metadata = read_metadata(run_dir) or {}
    return measurements_complete(
        resolved_result_dir(run_dir),
        deck=str(metadata.get("deck") or ""),
        mc_enabled=bool(metadata.get("mc_enabled")),
        mc_events=int(metadata.get("mc_events") or 0),
    )


def read_metadata(run_dir: Path) -> dict[str, Any] | None:
    path = run_dir / METADATA_FILE
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def read_status(run_dir: Path) -> dict[str, Any] | None:
    path = run_dir / STATUS_FILE
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _valid_fingerprint_block(fp: Any) -> dict[str, Any] | None:
    if not isinstance(fp, dict):
        return None
    if fp.get("version") != FINGERPRINT_VERSION:
        return None
    if not fp.get("fingerprint") or not isinstance(fp.get("simulator"), dict):
        return None
    return fp


def _shared_file_hashes(run_dir: Path, metadata: dict[str, Any]) -> tuple[str, str] | None:
    include_rel = metadata.get("shared_include")
    deck_rel = metadata.get("shared_deck")
    if not include_rel or not deck_rel:
        return None
    try:
        include_text = (run_dir / include_rel).read_text(encoding="utf-8")
        deck_text = (run_dir / deck_rel).read_text(encoding="utf-8")
    except OSError:
        return None
    return _sha256(include_text), _sha256(deck_text)


def simulator_from_status(status: dict[str, Any]) -> dict[str, str] | None:
    """Recover the simulator identity from the recorded primesim command.

    The command shape is fixed by primesim_command(): [exe, "-spice", "-v",
    version, "-short", "-i", "run.in", "-o", "out"], so index "-v" is exact.
    """
    cmd = status.get("command")
    if not isinstance(cmd, list) or not cmd:
        return None
    try:
        idx = cmd.index("-v")
        version = str(cmd[idx + 1]).strip()
    except (ValueError, IndexError):
        return None
    if not version:
        return None
    return {"executable": str(cmd[0]), "version": version}


def _is_completed(status: dict[str, Any]) -> bool:
    state = str(status.get("state", "")).upper()
    if state == "COMPLETED":
        return True
    # Very old status files recorded only a returncode; with real measure
    # output present this still proves the simulation produced results.
    if not state and status.get("returncode") == 0:
        return True
    return False


def _reconstruct_from_files(
    run_dir: Path, metadata: dict[str, Any], status: dict[str, Any]
) -> dict[str, Any] | None:
    """Build a fingerprint purely from on-disk shared files + recorded command."""
    hashes = _shared_file_hashes(run_dir, metadata)
    if hashes is None:
        return None
    sim = simulator_from_status(status)
    if sim is None:
        return None
    return fingerprint_from_hashes(hashes[0], hashes[1], sim)


def status_fingerprint(
    status: dict[str, Any], run_dir: Path, metadata: dict[str, Any]
) -> dict[str, Any] | None:
    """Verify the status-recorded fingerprint hex against the shared files.

    The status stores only the hex fingerprint id (small and stable across
    status rewrites by cleanup). Verification recomputes the fingerprint from
    the run's current shared include/deck files and the simulator identity
    recovered from the command recorded in the same status file, so a drift
    of either the shared content or the simulator invalidates the claim.
    """
    hex_id = status.get("simulation_fingerprint")
    if not isinstance(hex_id, str) or not hex_id:
        return None
    hashes = _shared_file_hashes(run_dir, metadata)
    if hashes is None:
        return None
    sim = simulator_from_status(status)
    if sim is None:
        return None
    recomputed = fingerprint_from_hashes(hashes[0], hashes[1], sim)
    if recomputed["fingerprint"] != hex_id:
        return None
    return recomputed


def adopt_completed_fingerprint(run_dir: Path) -> dict[str, Any] | None:
    """Capture the results fingerprint of a completed run before its metadata
    is overwritten by a rebuild.

    Returns the verified fingerprint block, or None when this run has no
    usable completed results. The caller stores the return value (or None)
    under ``completed_fingerprint`` in the new metadata, which keeps the
    key present even for unverifiable runs so they are never mistaken for
    untouched legacy metadata later.
    """
    status = read_status(run_dir)
    if status is None or not _is_completed(status):
        return None
    if not has_results(run_dir):
        return None
    metadata = read_metadata(run_dir)
    if metadata is None:
        return None
    return results_fingerprint(run_dir, status, metadata)


def results_fingerprint(
    run_dir: Path,
    status: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Return the verified fingerprint of the input that produced this run's
    measure outputs, or None when it cannot be established.

    Priority: status-recorded -> metadata adopted -> legacy reconstruction.
    A metadata fingerprint key that exists but holds a null/unverifiable
    value blocks legacy reconstruction so unverifiable results are re-run.
    """
    if status is None:
        status = read_status(run_dir)
    if metadata is None:
        metadata = read_metadata(run_dir)
    if status is None or metadata is None:
        return None

    fp = status_fingerprint(status, run_dir, metadata)
    if fp is not None:
        return fp

    # Untouched legacy metadata has neither key; rebuilt metadata always has
    # completed_fingerprint (possibly null). Only the untouched case may fall
    # back to reconstruction.
    has_adopted = "completed_fingerprint" in metadata
    has_intended = "simulation_fingerprint" in metadata
    adopted = _valid_fingerprint_block(metadata.get("completed_fingerprint"))
    if adopted is not None:
        # The adopted block was verified by build_job against the pre-rebuild
        # files, so it is trusted as-is: the run's shared files may since have
        # been rebuilt for a different input (X -> Y -> back to X), which must
        # not erase the evidence of what actually produced its measure files.
        return adopted
    if not has_adopted and not has_intended and _is_completed(status):
        return _reconstruct_from_files(run_dir, metadata, status)
    return None


def completed_run_matches(
    run_dir: Path,
    status: dict[str, Any] | None,
    expected: dict[str, Any] | None,
) -> bool:
    """True when this run's existing results really came from ``expected``."""
    if expected is None:
        return False
    if status is None:
        status = read_status(run_dir)
    if status is None or not _is_completed(status):
        return False
    if not has_results(run_dir):
        return False
    actual = results_fingerprint(run_dir, status)
    return actual is not None and actual["fingerprint"] == expected["fingerprint"]


def current_fingerprint(run_dir: Path) -> dict[str, Any] | None:
    """Return the intended-input fingerprint recorded by the latest build."""
    metadata = read_metadata(run_dir)
    if metadata is None:
        return None
    return _valid_fingerprint_block(metadata.get("simulation_fingerprint"))


def verify_source_run(
    run_dir: Path, fingerprint: dict[str, Any]
) -> dict[str, Any] | None:
    """Verify one candidate source run and return its provenance block.

    Returns None when the run is not COMPLETED, has no measure output, cannot
    be verified against the requested fingerprint, or is a legacy run whose
    inputs/simulator cannot be reconstructed.
    """
    status = read_status(run_dir)
    if status is None or not _is_completed(status):
        return None
    if not has_results(run_dir):
        return None
    metadata = read_metadata(run_dir)
    if metadata is None:
        return None

    actual = results_fingerprint(run_dir, status, metadata)
    if actual is None:
        return None
    # Only untouched legacy metadata (neither fingerprint key) required the
    # reconstruction path inside results_fingerprint().
    legacy_adopted = (
        "completed_fingerprint" not in metadata
        and "simulation_fingerprint" not in metadata
    )
    if actual["fingerprint"] != fingerprint["fingerprint"]:
        return None

    if legacy_adopted:
        # Upgrade the source metadata in place so future scans skip the
        # legacy reconstruction. The adopted results fingerprint is stored
        # under completed_fingerprint (not simulation_fingerprint, which the
        # builder owns as the intended-input record).
        metadata["completed_fingerprint"] = actual
        write_json(run_dir / METADATA_FILE, metadata)

    return {
        "reused": True,
        "source_run_id": str(metadata.get("run_id") or run_dir.name),
        "source_dir": run_dir.name,
        "source_dir_abs": str(run_dir),
        "simulation_fingerprint": fingerprint["fingerprint"],
        "simulator_version": fingerprint["simulator"]["version"],
        "verified_at_epoch": time.time(),
        "legacy_adopted": legacy_adopted,
        "verification": "shared-content-hash",
    }


class ReuseIndex:
    """One-pass index of completed runs under runs_root, keyed by results
    fingerprint.

    Only runs that are COMPLETED with measure outputs and a verifiable
    results fingerprint are indexed, so find_source() re-verifies exactly the
    candidates that could legitimately serve as a reuse source.
    """

    def __init__(self, runs_root: Path):
        self.runs_root = runs_root
        self._by_fp: dict[str, list[Path]] = {}
        self._scan()

    def _scan(self) -> None:
        if not self.runs_root.exists():
            return
        for child in sorted(self.runs_root.iterdir()):
            if not child.is_dir() or child.name == "_shared":
                continue
            status = read_status(child)
            if status is None or not _is_completed(status):
                continue
            if not has_results(child):
                continue
            metadata = read_metadata(child)
            if metadata is None:
                continue
            fp = results_fingerprint(child, status, metadata)
            if fp is not None:
                self._by_fp.setdefault(fp["fingerprint"], []).append(child)

    def find_source(
        self, fingerprint: dict[str, Any], exclude_run_id: str
    ) -> dict[str, Any] | None:
        """Return provenance for the first verified completed run with the
        requested fingerprint, or None when every candidate fails verification."""
        candidates = [
            path
            for path in self._by_fp.get(fingerprint["fingerprint"], [])
            if path.name != exclude_run_id
        ]
        for run_dir in sorted(candidates, key=lambda p: p.name):
            provenance = verify_source_run(run_dir, fingerprint)
            if provenance is not None:
                return provenance
        return None


def record_reuse(run_dir: Path, provenance: dict[str, Any]) -> None:
    """Persist the reuse provenance block into the current run's metadata."""
    metadata = read_metadata(run_dir) or {}
    metadata["reuse"] = provenance
    write_json(run_dir / METADATA_FILE, metadata)


def clear_reuse(run_dir: Path) -> None:
    """Drop a stale reuse block when this run is submitted for real."""
    metadata = read_metadata(run_dir)
    if metadata is not None and "reuse" in metadata:
        metadata.pop("reuse")
        write_json(run_dir / METADATA_FILE, metadata)


def resolved_result_dir(run_dir: Path) -> Path:
    """Return the directory holding this run's measure outputs.

    Reused runs have no measure files of their own; their results live in the
    verified source run directory recorded in the metadata reuse block. When
    the source is unavailable the run's own (empty) directory is returned so
    the parser reports a clear PARSE_ERROR instead of silently hiding the run.
    """
    metadata = read_metadata(run_dir)
    if metadata is not None:
        reuse = metadata.get("reuse")
        if isinstance(reuse, dict) and reuse.get("reused"):
            source = reuse.get("source_dir")
            if source:
                source_dir = run_dir.parent / str(source)
                if source_dir.is_dir():
                    return source_dir
    return run_dir
