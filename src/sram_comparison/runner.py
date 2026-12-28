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

from .deck_builder import intended_fingerprint
from .models import Job
from .reuse import (
    ReuseIndex, clear_reuse, completed_run_matches, current_fingerprint,
    has_results, record_reuse, reuse_enabled, verify_source_run,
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


class JobsFailedError(RuntimeError):
    """Some jobs were killed or left truncated results; all others are finalized."""


def _measure_signature(run_dir: Path) -> list[list[Any]]:
    """[name, size, mtime_ns] of every measure file in the run directory."""
    out: dict[str, list[Any]] = {}
    for pattern in _MEASURE_GLOBS:
        for path in run_dir.glob(pattern):
            try:
                st = path.stat()
            except OSError:
                continue
            if path.is_file():
                out[path.name] = [path.name, st.st_size, st.st_mtime_ns]
    return [out[name] for name in sorted(out)]


def _finished_state(run_dir: Path, status: dict[str, Any]) -> str:
    """State of a run whose simulation has ended, judged by its output content."""
    current = _measure_signature(run_dir)
    before = status.get("outputs_before_submit") or []
    # Files that were already there at submit time belong to an earlier run.
    if not [entry for entry in current if entry not in before]:
        return "FINISHED_NO_MEASURE"
    return "COMPLETED" if has_results(run_dir) else "FINISHED_INCOMPLETE"


def _tracks_input(status: dict[str, Any], fp: dict[str, Any] | None) -> bool:
    """True when a SUBMITTED status belongs to this input (or recorded none)."""
    if str(status.get("state", "")).upper() != "SUBMITTED" or not status.get("job_ids"):
        return False
    recorded = status.get("simulation_fingerprint")
    return recorded is None or (fp is not None and recorded == fp["fingerprint"])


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

    # Reattach a pending/running job only when it was submitted for this build's
    # inputs (or nothing was recorded). run_all() has already settled submissions
    # that left LSF, so this one is alive: --force must not start a second copy.
    if old and _tracks_input(old, fp_now):
        old["reused"] = True
        return old

    clear_reuse(run_dir)
    outputs_before = _measure_signature(run_dir)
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
    elif (finished := _finished_state(run_dir, {"outputs_before_submit": outputs_before})) \
            != "FINISHED_NO_MEASURE":
        # primesim_sub behaved synchronously and left results.
        state = finished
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
        "outputs_before_submit": outputs_before,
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

    return _parse_bjobs_states(proc.stdout)


def _parse_bjobs_states(text: str) -> dict[str, set[str]]:
    states: dict[str, set[str]] = {}
    for line in text.splitlines():
        tokens = line.split()
        if len(tokens) < 2 or not tokens[0].split("[", 1)[0].isdigit():
            continue
        base = tokens[0].split("[", 1)[0]
        states.setdefault(base, set()).add(tokens[1].upper())
    return states


_TERMINAL_OK = {"DONE"}
_TERMINAL_FAIL = {"EXIT", "ZOMBI"}


def _query_lsf_job_ids(cfg: dict[str, Any], job_ids: list[str]) -> dict[str, set[str]]:
    """States of specific job IDs in any queue; an ID LSF no longer knows maps to set().

    An ID is only treated as gone when bjobs says so ("Job <N> is not found").
    Any other missing answer (LSF down, wrong host) raises, because guessing
    would submit a second copy of a job that is still running.
    """
    bjobs = str(_scheduler_cfg(cfg).get("bjobs_executable", "bjobs"))
    states: dict[str, set[str]] = {}
    for start in range(0, len(job_ids), 200):
        chunk = job_ids[start:start + 200]
        try:
            proc = subprocess.run([bjobs, "-a", "-noheader", "-o", "jobid stat", *chunk],
                                  text=True, capture_output=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"Cannot check previously submitted LSF jobs with '{bjobs}': {exc}") from exc
        found = _parse_bjobs_states(proc.stdout)
        gone = set(re.findall(r"Job\s*<(\d+)(?:\[[^>]*\])?>\s*(?:is\s+)?not\s+found",
                              f"{proc.stdout}\n{proc.stderr}", re.IGNORECASE))
        for jid in chunk:
            if jid in found:
                states[jid] = found[jid]
            elif jid in gone:
                states[jid] = set()
            else:
                raise RuntimeError(
                    f"bjobs did not report the state of previously submitted LSF job {jid}; "
                    f"nothing was submitted. bjobs output: {(proc.stderr or proc.stdout).strip()[-500:]}")
    return states


def inspect_submitted(cfg: dict[str, Any], runs_root: Path, run_ids: list[str]) -> dict[str, str]:
    """Real state of runs still recorded as SUBMITTED. Read-only.

    Returns {run_id: "SUBMITTED" (alive in LSF) | "KILLED" | finished state}.
    The previous process may have died, or stopped at another job's failure,
    before it could record how these ended.
    """
    if not bool(_scheduler_cfg(cfg).get("enabled", True)):
        return {}
    pending: dict[str, dict[str, Any]] = {}
    for run_id in run_ids:
        status = _load_status(runs_root / run_id / "run_status.json")
        if status and str(status.get("state", "")).upper() == "SUBMITTED" and status.get("job_ids"):
            pending[run_id] = status
    if not pending:
        return {}
    ids = sorted({str(j) for status in pending.values() for j in status["job_ids"]})
    lsf = _query_lsf_job_ids(cfg, ids)
    grace = float(_scheduler_cfg(cfg).get("visibility_timeout_sec", 60))
    out: dict[str, str] = {}
    for run_id, status in pending.items():
        per_job = [lsf[str(j)] for j in status["job_ids"]]
        states = set().union(*per_job)
        just_submitted = time.time() - float(status.get("submitted_at_epoch") or 0) < grace
        if states - _TERMINAL_OK - _TERMINAL_FAIL or (just_submitted and not all(per_job)):
            out[run_id] = "SUBMITTED"
        elif states & _TERMINAL_FAIL:
            out[run_id] = "KILLED"
        else:
            out[run_id] = _finished_state(runs_root / run_id, status)
    return out


def _settle_submitted(cfg: dict[str, Any], runs_root: Path, jobs: list[Job]) -> None:
    """Record how earlier submissions ended, so only dead ones are resubmitted."""
    settled: Counter[str] = Counter()
    for run_id, state in inspect_submitted(cfg, runs_root, [j.run_id for j in jobs]).items():
        settled["STILL_RUNNING" if state == "SUBMITTED" else state] += 1
        if state == "SUBMITTED":
            continue
        path = runs_root / run_id / "run_status.json"
        status = _load_status(path) or {}
        status["state"] = state
        write_json(path, status)
    if settled:
        print("[LSF] earlier submissions: "
              + ", ".join(f"{k}={v}" for k, v in sorted(settled.items())), flush=True)


def summarize_rerun(cfg: dict[str, Any], jobs: list[Job], runs_root: Path,
                    templates_root: Path) -> dict[str, int]:
    """What a run without --force would do now. Read-only, builds nothing.

    done: verified complete results for the current input (own or reusable);
    running: alive in LSF; missing: everything else; submit: simulations the
    missing jobs need after same-input jobs are merged.
    """
    live = inspect_submitted(cfg, runs_root, [j.run_id for j in jobs])
    reuse = reuse_enabled(cfg)
    index: ReuseIndex | None = None
    done = running = 0
    alive_inputs: set[str] = set()
    missing: list[str] = []
    for job in jobs:
        run_dir = runs_root / job.run_id
        fp = intended_fingerprint(cfg, job, templates_root)
        status = _load_status(run_dir / "run_status.json")
        if status and job.run_id in live:
            status = {**status, "state": live[job.run_id]}
        if status and _tracks_input(status, fp):
            running += 1
            alive_inputs.add(fp["fingerprint"])
            continue
        if status and completed_run_matches(run_dir, status, fp):
            done += 1
            continue
        if reuse:
            if index is None:
                index = ReuseIndex(runs_root)
            if index.find_source(fp, job.run_id) is not None:
                done += 1
                continue
        missing.append(fp["fingerprint"])
    submit = len(set(missing) - alive_inputs) if reuse else len(missing)
    return {"total": len(jobs), "done": done, "running": running,
            "missing": len(missing), "submit": submit}


def rerun_overview(s: dict[str, int]) -> str:
    """One-line summary shown before running (CLI menu and GUI)."""
    return (f"전체 {s['total']}개: 결과 있음 {s['done']}, 실행 중 {s['running']}, "
            f"결과 없음 {s['missing']}")


def wait_for_lsf_jobs(cfg: dict[str, Any], tracked_job_ids: set[str]) -> set[str]:
    """Wait until every tracked job ends; return the IDs that LSF reports as failed.

    One killed job does not stop the wait: the others still finish and are recorded.
    """
    if not tracked_job_ids:
        return set()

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
    failed: set[str] = set()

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

        new_failed = {jid for jid, st in tracked_states.items() if st & _TERMINAL_FAIL} - failed
        if new_failed:
            failed |= new_failed
            details = ", ".join(f"{jid}:{'/'.join(sorted(tracked_states[jid]))}" for jid in sorted(new_failed))
            print(f"[LSF] job failure in queue={queue}: {details}; waiting for the remaining jobs", flush=True)

        active: dict[str, set[str]] = {}
        for jid, states in tracked_states.items():
            # For an array/base ID, consider it active if any element is non-terminal.
            if any(state not in _TERMINAL_OK | _TERMINAL_FAIL for state in states):
                active[jid] = states

        unseen = tracked_job_ids - seen
        if not active and not unseen:
            if settle:
                time.sleep(settle)
            print(f"[LSF] all tracked jobs finished in queue={queue}: "
                  f"{len(tracked_job_ids) - len(failed)} done, {len(failed)} failed.", flush=True)
            return failed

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


def _finalize_after_wait(runs_root: Path, results: list[dict[str, Any]],
                         failed_job_ids: set[str]) -> None:
    finished = time.time()
    for result in results:
        run_dir = runs_root / result["run_id"]
        status_file = run_dir / "run_status.json"
        if result.get("state") == "SUBMITTED":
            killed = any(str(j) in failed_job_ids for j in result.get("job_ids", []))
            result["state"] = "KILLED" if killed else _finished_state(run_dir, result)
            result["finished_at_epoch"] = finished
            result["elapsed_total_sec"] = finished - float(result.get("submitted_at_epoch", finished))
            write_json(status_file, result)


def _report_failures(results: list[dict[str, Any]]) -> None:
    """List every job left without valid results.

    Killed or truncated runs raise, so no report is computed from partial data.
    Jobs that ended without any measure file only warn: they stay blank in reports.
    """
    bad = [r for r in results
           if r.get("state") in {"KILLED", "FINISHED_INCOMPLETE", "FINISHED_NO_MEASURE"}]
    if not bad:
        return
    lines = [f"{len(bad)} of {len(results)} job(s) have no valid result:"]
    lines += [f"  {r['state']:20s} {r['run_id']}"
              + (f"  (LSF {','.join(map(str, r['job_ids']))})" if r.get("job_ids") else "")
              for r in bad]
    lines.append("All other jobs are recorded as completed. Run the same mode again to submit only these jobs.")
    text = "\n".join(lines)
    if any(r["state"] != "FINISHED_NO_MEASURE" for r in bad):
        raise JobsFailedError(text + "\nReports were not updated; use parse-report to build them "
                              "from the results that exist now.")
    print(f"[warning] {text}", flush=True)


def run_all(cfg: dict[str, Any], jobs: list[Job], runs_root: Path, force: bool = False) -> list[dict[str, Any]]:
    """Submit runs in parallel, then wait for this invocation's LSF jobs.

    Submission concurrency only accelerates the ``primesim_sub`` calls; actual simulation
    concurrency/license control remains under LSF/PrimeSim. Completed jobs are reused.
    Earlier submissions are checked in LSF first: jobs still alive are reattached
    (also with ``force``), killed ones and ones without complete results are submitted
    again. Raises JobsFailedError after every job is finalized if any was killed. Before
    submission, each job may also adopt a verified completed run with an identical
    simulation fingerprint (different mode/run_id) instead of submitting again.
    """
    submission = cfg.get("submission", {})
    max_workers = max(1, int(submission.get("max_workers", 8)))
    stagger = max(0.0, float(submission.get("stagger_sec", 0)))

    _settle_submitted(cfg, runs_root, jobs)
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

    failed_ids = wait_for_lsf_jobs(cfg, tracked)
    _finalize_after_wait(runs_root, [results_by_run[j.run_id] for j in to_submit], failed_ids)
    for follower, leader in followers:
        results_by_run[follower.run_id] = _adopt_leader_result(
            runs_root, follower, leader, results_by_run[leader.run_id])
    results = [results_by_run[j.run_id] for j in jobs]
    cleanup_completed_runs(cfg, runs_root, [results_by_run[j.run_id] for j in to_submit])
    _report_failures(results)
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
