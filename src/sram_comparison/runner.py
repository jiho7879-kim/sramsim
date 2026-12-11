from __future__ import annotations

import getpass
import json
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from pathlib import Path
from typing import Any

from .models import Job
from .reuse import (
    ReuseIndex, clear_reuse, completed_run_matches, current_fingerprint,
    record_reuse, reuse_enabled, verify_source_run,
)
from .utils import write_json


# PrimeSim/LSF submission commonly prints: "Job <123456> is submitted ...".
# Keep the parser intentionally permissive because internal wrappers may add text.
_LSF_JOB_PATTERNS = (
    re.compile(r"Job\s*<\s*(\d+)(?:\[[^>]+\])?\s*>", re.IGNORECASE),
    re.compile(r"\bjob(?:\s*id)?\s*[:=]\s*(\d+)\b", re.IGNORECASE),
)

_MEASURE_GLOBS = ("out.md*", "out.mt*", "out.ms*", "out.ma*", "*.md*", "*.mt*", "*.ms*", "*.ma*")


def primesim_command(cfg: dict[str, Any], run_dir: Path) -> list[str]:
    sim = cfg["simulator"]
    executable = str(sim.get("executable", "primesim_sub"))
    version = str(sim.get("version", "")).strip()
    if not version:
        raise ValueError("simulator.version must be set before running PrimeSim")
    return [executable, "-spice", "-v", version, "-short", "-i", "run.in", "-o", "out"]


def extract_lsf_job_ids(text: str) -> list[str]:
    """Extract unique base LSF job IDs from primesim_sub/bsub-like output."""
    found: list[str] = []
    for pattern in _LSF_JOB_PATTERNS:
        for m in pattern.finditer(text or ""):
            jid = m.group(1)
            if jid not in found:
                found.append(jid)
    return found


def _has_measure_outputs(run_dir: Path) -> bool:
    for pattern in _MEASURE_GLOBS:
        if any(p.is_file() for p in run_dir.glob(pattern)):
            return True
    return False


