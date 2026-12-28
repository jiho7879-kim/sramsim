"""v1.2.15: rerun submits only killed/missing jobs; results are judged by content."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gui.background_io import preflight_command
from sram_comparison.cli import _choose_rerun, _run_from_menu
from sram_comparison.config import load_config
from sram_comparison.deck_builder import build_all
from sram_comparison.job_generator import generate_jobs
from sram_comparison.parser import measurements_complete
from sram_comparison.runner import JobsFailedError, run_all, summarize_rerun

ROOT = Path(__file__).resolve().parents[1]
HEAD = "$DATA1 SOURCE='PrimeSim'\n.TITLE 'x'\nmc_index vtsat1_pg\n"
FULL = HEAD + "1 0.31\n2 0.33\navg 0.32\nstd 0.01\n"
PARTIAL = HEAD + "1 0.31\n2 0.33\n"

# Fake LSF: <work>/lsf/<job id> holds the state; next_state decides new jobs.
PSUB = """#!/bin/bash
exec 9>{w}/lock; flock 9
n=$(( $(cat {w}/n 2>/dev/null || echo 100) + 1 )); echo $n > {w}/n
run=$(basename "$PWD"); echo "$run" >> {w}/calls
state=$(cat {w}/next_state); echo $state > {w}/lsf/$n
[ $state = DONE ] && cp {w}/full.txt out.md0
echo "Job <$n> is submitted to queue <pss_short>."
"""
BJOBS = """#!/bin/bash
[ -f {w}/lsf_down ] && {{ echo "LSF is down" >&2; exit 255; }}
ids=(); prev=
for a in "$@"; do [[ $a =~ ^[0-9]+$ ]] && ids+=($a); done
if [ ${{#ids[@]}} -eq 0 ]; then ids=($(ls {w}/lsf)); fi
for i in "${{ids[@]}}"; do
  if [ -f {w}/lsf/$i ]; then echo "$i $(cat {w}/lsf/$i)"; else echo "Job <$i> is not found" >&2; fi
done
exit 0
"""


class RerunMissingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.w = Path(self._tmp.name)
        self.lsf = self.w / "lsf"
        self.lsf.mkdir()
        (self.w / "full.txt").write_text(FULL)
        (self.w / "next_state").write_text("DONE")
        for name, text in (("psub", PSUB), ("bjobs", BJOBS)):
            (self.w / name).write_text(text.format(w=self.w))
            (self.w / name).chmod(0o755)
        self.cfg = load_config(ROOT / "config" / "sram_compare.yaml", workspace_root=self.w, resource_root=ROOT)
        self.cfg["simulator"].update(executable=str(self.w / "psub"), version="T")
        self.cfg["scheduler"].update(bjobs_executable=str(self.w / "bjobs"), poll_interval_sec=1, settle_sec=0,
                                     initial_poll_delay_sec=0, visibility_timeout_sec=0)
        self.jobs = [j for j in generate_jobs(self.cfg, "device") if j.is_mc][:4]
        self.runs = self.w / "runs" / self.cfg["_profile_id"]

    def run_jobs(self, **kwargs):
        """Returns the run IDs submitted by this invocation."""
        calls = self.w / "calls"
        before = len(calls.read_text().splitlines()) if calls.exists() else 0
        self.out = io.StringIO()
        try:
            with contextlib.redirect_stdout(self.out):
                build_all(self.cfg, self.jobs, self.runs, ROOT)
                run_all(self.cfg, self.jobs, self.runs, **kwargs)
        finally:
            self.new = calls.read_text().splitlines()[before:] if calls.exists() else []
        return self.new

    def status(self, i):
        return json.loads((self.runs / self.jobs[i].run_id / "run_status.json").read_text())

    def interrupted(self, *ends):
        """Submit 4 jobs, lose the main process, then let each job end as given."""
        (self.w / "next_state").write_text("RUN")
        with patch("sram_comparison.runner.wait_for_lsf_jobs", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_jobs()
        for i, (state, text) in enumerate(ends):
            path = self.lsf / self.status(i)["job_ids"][0]
            path.unlink() if state == "GONE" else path.write_text(state)
            if text is not None:
                (self.runs / self.jobs[i].run_id / "out.md0").write_text(text)
        (self.w / "next_state").write_text("DONE")

    def summary(self):
        return summarize_rerun(self.cfg, self.jobs, self.runs, ROOT / "templates")

    def ids(self, *idx):
        return sorted(self.jobs[i].run_id for i in idx)

    def test_only_killed_jobs_are_resubmitted(self):
        self.interrupted(("DONE", FULL), ("EXIT", PARTIAL), ("DONE", FULL), ("EXIT", None))
        self.assertEqual(self.summary(), {"total": 4, "done": 2, "running": 0, "missing": 2, "submit": 2})
        self.assertEqual(sorted(self.run_jobs()), self.ids(1, 3))
        self.assertEqual({self.status(i)["state"] for i in range(4)}, {"COMPLETED"})
        self.assertEqual(self.run_jobs(), [])

    def test_purged_lsf_history_is_judged_by_content(self):
        self.interrupted(("GONE", FULL), ("GONE", PARTIAL), ("GONE", ""), ("GONE", None))
        self.assertEqual(sorted(self.run_jobs()), self.ids(1, 2, 3))

    def test_kill_during_wait_finishes_the_others_and_lists_failures(self):
        self.interrupted(("RUN", None), ("RUN", None), ("RUN", None), ("RUN", None))
        real, polls = __import__("sram_comparison.runner", fromlist=["x"])._query_lsf_states, []

        def progress(cfg):
            polls.append(1)
            for i in range(4):
                if i == 1:
                    (self.lsf / self.status(i)["job_ids"][0]).write_text("EXIT")
                elif len(polls) > 1:
                    (self.lsf / self.status(i)["job_ids"][0]).write_text("DONE")
                    (self.runs / self.jobs[i].run_id / "out.md0").write_text(FULL)
            return real(cfg)
        with patch("sram_comparison.runner._query_lsf_states", side_effect=progress):
            with self.assertRaises(JobsFailedError) as ctx:
                self.run_jobs()
        self.assertEqual(self.new, [])
        self.assertGreater(len(polls), 1)
        self.assertIn(self.jobs[1].run_id, str(ctx.exception))
        self.assertNotIn(self.jobs[0].run_id, str(ctx.exception))
        self.assertEqual([self.status(i)["state"] for i in range(4)],
                         ["COMPLETED", "KILLED", "COMPLETED", "COMPLETED"])
        self.assertEqual(self.run_jobs(), self.ids(1))

    def test_running_jobs_are_never_submitted_twice(self):
        for force, resubmitted in ((False, ()), (True, (1, 2, 3))):
            with self.subTest(force=force):
                self.interrupted(("RUN", None), ("DONE", FULL), ("DONE", FULL), ("DONE", FULL))
                self.assertEqual(self.summary()["running"], 1)

                def finish(cfg, tracked):
                    self.assertIn(self.status(0)["job_ids"][0], tracked)
                    (self.runs / self.jobs[0].run_id / "out.md0").write_text(FULL)
                    return set()
                with patch("sram_comparison.runner.wait_for_lsf_jobs", side_effect=finish):
                    self.assertEqual(sorted(self.run_jobs(force=force)), self.ids(*resubmitted))
                for i in range(4):
                    (self.runs / self.jobs[i].run_id / "run_status.json").unlink()
                    (self.runs / self.jobs[i].run_id / "out.md0").unlink()

    def test_unknown_lsf_answer_submits_nothing(self):
        self.interrupted(("RUN", None), ("RUN", None), ("RUN", None), ("RUN", None))
        (self.w / "lsf_down").touch()
        with self.assertRaisesRegex(RuntimeError, "nothing was submitted"):
            self.run_jobs()
        self.assertEqual(self.new, [])

    def test_completed_status_with_truncated_file_is_rerun(self):
        self.run_jobs()
        (self.runs / self.jobs[2].run_id / "out.md0").write_text(PARTIAL)
        self.assertEqual(self.summary()["missing"], 1)
        self.assertEqual(self.run_jobs(), self.ids(2))

    def test_old_output_is_not_credited_to_a_new_job(self):
        self.run_jobs()
        (self.w / "full.txt").unlink()  # forced jobs end without writing anything
        self.run_jobs(force=True)
        self.assertEqual({self.status(i)["state"] for i in range(4)}, {"FINISHED_NO_MEASURE"})
        self.assertIn("4 of 4 job(s) have no valid result", self.out.getvalue())

    def test_content_rule(self):
        d = self.w / "run"
        d.mkdir()
        f = d / "out.md0"
        check = lambda text, **kw: (f.write_text(text), measurements_complete(d, **kw))[1]
        mc = {"mc_enabled": True, "mc_events": 3}
        self.assertTrue(check(FULL, **mc))
        self.assertFalse(check(PARTIAL, **mc))
        self.assertTrue(check(PARTIAL + "3 0.30\n", **mc))
        self.assertFalse(check("", **mc))
        self.assertFalse(check("isb temper\n"))
        self.assertTrue(check("isb temper\n1e-12 25\n"))

    def test_question_and_preview_are_read_only(self):
        ask = lambda *answers: _choose_rerun(self.cfg, "device", prompt="Run?",
                                             input_fn=lambda _p, it=iter(answers): next(it))
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                patch("sram_comparison.pipeline.generate_jobs", return_value=self.jobs):
            self.assertIs(ask("y"), False)  # nothing to skip: plain question
            self.assertFalse(self.runs.exists())
            self.interrupted(("DONE", FULL), ("DONE", FULL), ("RUN", None), ("EXIT", None))
            files = {p: p.read_bytes() for p in self.runs.rglob("*") if p.is_file()}
            self.assertIs(ask(""), False)
            self.assertIs(ask("2"), True)
            self.assertIsNone(ask("9", "3"))
            self.assertEqual(files, {p: p.read_bytes() for p in self.runs.rglob("*") if p.is_file()})
            self.assertIn("전체 4개: 결과 있음 2, 실행 중 1, 결과 없음 1", out.getvalue())
            # LSF problem: message, no crash, nothing executed.
            (self.w / "lsf_down").touch()
            with patch("sram_comparison.cli._execute") as execute:
                _run_from_menu(self.cfg, "all", "device", "Run?", lambda _p: "1")
            execute.assert_not_called()

    def test_gui_preflight_supplies_counts(self):
        with patch("sram_comparison.config.unconfigured_fields", return_value=[]):
            info = preflight_command(str(ROOT / "config" / "sram_compare.yaml"), str(self.w), str(ROOT), "all", "device")
        self.assertEqual(info["rerun"]["done"], 0)
        self.assertEqual(info["rerun"]["missing"], info["rerun"]["total"])


if __name__ == "__main__":
    unittest.main()
