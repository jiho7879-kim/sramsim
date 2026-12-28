"""Jobs tab: widgets and handlers mixed into MainWindow."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QProcess, QProcessEnvironment, Slot
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPlainTextEdit,
    QPushButton, QDialog, QDialogButtonBox, QTableView, QVBoxLayout, QWidget,
)
from ..widgets import ROOT, SRC, _line, _TableDataModel
from ..background_io import scan_job_status, preflight_command, inspect_job, query_lsf_job


class JobsTabMixin:
    def _create_jobs_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        selection = QHBoxLayout()
        selection.addWidget(QLabel("Execution scope"))
        self.scope_box = QComboBox()
        for label, value in [
            ("ALL — full comparison", "all"),
            ("Device / TR", "device"),
            ("Margin — SNMR, BWRM, Iread", "margin"),
            ("Special / KPI summary", "special"),
            ("Corner Spec (25°C)", "corner_spec"),
            ("Corner Spec (all temperatures)", "corner_spec_full_temp"),
        ]:
            self.scope_box.addItem(label, value)
        selection.addWidget(self.scope_box, 1)
        self.grand_median_box = QCheckBox("Grand median")
        self.grand_median_box.setToolTip(
            "TT stays fixed. Fixed (MC=1) jobs of every other corner run as Grand MC and their Fixed values\n"
            "are the Grand MC median (Global/Local sigma jobs unchanged).\n"
            "Results go to results/<profile>/<scope>_grand_median/ with reports/grand_median_skew.csv.")
        self.grand_median_box.toggled.connect(
            lambda _: self._refresh_jobs() if self.pages.tabText(self.pages.currentIndex()) == 'Jobs & Execution' else None)
        self.grand_median_box.toggled.connect(self._invalidate_matrix_preview)
        selection.addWidget(self.grand_median_box)
        self.scope_box.currentIndexChanged.connect(
            lambda _: self._refresh_jobs() if self.pages.tabText(self.pages.currentIndex()) == 'Jobs & Execution' else None)
        self.scope_box.currentIndexChanged.connect(self._invalidate_matrix_preview)
        self.force_box = QCheckBox("Force rerun")
        selection.addWidget(self.force_box)
        layout.addLayout(selection)
        controls = QHBoxLayout()
        self.action_buttons: list[QPushButton] = []
        for label, command in [
            ("Plan", "plan"), ("Pre-check", "precheck"), ("Build decks", "build"),
            ("Run + report", "all"), ("Resume", "resume"),
            ("Parse + report", "parse-report"), ("Diagnose", "diagnose-parse"),
        ]:
            button = QPushButton(label)
            if command == "all": button.setObjectName("primary")
            button.clicked.connect(lambda _=False, c=command: self._start_command(c))
            controls.addWidget(button)
            self.action_buttons.append(button)
        layout.addLayout(controls)
        statusbar = QHBoxLayout()
        self.job_summary = QLabel("Select a Node profile to preview jobs.")
        self.job_summary.setObjectName("muted")
        statusbar.addWidget(self.job_summary, 1)
        statusbar.addWidget(QLabel("Auto-refresh"))
        self.refresh_interval_box = QComboBox()
        for label, interval in (("Off", 0), ("30s", 30), ("60s", 60), ("120s", 120)):
            self.refresh_interval_box.addItem(label, interval)
        self.refresh_interval_box.setCurrentIndex(2)
        self.refresh_interval_box.currentIndexChanged.connect(self._set_refresh_interval)
        statusbar.addWidget(self.refresh_interval_box)
        b = QPushButton("Refresh job status")
        b.clicked.connect(self._refresh_jobs)
        statusbar.addWidget(b)
        layout.addLayout(statusbar)
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Filter status"))
        self.job_state_filter = QComboBox()
        for state in ("ALL", "NOT RUN", "SUBMITTED", "PEND", "RUN", "COMPLETED",
                      "KILLED", "EXIT", "FINISHED_INCOMPLETE", "FINISHED_NO_MEASURE", "SUBMIT_ERROR", "SUBMIT_UNKNOWN", "STATUS ERROR"):
            self.job_state_filter.addItem(state)
        self.job_state_filter.currentIndexChanged.connect(self._filter_timer.start)
        filter_row.addWidget(self.job_state_filter)
        filter_row.addWidget(QLabel("Search"))
        self.job_search = _line(placeholder="Run ID, model, cell, corner, version…")
        self.job_search.textChanged.connect(self._filter_timer.start)
        filter_row.addWidget(self.job_search, 1)
        self.live_lsf = QCheckBox('Live LSF (optional)')
        self.live_lsf.setToolTip('One background bjobs query per refresh, timeout 12 seconds; may load shared LSF')
        self.live_lsf.toggled.connect(self._filter_timer.start)
        filter_row.addWidget(self.live_lsf)
        for label, callback in (("Job details", self._show_job_details),
                                ("Check LSF", self._query_selected_lsf),
                                ("Run selected", self._run_selected_job)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            filter_row.addWidget(button)
        layout.addLayout(filter_row)
        self.job_table = QTableView()
        self.job_model = _TableDataModel(["Run ID", "Model", "Cell", "Deck", "Purpose", "Corner", "Variation", "Temp / VOP", "PDK Node", "Platform", "PDK Version", "State"], self)
        self.job_table.setModel(self.job_model)
        self.job_table.setAlternatingRowColors(True)
        self.job_table.setSortingEnabled(False)
        self.job_table.doubleClicked.connect(self._show_job_details)
        self.job_table.verticalHeader().setVisible(False)
        self.job_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.job_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in enumerate([250, 75, 65, 90, 145, 65, 75, 115, 90, 80, 110, 90]):
            if col: self.job_table.setColumnWidth(col, width)
        layout.addWidget(self.job_table)
        self.pages.addTab(tab, "Jobs & Execution")

    def _selected_scope(self) -> str:
        """Scope combo value, with the grand median suffix when that box is checked."""
        scope = str(self.scope_box.currentData() or "all")
        box = getattr(self, "grand_median_box", None)
        return f"{scope}_grand_median" if box is not None and box.isChecked() else scope

    def _set_refresh_interval(self, *_: Any) -> None:
        seconds = int(self.refresh_interval_box.currentData() or 0)
        if seconds <= 0:
            self.poll_timer.stop()
        else:
            self.poll_timer.setInterval(seconds * 1000)
            if not self.poll_timer.isActive():
                self.poll_timer.start()

    def _auto_refresh_jobs(self) -> None:
        if (self.process.state() != QProcess.ProcessState.NotRunning
                and self.pages.tabText(self.pages.currentIndex()) == 'Jobs & Execution'):
            self._refresh_jobs()

    def _job_parameters(self) -> tuple[str, str, str, str] | None:
        if self.profile_path is None:
            return None
        return (str(self.profile_path), str(self._workspace_path()),
                str(ROOT), self._selected_scope(), 500,
                str(self.job_state_filter.currentText()), self.job_search.text().strip(),
                bool(self.live_lsf.isChecked()))

    def _refresh_jobs(self) -> None:
        params = self._job_parameters()
        if params is None:
            return
        if self._job_busy:
            self._job_pending = True  # coalesce overlapping timer/manual refresh
            return
        self._job_busy = True
        self.job_summary.setText("Refreshing job status in background…")
        self._job_task = self._start_background(
            scan_job_status,
            self._job_done,
            self._job_failed, *params)

    @Slot(object)
    def _job_done(self, packet: tuple[tuple[str, ...], dict[str, Any]]) -> None:
        request, result = packet
        self._job_busy = False
        self._job_task = None
        if request == self._job_parameters():
            self.job_model.replace(self.job_model.headers, result["rows"])
            if "model_metadata" in result:
                pieces = []
                for key, data in result["model_metadata"].items():
                    pieces.append(f"{key}: {data.get('pdk_node') or '?'} / "
                                  f"{data.get('pdk_platform') or '?'} / "
                                  f"{data.get('pdk_version') or '?'} "
                                  f"[{data.get('pdk_status')}]")
                self.model_provenance.setText("     |     ".join(pieces))
            details = ", ".join(f"{key}: {value}" for key, value in sorted(result["counts"].items()))
            matched = result.get("matched", result["total"])
            suffix = f" (showing {len(result['rows'])}/{matched} matched)" if matched > len(result["rows"]) else f" ({matched} matched)"
            warning = '   •   LSF: '+result['lsf_warning'] if result.get('lsf_warning') else ''
            self.job_summary.setText(f"{result['total']} jobs{suffix}   •   {details}{warning}")
        else:
            self._job_pending = True
        if self._job_pending:
            self._job_pending = False
            self._refresh_jobs()

    @Slot(str)
    def _job_failed(self, error: str) -> None:
        self._job_busy = False
        self._job_task = None
        self.job_summary.setText(f"Cannot preview jobs: {error}")
        if self._job_pending:
            self._job_pending = False
            self._refresh_jobs()

    def _start_command(self, command: str) -> None:
        if self._saving or self._launch_busy:
            QMessageBox.information(self, "Busy", "Configuration save or command check is in progress.")
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, "Already running", "One command is already active.")
            return
        if self.profile_path is None:
            QMessageBox.warning(self, "No profile", "Select a Node profile first.")
            return
        if self._dirty or self.yaml_editor.document().isModified():
            QMessageBox.warning(self, "Unsaved edits", "Save the YAML changes before executing a command.")
            return
        # .lib header stat/open and config validation MUST NOT block Qt.
        request = (str(self.profile_path), str(self._workspace_path()), str(ROOT), command,
                   self._selected_scope(), bool(self.force_box.isChecked()))
        self._launch_busy = True
        self._launch_request = request
        for button in self.action_buttons:
            button.setEnabled(False)
        self.statusBar().showMessage(f"Validating {command} in background…")
        self._launch_task = self._start_background(
            preflight_command, self._preflight_done, self._preflight_failed, *request[:5])

    @Slot(object)
    def _preflight_done(self, packet: tuple[tuple[str, ...], dict[str, Any]]) -> None:
        request = self._launch_request
        self._launch_busy = False
        self._launch_task = None
        self._launch_request = None
        # Drop stale requests if profile/workspace changed while scanning PDK.
        if (request is None or packet[0] != request[:5] or
                str(self.profile_path) != request[0] or
                str(self._workspace_path()) != request[1]):
            for button in self.action_buttons:
                button.setEnabled(True)
            return
        profile, workspace, _, command, scope, force = request
        issues = packet[1].get("issues", [])
        if issues:
            for button in self.action_buttons:
                button.setEnabled(True)
            self.statusBar().showMessage("Configuration is not ready")
            QMessageBox.warning(self, "Unconfigured Node", "PrimeSim submission blocked.\n\n" + "\n".join(issues[:35]))
            return
        if command in ("run", "all", "resume", "run-ids"):
            choice = self._confirm_execution(command, scope, force, packet[1])
            if choice is not None:
                force = choice
            else:
                for button in self.action_buttons:
                    button.setEnabled(True)
                self.statusBar().showMessage("Command cancelled")
                return
        try:
            Path(workspace).mkdir(parents=True, exist_ok=True)
            env = QProcessEnvironment.systemEnvironment()
            prior = env.value("PYTHONPATH", "")
            env.insert("PYTHONPATH", str(SRC) + (os.pathsep + prior if prior else ""))
            env.insert("PYTHONUNBUFFERED", "1")
            self.process.setProcessEnvironment(env)
            self.process.setWorkingDirectory(workspace)
            args = [str(ROOT / "sram_compare.py"), command,
                    "--config", profile, "--scope", scope]
            if command == "run-ids":
                if self._selected_run_list_file:
                    args.extend(["--run-id-file",self._selected_run_list_file])
                    self._selected_run_list_file = None
                elif self._selected_run_id:
                    args.extend(["--run-id", self._selected_run_id])
                    self._selected_run_id = None
                else:
                    raise ValueError("Select Job(s) before running")
            if force and command in ("all", "run", "resume", "run-ids"):
                args.append("--force")
            self._log(f"\n[{command}] workspace={workspace}  profile={Path(profile).name}  scope={scope}")
            self.process.start(sys.executable, args)
            self.stop_button.setEnabled(True)
            self.statusBar().showMessage(f"Running: {command}")
        except Exception as exc:
            for button in self.action_buttons:
                button.setEnabled(True)
            self.statusBar().showMessage("Cannot start command")
            self._log(f"Cannot start: {exc}")
            QMessageBox.critical(self, "Execution error", str(exc))

    def _confirm_execution(self, command: str, scope: str, force: bool,
                           info: dict[str, Any]) -> bool | None:
        """Ask before running. Returns the force flag, or None when cancelled."""
        note = "LSF/PrimeSim jobs may continue running after the GUI is closed."
        summary = info.get("rerun") or {}
        if not summary.get("done") and not summary.get("running"):
            warning = f"\n\n이전 실행 상태를 확인하지 못했습니다: {info['rerun_error']}" if info.get("rerun_error") else ""
            answer = QMessageBox.question(self, "Confirm PrimeSim execution",
                f"Execute '{command}' in {scope}?\n\n{note}{warning}")
            return force if answer == QMessageBox.StandardButton.Yes else None
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Confirm PrimeSim execution")
        box.setText(f"'{command}' / {scope}\n\n{info['rerun_text']}")
        running = "실행 중인 job은 다시 제출하지 않고 끝날 때까지 기다립니다.\n" if summary["running"] else ""
        box.setInformativeText(running + note)
        missing = box.addButton(f"없는 것만 제출 ({summary['submit']}개)", QMessageBox.ButtonRole.AcceptRole)
        everything = box.addButton("전부 다시 실행", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(everything if force else missing)
        box.setEscapeButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is missing:
            return False
        return True if clicked is everything else None

    @Slot(str)
    def _preflight_failed(self, error: str) -> None:
        self._launch_busy = False
        self._launch_task = None
        self._launch_request = None
        for button in self.action_buttons:
            button.setEnabled(True)
        self.statusBar().showMessage("Preflight validation failed")
        QMessageBox.critical(self, "Cannot validate configuration", error)

    def _process_started(self) -> None:
        self.statusBar().showMessage("CLI process started; simulation runs independently")

    def _process_error(self, error: Any) -> None:
        self._log(f"Process error: {error}")
        if self.process.state() == QProcess.ProcessState.NotRunning:
            for button in self.action_buttons:
                button.setEnabled(True)
            self.stop_button.setEnabled(False)

    def _queue_log(self, content: str) -> None:
        if not content:
            return
        self._log_buffer += content
        # Bound pending GUI-render text even during a very chatty submission.
        # The per-run stdout/stderr and status remain in run_status.json.
        if len(self._log_buffer) > 100_000:
            self._log_buffer = "\n[GUI log display truncated; see run_status.json]\n" + self._log_buffer[-65_000:]
        if not self._log_timer.isActive():
            self._log_timer.start()

    def _flush_log(self) -> None:
        if not self._log_buffer:
            self._log_timer.stop()
            return
        content = self._log_buffer
        self._log_buffer = ""
        cursor = self.log.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(content)
        self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()

    def _read_output(self) -> None:
        raw = bytes(self.process.readAllStandardOutput())
        if raw:
            self._queue_log(raw.decode(errors="replace"))

    def _process_finished(self, exit_code: int, _status: Any) -> None:
        self._read_output()
        self._log(f"[finished] exit code: {exit_code}")
        self._flush_log()
        for button in self.action_buttons:
            button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.statusBar().showMessage("Command completed" if exit_code == 0 else f"Command failed (exit {exit_code})")
        self._refresh_jobs()
        self._refresh_reports()
        self._load_plots()
        self._dashboard_last = None
        if self.pages.tabText(self.pages.currentIndex()) == 'Dashboard':
            self._refresh_dashboard()

    def _stop_process(self) -> None:
        if self.process.state() == QProcess.ProcessState.NotRunning: return
        ans = QMessageBox.warning(self, "Stop local CLI process?",
            "Stopping this Python process does NOT cancel already submitted LSF jobs.\n"
            "Use bkill separately if you need to cancel them.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ans == QMessageBox.StandardButton.Yes:
            self.process.terminate()
            self._log("Local CLI termination requested; submitted LSF jobs are not cancelled.")

    def _selected_job_id(self) -> str | None:
        index = self.job_table.currentIndex()
        if not index.isValid() or index.row() >= len(self.job_model.rows):
            QMessageBox.information(self, "Select Job", "Select a Job row first.")
            return None
        return self.job_model.rows[index.row()][0]

    def _show_job_details(self, *_: Any) -> None:
        rid = self._selected_job_id()
        if not rid or self.profile_path is None:
            return
        self._job_detail_run_id = rid
        profile = re.sub(r"[^A-Za-z0-9_.-]+", "_",
                         str(self.raw.get("profile",{}).get("id") or self.profile_path.stem)).strip("._") or 'default'
        self._detail_task = self._start_background(inspect_job, self._details_done,
                        lambda e: QMessageBox.warning(self,"Job details error",e),
                        str(self._workspace_path()), profile, rid)

    def _details_done(self, packet: Any) -> None:
        details = packet[1]
        if details['run_id'] != self._job_detail_run_id:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Job details — " + details['run_id'])
        dlg.resize(970, 600)
        layout = QVBoxLayout(dlg)
        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setPlainText(details['details'])
        layout.addWidget(edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        dlg.exec()
        self._last_job_ids = details.get('job_ids', [])

    def _query_selected_lsf(self, *_: Any) -> None:
        rid = self._selected_job_id()
        if not rid or self.profile_path is None:
            return
        profile = re.sub(r"[^A-Za-z0-9_.-]+", "_",
                  str(self.raw.get("profile",{}).get("id") or self.profile_path.stem)).strip("._") or 'default'
        self._detail_task = self._start_background(inspect_job, self._lsf_metadata_ready,
                  lambda e: self._log(e), str(self._workspace_path()), profile, rid)

    def _lsf_metadata_ready(self, packet: Any) -> None:
        data = packet[1]
        ids = data.get('job_ids', [])
        if not ids:
            QMessageBox.information(self, 'LSF job', 'No LSF job ID recorded for this run.')
            return
        exe = str(self.raw.get('scheduler',{}).get('bjobs_executable') or 'bjobs')
        self._detail_task = self._start_background(query_lsf_job, self._lsf_query_done,
                lambda e: QMessageBox.warning(self,'LSF query failed',e), exe, ids)

    def _lsf_query_done(self, packet: Any) -> None:
        data = packet[1]
        QMessageBox.information(self, 'LSF query', (data['stdout'] or data['stderr'] or
                 'No matching jobs visible')[-5000:])

    def _run_selected_job(self, *_: Any) -> None:
        rid = self._selected_job_id()
        if not rid:
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.warning(self,'Busy','Another command is active')
            return
        ask = QMessageBox.question(self, 'Run one selected job',
                    'Submit only this Job?\n\n'+rid+'\n\n'
                    'Enable Force rerun to replace verified completed results.')
        if ask != QMessageBox.StandardButton.Yes:
            return
        self._selected_run_id = rid
        self._start_command('run-ids')