def _load_status(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def run_job(cfg: dict[str, Any], job: Job, run_dir: Path, force: bool = False) -> dict[str, Any]:
    """Submit one PrimeSim job.

    primesim_sub may either block until PrimeSim finishes or return immediately after
    submitting an LSF job. The returned record therefore distinguishes SUBMITTED from
    COMPLETED; run_all() performs the LSF wait before parsing/reporting.
    """
    status_file = run_dir / "run_status.json"
    old = _load_status(status_file)
    fp_now = current_fingerprint(run_dir)

    if old and not force:
        state = str(old.get("state", "")).upper()
        # Reuse completed results only when their verified results fingerprint
        # matches this build's intended input. completed_run_matches also
        # covers legacy returncode-only statuses and reused runs whose
        # outputs live in the resolved source directory.
        if fp_now is not None and completed_run_matches(run_dir, old, fp_now):
            old["reused"] = True
            # A model library may have been previously run before PDK provenance
            # columns existed.  Annotate the retained status without resubmitting.
            old.update({"model_key": job.model_key, "pdk_node": job.pdk_node,
                        "pdk_platform": job.pdk_platform, "pdk_version": job.pdk_version,
                        "pdk_full_version": job.pdk_full_version, "pdk_status": job.pdk_status})
            write_json(status_file, old)
            return old
        # Reattach a pending/running job only when it was submitted for this
        # build's inputs (or nothing was recorded).
        if state == "SUBMITTED" and old.get("job_ids"):
            sfp = old.get("simulation_fingerprint")
            if sfp is None or (fp_now is not None and sfp == fp_now["fingerprint"]):
                old["reused"] = True
                return old

    clear_reuse(run_dir)
    cmd = primesim_command(cfg, run_dir)
    started = time.time()
    proc = subprocess.run(cmd, cwd=run_dir, text=True, capture_output=True)
    combined = f"{proc.stdout}\n{proc.stderr}"
    job_ids = extract_lsf_job_ids(combined)

    if proc.returncode != 0:
        state = "SUBMIT_ERROR"
    elif job_ids:
        # Even if a measure file is already visible, an LSF ID means the scheduler is
        # authoritative; wait until this tracked job leaves PEND/RUN/etc.
        state = "SUBMITTED"
    elif _has_measure_outputs(run_dir):
        # primesim_sub behaved synchronously and the simulation really completed.
        state = "COMPLETED"
    else:
        # A zero return code without either an LSF ID or a measure result is ambiguous.
        # Do not let the pipeline continue into parsing as if the simulation finished.
        state = "SUBMIT_UNKNOWN"

    result = {
        "run_id": job.run_id,
        "model_key": job.model_key,
        "pdk_node": job.pdk_node, "pdk_platform": job.pdk_platform,
        "pdk_version": job.pdk_version, "pdk_full_version": job.pdk_full_version,
        "pdk_status": job.pdk_status,
        "command": cmd,
        "returncode": proc.returncode,
        "state": state,
        "job_ids": job_ids,
        "elapsed_submit_sec": time.time() - started,
        "stdout": proc.stdout[-20000:],
        "stderr": proc.stderr[-20000:],
        "submitted_at_epoch": started,
        "reused": False,
        # Hex id only: results_fingerprint() re-verifies it by recomputing
        # from the shared file hashes plus this command's simulator identity.
        "simulation_fingerprint": fp_now["fingerprint"] if fp_now is not None else None,
    }
    write_json(status_file, result)
    return result



def cleanup_run_artifacts(cfg: dict[str, Any], run_dir: Path, *, completed: bool = True) -> list[str]:
    """Remove configured non-essential PrimeSim artifacts from one run directory.

    Measurement tables, run.in, run metadata/status, and .lis files are intentionally
    preserved. Failed/non-completed runs are kept intact by default for debugging.
    """
    ccfg = cfg.get("cleanup", {})
    if not bool(ccfg.get("enabled", True)):
        return []
    if bool(ccfg.get("completed_only", True)) and not completed:
        return []
    patterns = ccfg.get("patterns", [])
    removed: list[str] = []
    seen: set[Path] = set()
    for pattern in patterns:
        for path in run_dir.glob(str(pattern)):
            if path in seen or not path.exists():
                continue
            seen.add(path)
            try:
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
                removed.append(path.name)
            except FileNotFoundError:
                pass
    return removed


def cleanup_completed_runs(cfg: dict[str, Any], runs_root: Path, results: list[dict[str, Any]]) -> int:
    count = 0
    for result in results:
        state = str(result.get("state", "")).upper()
        if state != "COMPLETED":
            continue
        run_dir = runs_root / result["run_id"]
        removed = cleanup_run_artifacts(cfg, run_dir, completed=True)
        if removed:
            result["cleanup_removed"] = removed
            write_json(run_dir / "run_status.json", result)
            count += len(removed)
    if count:
        print(f"[cleanup] removed {count} non-essential artifact(s) from completed runs", flush=True)
    return count


def cleanup_existing_completed_runs(cfg: dict[str, Any], runs_root: Path) -> int:
    """Cleanup completed runs already present on disk (useful after parse-report)."""
    if not runs_root.exists():
        return 0
    count = 0
    for run_dir in runs_root.iterdir():
        if not run_dir.is_dir() or run_dir.name == "_shared":
            continue
        status = _load_status(run_dir / "run_status.json") or {}
        state = str(status.get("state", "")).upper()
        if state != "COMPLETED":
            continue
        removed = cleanup_run_artifacts(cfg, run_dir, completed=True)
        if removed:
            status["cleanup_removed"] = sorted(set(status.get("cleanup_removed", [])) | set(removed))
            write_json(run_dir / "run_status.json", status)
            count += len(removed)
    if count:
        print(f"[cleanup] removed {count} non-essential artifact(s) from existing completed runs", flush=True)
    return count

def _scheduler_cfg(cfg: dict[str, Any]) -> dict[str, Any]:
    return cfg.get("scheduler", {})


def _query_lsf_states(cfg: dict[str, Any]) -> dict[str, set[str]]:
    """Return {base_job_id: {states...}} for the current user's jobs in the queue.

    `-a` is intentional: it keeps recently DONE/EXIT jobs visible, preventing a race
    where a very short job finishes between submission and the first bjobs poll.
    """
    scfg = _scheduler_cfg(cfg)
    bjobs = str(scfg.get("bjobs_executable", "bjobs"))
    queue = str(scfg.get("queue", "pss_short"))
    user = str(scfg.get("user") or getpass.getuser())

    cmd = [bjobs, "-a", "-u", user, "-q", queue, "-noheader", "-o", "jobid stat"]
    try:
        proc = subprocess.run(cmd, text=True, capture_output=True)
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"Cannot execute '{bjobs}'. LSF waiting is enabled for queue '{queue}', "
            "but bjobs is not available in PATH."
        ) from exc

    # Some LSF installations use a non-zero return code when no job matches.
    # Empty stdout is therefore not an error by itself.
    if proc.returncode != 0 and proc.stdout.strip():
        raise RuntimeError(
            f"bjobs failed while checking queue '{queue}' (returncode={proc.returncode}):\n"
            f"{proc.stderr.strip()}"
        )

    states: dict[str, set[str]] = {}
    for line in proc.stdout.splitlines():
        tokens = line.split()
        if len(tokens) < 2:
            continue
        base = tokens[0].split("[", 1)[0]
        states.setdefault(base, set()).add(tokens[1].upper())
    return states


