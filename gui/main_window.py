"""PySide6 UI for the SRAM comparison engine.

The UI edits the same YAML used by the CLI and invokes the CLI in a child process.
It never submits PrimeSim directly or changes simulation physics. All runs and
results live under the explicitly selected workspace (the child's cwd).

Each tab lives in gui/tabs/<tab>.py as a mixin; this module wires them together.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QProcess, QThreadPool, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QStatusBar, QTabWidget, QVBoxLayout, QWidget,
)
from .widgets import STYLE, _group, _line, _BackgroundTask
from .tabs import (
    DashboardTabMixin,
    ConfigurationTabMixin,
    JobsTabMixin,
    ReportsTabMixin,
    PlotTabMixin,
    HistoryTabMixin,
    MatrixTabMixin,
    PDKTabMixin,
    AdminTabMixin,
)


class MainWindow(DashboardTabMixin, ConfigurationTabMixin, JobsTabMixin, ReportsTabMixin, PlotTabMixin, HistoryTabMixin, MatrixTabMixin, PDKTabMixin, AdminTabMixin, QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("SRAM Comparison  |  PrimeSim Workspace")
        self.resize(1380, 940)
        self.setMinimumSize(1060, 710)
        self.setStyleSheet(STYLE)
        self.workspace = Path.cwd().resolve()
        self.profile_path: Path | None = None
        self.raw: dict[str, Any] = {}
        self._loading = False
        self._dirty = False
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._job_busy = self._report_busy = self._preview_busy = False
        self._plot_busy = self._history_busy = False
        self._dashboard_busy = False
        self._dashboard_last = None
        self._plot_task = self._history_task = self._detail_task = None
        self._plot_catalog = []
        self._selected_imports = []
        self._selected_run_id = None
        self._selected_run_list_file = None
        self._matrix_run_ids = []
        self._matrix_config_sha256 = None
        self._job_detail_run_id = None
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(500)
        self._filter_timer.timeout.connect(self._refresh_jobs)
        self._launch_busy = False
        self._launch_request = None
        self._launch_task = None
        self._saving = False
        self._save_task = None
        self._save_updated = None
        self._save_content = None
        self._job_pending = self._report_pending = self._preview_pending = False
        self._job_task = self._report_task = self._preview_task = None
        self._log_buffer = ""
        self._log_timer = QTimer(self)
        self._log_timer.setInterval(180)
        self._log_timer.timeout.connect(self._flush_log)
        self.process = QProcess(self)
        self.process.started.connect(self._process_started)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.finished.connect(self._process_finished)
        self.process.errorOccurred.connect(self._process_error)
        self._build_ui()
        self.poll_timer = QTimer(self)
        # Poll only when the job tab is visible; avoid a full status scan every
        # 15 seconds on remote/NFS drives while a large PrimeSim run is active.
        self.poll_timer.setInterval(60000)
        self.poll_timer.timeout.connect(self._auto_refresh_jobs)
        self.poll_timer.start()
        self._discover_profiles()
        self.statusBar().showMessage("Select a Node YAML profile and a workspace")

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("centralSurface")
        outer = QVBoxLayout(central)
        outer.setContentsMargins(19, 16, 19, 13)
        outer.setSpacing(11)
        header = QFrame()
        header.setObjectName("header")
        hbox = QVBoxLayout(header)
        title = QLabel("SRAM  /  Model Comparison")
        title.setObjectName("appTitle")
        subtitle = QLabel("Node profiles  •  PrimeSim / LSF  •  KPI analysis")
        subtitle.setObjectName("appSubtitle")
        hbox.addWidget(title)
        hbox.addWidget(subtitle)
        outer.addWidget(header)

        paths_group, fields = _group("Workspace & Node Profile")
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(300)
        self.profile_combo.currentIndexChanged.connect(self._profile_changed)
        profile_row = QWidget()
        row = QHBoxLayout(profile_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.profile_combo, 1)
        b = QPushButton("Browse YAML…")
        b.clicked.connect(self._browse_profile)
        row.addWidget(b)
        b = QPushButton("Duplicate Node…")
        b.clicked.connect(self._duplicate_profile)
        row.addWidget(b)
        b = QPushButton("Refresh")
        b.clicked.connect(self._discover_profiles)
        row.addWidget(b)
        fields.addRow("Node profile", profile_row)
        self.workspace_edit = _line(self.workspace)
        work_row = QWidget()
        row = QHBoxLayout(work_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.workspace_edit, 1)
        b = QPushButton("Choose…")
        b.clicked.connect(self._browse_workspace)
        row.addWidget(b)
        fields.addRow("Working directory", work_row)
        outer.addWidget(paths_group)

        splitter = QSplitter(Qt.Orientation.Vertical)
        self.pages = QTabWidget()
        splitter.addWidget(self.pages)
        self._create_dashboard_tab()
        self._create_config_tab()
        self._create_jobs_tab()
        self._create_reports_tab()
        self._create_plot_tab()
        self._create_history_tab()
        self._create_matrix_tab()
        self._create_pdk_tab()
        self._create_admin_tab()
        self.pages.currentChanged.connect(self._active_tab_changed)

        log_panel = QWidget()
        loglayout = QVBoxLayout(log_panel)
        loglayout.setContentsMargins(0, 4, 0, 0)
        logtitle = QHBoxLayout()
        log_label = QLabel("Execution log")
        log_label.setObjectName("sectionTitle")
        logtitle.addWidget(log_label)
        logtitle.addStretch(1)
        self.stop_button = QPushButton("Stop local process")
        self.stop_button.setObjectName("danger")
        self.stop_button.clicked.connect(self._stop_process)
        self.stop_button.setEnabled(False)
        logtitle.addWidget(self.stop_button)
        clear = QPushButton("Clear log")
        clear.clicked.connect(lambda: self.log.clear())
        logtitle.addWidget(clear)
        loglayout.addLayout(logtitle)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1800)  # full run details stay in run_status JSON
        self.log.setFont(QFont("DejaVu Sans Mono", 10))
        self.log.setPlaceholderText("CLI output and LSF job state appear here.")
        loglayout.addWidget(self.log)
        splitter.addWidget(log_panel)
        splitter.setSizes([635, 215])
        outer.addWidget(splitter, 1)
        self.setCentralWidget(central)
        self.setStatusBar(QStatusBar())

    def _active_tab_changed(self, index: int) -> None:
        # Use tab names rather than numeric indices; adding a new page cannot
        # silently route Jobs refresh to a different tab.
        name = self.pages.tabText(index)
        if name == 'Dashboard':
            if self._dashboard_last is None:
                self._refresh_dashboard()
        elif name == 'Jobs & Execution':
            self._refresh_jobs()
        elif name == 'Reports':
            self._refresh_reports()
        elif name == 'Plot Explorer':
            self._load_plots()
        elif name == 'History / DB':
            self._refresh_history()
        elif name == 'PDK Registry':
            self._load_pdk_registry()

    def _start_background(self, function: Any, done: Any, failed: Any,
                          *args: Any) -> _BackgroundTask:
        worker = _BackgroundTask(function, *args)
        worker.signals.completed.connect(done)
        worker.signals.failed.connect(failed)
        self._pool.start(worker)
        return worker

    def _log(self, message: str) -> None:
        self._queue_log(message + "\n")

    def closeEvent(self, event: Any) -> None:
        # Never destroy a QThreadPool while its QRunnable may still emit results.
        if self._pool.activeThreadCount() > 0 or self._launch_busy:
            QMessageBox.warning(self, "Background operation", "A file/status/DB worker is still active. Please close after it finishes.")
            event.ignore()
            return
        if self._saving:
            QMessageBox.warning(self, "Saving profile", "Configuration save is still active.")
            event.ignore()
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.warning(self, "Execution active", "Stop the local command before closing the GUI.")
            event.ignore()
            return
        if self._dirty or self.yaml_editor.document().isModified():
            answer = QMessageBox.question(self, "Unsaved changes", "Discard unsaved YAML edits and exit?")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("SRAM Comparison")
    window = MainWindow()
    window.show()
    return app.exec()