def wait_for_lsf_jobs(cfg: dict[str, Any], tracked_job_ids: set[str]) -> None:
    if not tracked_job_ids:
        return

    scfg = _scheduler_cfg(cfg)
    enabled = bool(scfg.get("enabled", True))
    if not enabled:
        raise RuntimeError(
            "PrimeSim returned LSF job IDs, but scheduler.enabled=false. "
            "Enable scheduler waiting to prevent parsing pending jobs."
        )

    queue = str(scfg.get("queue", "pss_short"))
    poll = max(1.0, float(scfg.get("poll_interval_sec", 30)))
    timeout = float(scfg.get("timeout_sec", 0))  # 0 => no overall timeout
    settle = max(0.0, float(scfg.get("settle_sec", 2)))
    initial_delay = max(0.0, float(scfg.get("initial_poll_delay_sec", 2)))
    visibility_timeout = max(poll, float(scfg.get("visibility_timeout_sec", 60)))
    start = time.time()
    seen: set[str] = set()
    terminal_ok = {"DONE"}
    terminal_fail = {"EXIT", "ZOMBI"}

    print(
        f"[LSF] tracking {len(tracked_job_ids)} submitted job(s) in queue={queue}; "
        f"poll={poll:g}s",
        flush=True,
    )
    if initial_delay:
        time.sleep(initial_delay)

    previous_signature: tuple[int, tuple[tuple[str, int], ...], int] | None = None
    while True:
        all_states = _query_lsf_states(cfg)
        tracked_states = {jid: all_states[jid] for jid in tracked_job_ids if jid in all_states}
        seen.update(tracked_states)

        failed = {
            jid: st
            for jid, st in tracked_states.items()
            if st & terminal_fail
        }
        if failed:
            details = ", ".join(f"{jid}:{'/'.join(sorted(st))}" for jid, st in sorted(failed.items()))
            raise RuntimeError(f"LSF job failure detected in queue '{queue}': {details}")

        active: dict[str, set[str]] = {}
        for jid, states in tracked_states.items():
            # For an array/base ID, consider it active if any element is non-terminal.
            if any(state not in terminal_ok | terminal_fail for state in states):
                active[jid] = states

        unseen = tracked_job_ids - seen
        if not active and not unseen:
            if settle:
                time.sleep(settle)
            print(f"[LSF] all tracked jobs are DONE in queue={queue}.", flush=True)
            return

        if unseen and time.time() - start > visibility_timeout:
            sample = ",".join(sorted(unseen)[:20])
            raise RuntimeError(
                f"Submitted LSF job IDs were not visible in bjobs -a for {visibility_timeout:g}s "
                f"in queue '{queue}'. Unseen IDs: {sample}. "
                "Check the configured queue/user and primesim_sub submission output."
            )

        status_counts: Counter[str] = Counter()
        for states in active.values():
            for state in states:
                status_counts[state] += 1
        signature = (len(active), tuple(sorted(status_counts.items())), len(unseen))
        if signature != previous_signature:
            detail = " ".join(f"{k}={v}" for k, v in sorted(status_counts.items())) or "no-active-state"
            extra = f" unseen={len(unseen)}" if unseen else ""
            print(
                f"[LSF] waiting: {len(active)}/{len(tracked_job_ids)} active "
                f"({detail}){extra}",
                flush=True,
            )
            previous_signature = signature

        if timeout > 0 and time.time() - start > timeout:
            remaining = ",".join(sorted(set(active) | unseen)[:20])
            raise TimeoutError(
                f"Timed out after {timeout:g}s waiting for LSF queue '{queue}'. "
                f"Remaining tracked job IDs: {remaining}"
            )
        time.sleep(poll)


def _finalize_after_wait(runs_root: Path, results: list[dict[str, Any]]) -> None:
    finished = time.time()
    for result in results:
        run_dir = runs_root / result["run_id"]
        status_file = run_dir / "run_status.json"
        if result.get("state") == "SUBMITTED":
            result["state"] = "COMPLETED" if _has_measure_outputs(run_dir) else "FINISHED_NO_MEASURE"
            result["finished_at_epoch"] = finished
            result["elapsed_total_sec"] = finished - float(result.get("submitted_at_epoch", finished))
            write_json(status_file, result)


def run_all(cfg: dict[str, Any], jobs: list[Job], runs_root: Path, force: bool = False) -> list[dict[str, Any]]:
    """Submit runs in parallel, then wait for this invocation's LSF jobs.

    Submission concurrency only accelerates the ``primesim_sub`` calls; actual simulation
    concurrency/license control remains under LSF/PrimeSim. Completed jobs are reused and
    previously SUBMITTED jobs are reattached without duplicate submission. Before
    submission, each job may also adopt a verified completed run with an identical
    simulation fingerprint (different mode/run_id) instead of submitting again.
    """
    submission = cfg.get("submission", {})
    max_workers = max(1, int(submission.get("max_workers", 8)))
    stagger = max(0.0, float(submission.get("stagger_sec", 0)))

    results_by_run: dict[str, dict[str, Any]] = {}
    tracked: set[str] = set()
    total = len(jobs)
    reuse_index: ReuseIndex | None = None

    def try_fingerprint_reuse(job: Job) -> dict[str, Any] | None:
        """Cross-run-id reuse: adopt a verified completed run whose effective
        simulation input is identical, regardless of mode/purpose/run_id.

        Jobs whose own run is already COMPLETED or SUBMITTED are left to the
        normal run_job path, which owns those cases.
        """
        nonlocal reuse_index
        if force or not reuse_enabled(cfg):
            return None
        run_dir = runs_root / job.run_id
        fp = current_fingerprint(run_dir)
        if fp is None:
            return None
        old = _load_status(run_dir / "run_status.json")
        if old is not None:
            state = str(old.get("state", "")).upper()
            if state == "COMPLETED" and _has_measure_outputs(run_dir) \
                    and completed_run_matches(run_dir, old, fp):
                return None
            if state == "SUBMITTED" and old.get("job_ids"):
                return None
        if reuse_index is None:
            reuse_index = ReuseIndex(runs_root)
        provenance = reuse_index.find_source(fp, job.run_id)
        if provenance is None:
            return None
        record_reuse(run_dir, provenance)
        result = {
            "run_id": job.run_id,
            "model_key": job.model_key,
            "pdk_node": job.pdk_node, "pdk_platform": job.pdk_platform,
            "pdk_version": job.pdk_version, "pdk_full_version": job.pdk_full_version,
            "pdk_status": job.pdk_status,
            "command": None,
            "returncode": 0,
            "state": "COMPLETED",
            "job_ids": [],
            "reused": True,
            "reused_from": provenance["source_run_id"],
            "completed_via": "fingerprint-reuse",
            "simulation_fingerprint": fp["fingerprint"],
        }
        write_json(run_dir / "run_status.json", result)
        return result

    candidates: list[Job] = []
    reused_count = 0
    for job in jobs:
        reused_result = try_fingerprint_reuse(job)
        if reused_result is not None:
            results_by_run[job.run_id] = reused_result
            reused_count += 1
            print(
                f"[reuse] {job.run_id} -> reused completed result from "
                f"{reused_result['reused_from']}",
                flush=True,
            )
        else:
            candidates.append(job)

    # Same-batch dedup: jobs with different run IDs (e.g. different purposes) but
    # an identical effective simulation input are submitted once. The leader is
    # the job whose own run already holds/tracks those results, otherwise the
    # first one; followers adopt the leader's verified result after the wait.
    to_submit, followers = _group_same_fingerprint(cfg, candidates, runs_root, force)

    def submit_one(job: Job) -> tuple[Job, dict[str, Any]]:
        run_dir = runs_root / job.run_id
        return job, run_job(cfg, job, run_dir, force=force)

    print(
        f"[submit] {len(to_submit)} job(s) to submit, {reused_count} reused, "
        f"{len(followers)} same-batch duplicate(s), max_workers={max_workers}",
        flush=True,
    )
    with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="primesim-submit") as pool:
        futures = []
        for job in to_submit:
            futures.append(pool.submit(submit_one, job))
            if stagger:
                time.sleep(stagger)

        completed = 0
        for fut in as_completed(futures):
            job, result = fut.result()
            completed += 1
            results_by_run[job.run_id] = result
            print(f"[submit {completed}/{len(to_submit)}] {job.run_id} -> {result.get('state')}", flush=True)

            if result.get("state") == "SUBMIT_ERROR":
                raise RuntimeError(
                    f"PrimeSim submission failed for {job.run_id} (returncode={result.get('returncode')}).\n"
                    f"{result.get('stderr', '')[-4000:]}"
                )
            if result.get("state") == "SUBMIT_UNKNOWN":
                run_dir = runs_root / job.run_id
                raise RuntimeError(
                    f"PrimeSim submission for {job.run_id} returned success but no LSF job ID and no measure output. "
                    "Cannot safely decide whether the job is pending. Check primesim_sub stdout/stderr in "
                    f"{run_dir / 'run_status.json'}."
                )
            # Reused completed jobs may retain historical LSF IDs for audit.
            # Only pending submissions (new or reattached) need monitoring.
            if result.get("state") == "SUBMITTED":
                tracked.update(str(j) for j in result.get("job_ids", []))

    wait_for_lsf_jobs(cfg, tracked)
    _finalize_after_wait(runs_root, [results_by_run[j.run_id] for j in to_submit])
    for follower, leader in followers:
        results_by_run[follower.run_id] = _adopt_leader_result(
            runs_root, follower, leader, results_by_run[leader.run_id])
    results = [results_by_run[j.run_id] for j in jobs]
    cleanup_completed_runs(cfg, runs_root, [results_by_run[j.run_id] for j in to_submit])
    return results


def _group_same_fingerprint(
    cfg: dict[str, Any], jobs: list[Job], runs_root: Path, force: bool,
) -> tuple[list[Job], list[tuple[Job, Job]]]:
    """Split jobs into ones to submit and (follower, leader) same-input pairs."""
    if force or not reuse_enabled(cfg):
        return list(jobs), []
    groups: dict[str, list[Job]] = {}
    order: list[str] = []
    singles: list[Job] = []
    for job in jobs:
        fp = current_fingerprint(runs_root / job.run_id)
        if fp is None:
            singles.append(job)
            continue
        key = fp["fingerprint"]
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(job)

    def rank(job: Job) -> int:
        run_dir = runs_root / job.run_id
        status = _load_status(run_dir / "run_status.json")
        if not status:
            return 2
        fp = current_fingerprint(run_dir)
        if fp is not None and completed_run_matches(run_dir, status, fp):
            return 0
        state = str(status.get("state", "")).upper()
        if state == "SUBMITTED" and status.get("job_ids") and \
                status.get("simulation_fingerprint") == (fp or {}).get("fingerprint"):
            return 1
        return 2

    leaders: set[str] = set()
    followers: list[tuple[Job, Job]] = []
    for key in order:
        members = groups[key]
        if len(members) == 1:
            leaders.add(members[0].run_id)
            continue
        ranks = {j.run_id: rank(j) for j in members}
        leader = min(members, key=lambda j: (ranks[j.run_id], members.index(j)))
        for j in members:
            # A job whose own run already holds verified results keeps them.
            if j is leader or ranks[j.run_id] == 0:
                leaders.add(j.run_id)
            else:
                followers.append((j, leader))
    single_ids = {j.run_id for j in singles}
    to_submit = [j for j in jobs if j.run_id in leaders or j.run_id in single_ids]
    return to_submit, followers


def _adopt_leader_result(
    runs_root: Path, job: Job, leader: Job, leader_result: dict[str, Any],
) -> dict[str, Any]:
    """Point a same-batch duplicate at its leader's verified completed run."""
    run_dir = runs_root / job.run_id
    fp = current_fingerprint(run_dir)
    base = {
        "run_id": job.run_id,
        "model_key": job.model_key,
        "pdk_node": job.pdk_node, "pdk_platform": job.pdk_platform,
        "pdk_version": job.pdk_version, "pdk_full_version": job.pdk_full_version,
        "pdk_status": job.pdk_status,
        "command": None,
        "returncode": 0,
        "job_ids": [],
        "reused": True,
        "reused_from": leader.run_id,
        "completed_via": "same-batch-reuse",
        "simulation_fingerprint": fp["fingerprint"] if fp is not None else None,
    }
    provenance = None
    if fp is not None and str(leader_result.get("state", "")).upper() == "COMPLETED":
        provenance = verify_source_run(runs_root / leader.run_id, fp)
    if provenance is None:
        # Leader did not produce verifiable results; mirror its state so the
        # pipeline reports the failure instead of parsing an empty directory.
        clear_reuse(run_dir)
        result = {**base, "state": str(leader_result.get("state") or "FINISHED_NO_MEASURE"),
                  "reused": False}
    else:
        record_reuse(run_dir, provenance)
        result = {**base, "state": "COMPLETED"}
    write_json(run_dir / "run_status.json", result)
    print(f"[reuse] {job.run_id} -> same input as {leader.run_id} ({result['state']})", flush=True)
    return result
