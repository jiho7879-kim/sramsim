"""PySide6 UI for the SRAM comparison engine.

The UI edits the same YAML used by the CLI and invokes the CLI in a child process.
It never submits PrimeSim directly or changes simulation physics. All runs and
results live under the explicitly selected workspace (the child's cwd).
"""
from __future__ import annotations

import math
import os
import re
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml
from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QObject, QProcess,
                            QProcessEnvironment, QRunnable, QThreadPool, Qt, QUrl, QTimer, Signal, Slot)
from PySide6.QtGui import QDesktopServices, QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSpinBox, QSplitter, QStatusBar, QTabWidget, QTableWidget,
    QDialog, QDialogButtonBox, QGridLayout, QInputDialog, QAbstractItemView,
    QTableWidgetItem, QTableView, QVBoxLayout, QWidget,
)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sram_comparison.config import DEFAULTS, load_config, unconfigured_fields
from .background_io import (scan_job_status, find_reports, preview_csv, save_yaml_profile,
                            preflight_command, update_model_mapping, inspect_job,
                            query_lsf_job, browse_history, import_history, compare_history,
                            preview_job_matrix, save_selection_manifest, scan_pdk_registry, browse_pdk_history, inspect_database, detailed_version_comparison, export_version_diff, dashboard_snapshot, export_dashboard,
                            find_kpi_import_sources, import_many_sources, preview_history_snapshot,
                            remove_history_snapshot, initialize_admin_password,
                            clear_history_database, pdk_model_lineage)
from .plot_data import build_plot_catalog, selected_series, overlay_corner_series, write_plot_csv
from .plot_canvas import ComparisonPlot
from sram_comparison.history_db import database_path
from sram_comparison.admin_security import is_initialized


STYLE = """
QMainWindow { background: #f4f7fb; color: #1c2c41; font-family: 'DejaVu Sans', 'Arial'; font-size: 12px; }
QWidget { color: #1c2c41; }
QLabel { color: #213c59; background: transparent; }
QWidget#centralSurface { background: #f4f7fb; }
QFrame#header { background: #ffffff; border: 1px solid #d7e1eb; border-radius: 12px; }
QLabel#appTitle { color: #173957; background: transparent; font-size: 21px; font-weight: 700; }
QLabel#appSubtitle { color: #4a6078; background: transparent; font-size: 11px; }
QLabel#muted { color: #657a95; }
QGroupBox { border: 1px solid #dde5ee; border-radius: 11px; padding: 17px 12px 12px; margin-top: 12px; background: white; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; top: -2px; padding: 0 6px; color: #213b58; background: #ffffff; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTableWidget, QTableView { background: #ffffff; border: 1px solid #d7e1eb; border-radius: 7px; padding: 5px 7px; selection-background-color: #d7e8ff; selection-color: #16293f; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus { border: 1px solid #377de4; }
QPushButton { border: 1px solid #d7e1eb; background: #fff; color: #28415c; padding: 9px 13px; border-radius: 8px; font-weight: 600; }
QPushButton:hover { background: #e9f1fc; border-color: #adc4e6; }
QPushButton:disabled { color: #9aa9ba; background: #f2f4f7; }
QPushButton#primary { background: #2866d7; color: white; border: 1px solid #2866d7; }
QPushButton#primary:hover { background: #1f56b6; }
QPushButton#danger { background: #fff4f0; color: #b94b38; border-color: #f1cfc7; }
QTabWidget::pane { border: 1px solid #dae4ee; border-radius: 9px; background: #ffffff; }
QTabBar::tab { padding: 11px 19px; background: #eaf0f7; color: #526b86; border-top-left-radius: 7px; border-top-right-radius: 7px; margin-right: 4px; }
QTabBar::tab:selected { background: #ffffff; color: #174e9b; font-weight: 700; }
QTabWidget::pane { background: #ffffff; }
QScrollArea, QScrollArea > QWidget > QWidget { background: #ffffff; }
QLabel#sectionTitle { color: #213b58; font-weight: 700; }
QHeaderView::section { background: #e4edf7; color: #183855; border: none; padding: 7px; font-weight: 600; }
QTableWidget, QTableView { gridline-color: #eef2f7; alternate-background-color: #f8fbff; }
QStatusBar { background: #edf3f9; color: #3b5570; }
"""


def _group(title: str) -> tuple[QGroupBox, QFormLayout]:
    outer = QGroupBox(title)
    form = QFormLayout(outer)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
    form.setSpacing(11)
    return outer, form


def _line(value: Any = "", placeholder: str = "") -> QLineEdit:
    widget = QLineEdit(str(value or ""))
    widget.setPlaceholderText(placeholder)
    return widget


def _number(value: Any, *, minimum: int = 0, maximum: int = 100000000) -> QSpinBox:
    w = QSpinBox()
    w.setRange(minimum, maximum)
    w.setValue(int(value))
    return w


def _delta_spin() -> QDoubleSpinBox:
    w = QDoubleSpinBox()
    w.setRange(0, 10000)
    w.setDecimals(5)
    w.setSingleStep(0.1)
    w.setSuffix(" nm")
    return w


def _csv_list(text: str, label: str) -> list[float]:
    pieces = [t.strip() for t in text.replace("[", "").replace("]", "").split(",")]
    try:
        vals = [float(x) for x in pieces if x]
    except ValueError as exc:
        raise ValueError(f"{label}: comma-separated numbers required") from exc
    if not vals or not all(math.isfinite(x) for x in vals):
        raise ValueError(f"{label}: at least one finite number is required")
    return vals


class _TableDataModel(QAbstractTableModel):
    """Virtualized table; replacing 250 records does not allocate thousands of widgets."""
    def __init__(self, headers: list[str], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.headers = list(headers)
        self.rows: list[tuple[str, ...]] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.headers)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and index.isValid():
            return self.rows[index.row()][index.column()] if index.column() < len(self.rows[index.row()]) else ""
        return None

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole:
            return (self.headers[section] if orientation == Qt.Orientation.Horizontal
                    and section < len(self.headers) else section + 1)
        return None

    def replace(self, headers: list[str], rows: list[tuple[str, ...]]) -> None:
        self.beginResetModel()
        self.headers = list(headers)
        self.rows = list(rows)
        self.endResetModel()


class _BackgroundSignals(QObject):
    completed = Signal(object)
    failed = Signal(str)


class _BackgroundTask(QRunnable):
    """Worker performs no Qt widget access; results return over queued signals."""
    def __init__(self, function: Any, *args: Any):
        super().__init__()
        self.function = function
        self.args = args
        self.signals = _BackgroundSignals()

    @Slot()
    def run(self) -> None:
        try:
            self.signals.completed.emit((self.args, self.function(*self.args)))
        except Exception as exc:
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")


class MainWindow(QMainWindow):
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

    def _create_dashboard_tab(self) -> None:
        tab=QWidget()
        layout=QVBoxLayout(tab)
        heading=QHBoxLayout()
        label=QLabel('Dashboard  /  observed results only')
        label.setObjectName('sectionTitle')
        heading.addWidget(label,1)
        refresh=QPushButton('Refresh dashboard')
        refresh.clicked.connect(self._refresh_dashboard)
        heading.addWidget(refresh)
        export=QPushButton('Export snapshot JSON')
        export.clicked.connect(self._export_dashboard)
        heading.addWidget(export)
        layout.addLayout(heading)
        self.dashboard_status=QLabel('Select Node YAML and refresh. No PrimeSim jobs are started.')
        self.dashboard_status.setObjectName('muted')
        self.dashboard_status.setWordWrap(True)
        layout.addWidget(self.dashboard_status)
        self.dashboard_jobs=QLabel('Jobs: no status loaded')
        self.dashboard_jobs.setWordWrap(True)
        layout.addWidget(self.dashboard_jobs)
        self.dashboard_kpis=QLabel('KPIs: no report loaded')
        self.dashboard_kpis.setWordWrap(True)
        layout.addWidget(self.dashboard_kpis)
        layout.addWidget(QLabel('Largest paired Model differences (review candidates, not specification failures)'))
        self.dashboard_table=QTableView()
        self.dashboard_model=_TableDataModel(['Cell','KPI','Corner','Temp','VOP',
            'A','B','Unit','Gap','Gap Type','Symmetric Diff %','Flag'],self)
        self.dashboard_table.setModel(self.dashboard_model)
        self.dashboard_table.setAlternatingRowColors(True)
        self.dashboard_table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.dashboard_table,1)
        self.pages.addTab(tab,'Dashboard')

    def _refresh_dashboard(self, *_: Any) -> None:
        if self.profile_path is None or self._dashboard_busy:
            return
        self._dashboard_busy=True
        self.dashboard_status.setText('Reading observed job status and KPI results in background…')
        self._dashboard_task=self._start_background(dashboard_snapshot,
            self._dashboard_done,self._dashboard_error,str(self.profile_path),
            str(self._workspace_path()),str(ROOT),str(self.scope_box.currentData() or 'all'))

    def _dashboard_done(self, packet: Any) -> None:
        self._dashboard_busy=False
        if self.profile_path is None or packet[0][0]!=str(self.profile_path):
            return
        value=packet[1]
        self._dashboard_last=value
        jobs=value['jobs']; kpi=value['kpi']
        self.dashboard_status.setText(f"{value['profile_id']} / {value['scope']}  |  "
              f"{kpi['message']}  |  {kpi.get('warning','')}")
        self.dashboard_jobs.setText('Jobs (planned): '+str(jobs['total'])+' | '
             +', '.join(f'{k}: {n}' for k,n in sorted(jobs['counts'].items())))
        self.dashboard_kpis.setText(f"KPI rows: {kpi['rows']} | finite: {kpi['valid_rows']} | "
             f"invalid: {kpi['invalid_rows']} | matching A/B observations: {kpi['compared']} "
             f"{'(first rows only)' if kpi['truncated'] else ''}")
        cols=['cell','item','corner','temp','vop','baseline','target','unit','gap',
              'gap_type','symmetric_difference_pct','flag']
        self.dashboard_model.replace(self.dashboard_model.headers,
              [tuple(str(row[k]) if row.get(k) is not None else '' for k in cols)
                for row in kpi['ranked']])

    def _dashboard_error(self, error: str) -> None:
        self._dashboard_busy=False
        self.dashboard_status.setText('Dashboard error: '+error)

    def _export_dashboard(self, *_: Any) -> None:
        if self._dashboard_last is None:
            QMessageBox.information(self,'No dashboard','Refresh dashboard first')
            return
        filename,_=QFileDialog.getSaveFileName(self,'Save dashboard summary',
            str(self._workspace_path()/'dashboard_summary.json'),'JSON (*.json)')
        if filename:
            self._dashboard_task=self._start_background(export_dashboard,
                self._dashboard_exported,self._dashboard_error,filename,self._dashboard_last)

    def _dashboard_exported(self, packet: Any) -> None:
        self.dashboard_status.setText('Saved dashboard summary: '+packet[1])

    def _create_config_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.config_pages = QTabWidget()
        layout.addWidget(self.config_pages)

        simple_area = QScrollArea()
        simple_area.setWidgetResizable(True)
        simple = QWidget()
        simple_layout = QVBoxLayout(simple)
        simple_layout.setContentsMargins(15, 16, 20, 16)
        simple_layout.setSpacing(13)
        self.fields: dict[str, Any] = {}

        general, form = _group("Simulation / Scheduler")
        for key, label, kind, default in [
            ("profile.name", "Profile name", "text", "SRAM comparison"),
            ("simulator.executable", "Simulator launcher", "text", "primesim_sub"),
            ("simulator.version", "Simulator version", "text", ""),
            ("simulator.mc_events", "Monte Carlo events", "int", 10000),
            ("submission.max_workers", "Parallel submitters", "int", 8),
            ("scheduler.queue", "LSF queue", "text", "pss_short"),
        ]:
            field = _line(default) if kind == "text" else _number(default, minimum=1)
            self.fields[key] = field
            form.addRow(label, field)
            if kind == "text": field.textEdited.connect(self._mark_dirty)
            else: field.valueChanged.connect(self._mark_dirty)
        simple_layout.addWidget(general)

        models, form = _group("Model selection — custom YAML keys (AA/BB, PDK1/PDK2, etc.)")
        guidance = QLabel(
            "Model key identifies the YAML models entry; Display name is used in reports. "
            "Leave target key blank for single-model mode."
        )
        guidance.setWordWrap(True)
        form.addRow(guidance)
        self.model_controls: dict[str, dict[str, QLineEdit]] = {}
        for role, label in (("baseline", "Baseline"), ("target", "Target")):
            widgets = {}
            for field_name, suffix in (("key", "YAML model key"),
                                       ("name", "Display name"),
                                       ("spice_lib", "SPICE .lib path")):
                widget = _line()
                widget.textEdited.connect(self._mark_dirty)
                form.addRow(f"{label} / {suffix}", widget)
                widgets[field_name] = widget
            self.model_controls[role] = widgets
        self.model_provenance = QLabel("PDK Node / Platform / Version: available after loading .lib headers")
        self.model_provenance.setObjectName("muted")
        self.model_provenance.setWordWrap(True)
        form.addRow("Header metadata", self.model_provenance)
        simple_layout.addWidget(models)

        delta_group, form = _group("TR Delta-L — one setting per process Node (common to HD/HC/ULL)")
        for device in ("PU", "PG", "PD"):
            field = _delta_spin()
            self.fields[f"tr.deltal_nm.{device}"] = field
            field.valueChanged.connect(self._mark_dirty)
            form.addRow(f"{device} ΔL", field)
        simple_layout.addWidget(delta_group)

        operating, form = _group("Operating points — normal Device / Margin dependency")
        operating_help = QLabel(
            "Temperature sweep: temperatures below are simulated at Reference VOP. "
            "VOP sweep: voltages below are simulated at Reference temperature. "
            "Used by ALL / Device / Margin dependency jobs. "
            "Special KPI conditions and opt-in Corner Spec have separate settings; "
            "some Special voltage targets are scaled from Reference VOP."
        )
        operating_help.setObjectName("muted")
        operating_help.setWordWrap(True)
        form.addRow(operating_help)
        for key, label in [
            ("simulation.dependency_corners", "Dependency corners (TT, FF, ... )"),
            ("simulation.temperature.points", "Temp sweep at Reference VOP [°C]"),
            ("simulation.vop.points", "VOP sweep at Reference temp [V]"),
        ]:
            edit = _line(placeholder="Comma-separated values")
            edit.textEdited.connect(self._mark_dirty)
            self.fields[key] = edit
            form.addRow(label, edit)
        for key, label, digits, maximum in [
            ("simulation.vop.reference", "Reference VOP [V] — Temp sweep & Special scale", 4, 5.0),
            ("simulation.temperature.reference", "Reference temp [°C] — VOP sweep", 2, 300.0),
        ]:
            spin = QDoubleSpinBox()
            spin.setDecimals(digits)
            spin.setRange(-100.0 if "temperature" in key else 0.001, maximum)
            spin.setSingleStep(0.025 if "vop" in key else 5)
            spin.valueChanged.connect(self._mark_dirty)
            self.fields[key] = spin
            form.addRow(label, spin)
        self.dependency_note = QLabel(
            "Note: Low-V SNMR/BWRM temperature sweep uses Reference VOP × "
            "simulation.margin_temperature.vdd_scale (default 0.9). "
            "Corner Spec uses corner_spec.vop / temperature settings instead."
        )
        self.dependency_note.setObjectName("muted")
        self.dependency_note.setWordWrap(True)
        form.addRow(self.dependency_note)
        simple_layout.addWidget(operating)

        cells_group = QGroupBox("Device / cell geometry — per-cell values are separate from TR ΔL")
        cell_layout = QVBoxLayout(cells_group)
        self.cell_table = QTableWidget()
        self.cell_table.setAlternatingRowColors(True)
        self.cell_table.setColumnCount(7)
        self.cell_table.setHorizontalHeaderLabels(["Cell", "Device", "SPICE model 1", "SPICE model 2", "W (nm)", "L (nm)", "NFIN"])
        self.cell_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.cell_table.setMinimumHeight(245)
        self.cell_table.itemChanged.connect(lambda _: self._mark_dirty())
        cell_layout.addWidget(self.cell_table)
        simple_layout.addWidget(cells_group)
        simple_layout.addStretch(1)
        simple_area.setWidget(simple)
        self.config_pages.addTab(simple_area, "Simple settings")

        yaml_widget = QWidget()
        ylayout = QVBoxLayout(yaml_widget)
        notice = QLabel("Advanced: full YAML configuration. Changes here are used by both GUI and CLI. Save before running.")
        notice.setObjectName("muted")
        ylayout.addWidget(notice)
        self.yaml_editor = QPlainTextEdit()
        self.yaml_editor.setFont(QFont("DejaVu Sans Mono", 10))
        self.yaml_editor.textChanged.connect(self._raw_yaml_edited)
        ylayout.addWidget(self.yaml_editor)
        self.config_pages.addTab(yaml_widget, "Advanced YAML")
        self.config_pages.currentChanged.connect(self._config_page_changed)

        bottom = QHBoxLayout()
        bottom.addStretch()
        self.save_button = QPushButton("Save settings to YAML")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self._save_config)
        bottom.addWidget(self.save_button)
        layout.addLayout(bottom)
        self.pages.addTab(tab, "Configuration")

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
                      "FINISHED_NO_MEASURE", "SUBMIT_ERROR", "SUBMIT_UNKNOWN", "STATUS ERROR"):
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

    def _create_reports_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        row = QHBoxLayout()
        row.addWidget(QLabel("Report"))
        self.report_box = QComboBox()
        self.report_box.currentIndexChanged.connect(self._preview_report)
        row.addWidget(self.report_box, 1)
        b = QPushButton("Refresh reports")
        b.clicked.connect(self._refresh_reports)
        row.addWidget(b)
        b = QPushButton("Open results folder")
        b.clicked.connect(self._open_results_folder)
        row.addWidget(b)
        layout.addLayout(row)
        self.report_info = QLabel("Reports appear after parsing.")
        self.report_info.setObjectName("muted")
        layout.addWidget(self.report_info)
        self.report_table = QTableView()
        self.report_model = _TableDataModel([], self)
        self.report_table.setModel(self.report_model)
        self.report_table.setAlternatingRowColors(True)
        self.report_table.verticalHeader().setVisible(False)
        self.report_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        layout.addWidget(self.report_table)
        self.pages.addTab(tab, "Reports")

    def _create_plot_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        top = QHBoxLayout()
        top.addWidget(QLabel("Source: kpi_results.csv (actual calculated KPIs)"), 1)
        b = QPushButton("Refresh curves")
        b.clicked.connect(self._load_plots)
        top.addWidget(b)
        self.plot_export = QPushButton("Export PNG")
        self.plot_export.clicked.connect(self._export_plot)
        top.addWidget(self.plot_export)
        self.plot_csv_export = QPushButton("Export plotted CSV")
        self.plot_csv_export.clicked.connect(self._export_plot_csv)
        top.addWidget(self.plot_csv_export)
        layout.addLayout(top)
        row = QHBoxLayout()
        self.plot_scope = QComboBox()
        for label,value in [('ALL','all'),('Device','device'),('Margin','margin'),
                   ('Special','special'),('Corner Spec','corner_spec'),
                   ('Corner Spec full temp','corner_spec_full_temp')]:
            self.plot_scope.addItem(label,value)
        self.plot_scope.currentIndexChanged.connect(self._load_plots)
        row.addWidget(QLabel('Results Scope'))
        row.addWidget(self.plot_scope)
        self.plot_axis = QComboBox()
        self.plot_axis.addItems(["Temperature", "VOP"])
        self.plot_cell = QComboBox()
        self.plot_item = QComboBox()
        self.plot_curve = QComboBox()
        self.plot_mode = QComboBox()
        self.plot_mode.addItems(["Absolute", "B-A", "B/A"])
        self.plot_overlay = QCheckBox("Overlay all corners")
        self.plot_overlay.setToolTip("Overlay only matching Cell/KPI/device/statistic/purpose and fixed operating point")
        self.plot_overlay.toggled.connect(self._draw_selected_plot)
        for title, field in (("X axis", self.plot_axis), ("Cell", self.plot_cell),
                             ("KPI", self.plot_item), ("Series", self.plot_curve),
                             ("Display", self.plot_mode)):
            row.addWidget(QLabel(title))
            row.addWidget(field, 2 if field is self.plot_curve else 1)
        row.addWidget(self.plot_overlay)
        layout.addLayout(row)
        self.plot_info = QLabel("Generate KPI results first; select a profile and Refresh curves.")
        self.plot_info.setObjectName("muted")
        layout.addWidget(self.plot_info)
        self.plot_canvas = ComparisonPlot()
        layout.addWidget(self.plot_canvas, 1)
        for box in (self.plot_axis, self.plot_cell, self.plot_item):
            box.currentIndexChanged.connect(self._filter_plot_curves)
        self.plot_curve.currentIndexChanged.connect(self._draw_selected_plot)
        self.plot_mode.currentIndexChanged.connect(self._draw_selected_plot)
        self.pages.addTab(tab, "Plot Explorer")

    def _create_history_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        notice = QLabel("SQLite snapshots are optional. Shared DB files require verified cross-host file locking. "
                        "Rollback journal (not WAL) is used; imports are explicit and never block PrimeSim.")
        notice.setWordWrap(True)
        notice.setObjectName("muted")
        layout.addWidget(notice)
        row = QHBoxLayout()
        row.addWidget(QLabel("Database"))
        self.db_path = _line(self._workspace_path() / "sram_comparison_history.sqlite3")
        row.addWidget(self.db_path, 1)
        for name, callback in (("Browse", self._browse_db),
                               ("Import existing KPI…", self._import_current_history),
                               ("Parse existing runs", self._parse_existing_runs),
                               ("Refresh history", self._refresh_history),
                               ("PDK versions", self._browse_pdk_history),
                               ("Check DB", self._check_db)):
            b = QPushButton(name)
            b.clicked.connect(callback)
            row.addWidget(b)
        layout.addLayout(row)
        self.history_info = QLabel("No database loaded")
        layout.addWidget(self.history_info)
        self.history_table = QTableView()
        self.history_model = _TableDataModel(["ID", "Profile", "Imported (UTC)", "Rows", "CSV", "SHA256"], self)
        self.history_table.setModel(self.history_model)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.history_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.history_table, 1)
        history_actions = QHBoxLayout()
        b = QPushButton('Preview selected snapshot')
        b.clicked.connect(self._preview_selected_history)
        history_actions.addWidget(b)
        b = QPushButton('Delete selected snapshot (Admin)')
        b.setObjectName('danger')
        b.clicked.connect(self._delete_selected_history)
        history_actions.addWidget(b)
        history_actions.addStretch(1)
        layout.addLayout(history_actions)
        comparison = QHBoxLayout()
        comparison.addWidget(QLabel("Historical comparison"))
        self.history_a = QComboBox()
        self.history_b = QComboBox()
        comparison.addWidget(self.history_a, 1)
        comparison.addWidget(QLabel("vs"))
        comparison.addWidget(self.history_b, 1)
        self.version_item_filter = _line(placeholder='KPI (blank = all)')
        comparison.addWidget(self.version_item_filter)
        b = QPushButton("Compare versions")
        b.clicked.connect(self._compare_history)
        comparison.addWidget(b)
        export_button = QPushButton("Export diff CSV")
        export_button.clicked.connect(self._export_version_diff)
        comparison.addWidget(export_button)
        self._current_version_rows = []
        layout.addLayout(comparison)
        self.history_diff = QTableView()
        self.history_diff_model = _TableDataModel(["Model", "Cell", "Item", "Device", "Corner", "Stat", "Temp", "VOP", "Baseline", "Target", "Delta", "Ratio"], self)
        self.history_diff.setModel(self.history_diff_model)
        layout.addWidget(self.history_diff, 1)
        self.pages.addTab(tab, "History / DB")

    def _create_matrix_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        intro = QLabel("Simulation Matrix — filter exact planned jobs before submission. "
                       "Empty filter = ALL. Temp in °C, VOP in V. Scope comes from Jobs & Execution.")
        intro.setObjectName('muted'); intro.setWordWrap(True)
        layout.addWidget(intro)
        self.matrix_fields = {}
        formgroup = QGroupBox('Select subset of operating points / models')
        grid = QGridLayout(formgroup)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        for idx, (field, label, example) in enumerate((
                ('model_key','Model keys','AA, BB'),('cell','Cells','HD, HC'),
                ('corner','Corners','TT, SSG'),('deck','Decks','tr, snmr_iread'),
                ('variation','Variation','global, local, grand, fixed'),
                ('temp','Temperature (°C)','-40, 25'),('vop','VOP (V)','0.675, 0.75'))):
            edit = _line(placeholder=example+'  (blank = ALL)')
            edit.setMinimumWidth(145)
            edit.textChanged.connect(self._invalidate_matrix_preview)
            self.matrix_fields[field] = edit
            r,c = divmod(idx,2)
            grid.addWidget(QLabel(label),r,c*2)
            grid.addWidget(edit,r,c*2+1)
        help_text=QLabel('Comma-separated exact values. Blank fields include all planned jobs. '
                          'Use Preview before Run; existing/eligible jobs are not submitted twice.')
        help_text.setObjectName('muted');help_text.setWordWrap(True)
        grid.addWidget(help_text,4,0,1,4)
        layout.addWidget(formgroup)
        line = QHBoxLayout()
        b = QPushButton('Preview selected jobs')
        b.clicked.connect(self._preview_matrix)
        line.addWidget(b)
        b = QPushButton('Run selected matrix')
        b.setObjectName('primary')
        b.clicked.connect(self._run_matrix)
        line.addWidget(b)
        line.addStretch()
        self.matrix_summary = QLabel('No selection preview')
        line.addWidget(self.matrix_summary)
        layout.addLayout(line)
        self.matrix_table = QTableView()
        self.matrix_model = _TableDataModel(['Run ID','Model','Cell','Deck','Corner',
                                            'Variation','Temp °C','VOP V','Purpose','Preview status'],self)
        self.matrix_table.setModel(self.matrix_model)
        self.matrix_table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.matrix_table,1)
        self.pages.addTab(tab,'Simulation Matrix')

    def _create_pdk_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        heading = QHBoxLayout()
        heading.addWidget(QLabel('PDK Registry — active libraries & historical KPI snapshots'),1)
        b = QPushButton('Scan selected libraries')
        b.clicked.connect(self._load_pdk_registry)
        heading.addWidget(b)
        layout.addLayout(heading)
        self.pdk_info = QLabel('Node / Platform / Version is detected from the top of each .lib')
        self.pdk_info.setObjectName('muted')
        layout.addWidget(self.pdk_info)
        self.pdk_table = QTableView()
        self.pdk_model = _TableDataModel(['Model key','Display name','Role','Node','Platform',
                                          'PDK Version','Status','Library path'],self)
        self.pdk_table.setModel(self.pdk_model)
        self.pdk_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.pdk_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.pdk_table.horizontalHeader().setSectionResizeMode(7,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.pdk_table,1)
        nav = QHBoxLayout()
        b=QPushButton('Show selected model history')
        b.clicked.connect(self._pdk_show_lineage)
        nav.addWidget(b)
        b=QPushButton('Compare selected snapshots')
        b.clicked.connect(self._pdk_compare_lineage)
        nav.addWidget(b)
        nav.addStretch(1)
        layout.addLayout(nav)
        self.pdk_lineage_table=QTableView()
        self.pdk_lineage_model=_TableDataModel(['Import ID','Model','Node','Platform','Version','Mode','KPI rows','Imported UTC'],self)
        self.pdk_lineage_table.setModel(self.pdk_lineage_model)
        self.pdk_lineage_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.pdk_lineage_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self.pdk_lineage_table,1)
        note = QLabel('The full library hash is deliberately NOT calculated on every scan. '
                      'Version header changes are tracked by the engine fingerprint; '
                      'future content-level VCS requires a separate hash/snapshot policy.')
        note.setWordWrap(True)
        note.setObjectName('muted')
        layout.addWidget(note)
        self.pages.addTab(tab,'PDK Registry')

    def _create_admin_tab(self) -> None:
        tab=QWidget()
        layout=QVBoxLayout(tab)
        heading=QLabel('Administrator mode — destructive SQLite actions')
        heading.setObjectName('sectionTitle');layout.addWidget(heading)
        notice=QLabel('The password protects actions inside this application only. '
             'It does NOT prevent users with direct filesystem/SQLite access from modifying the DB. '
             'Use project account permissions and reliable cross-host locks.')
        notice.setWordWrap(True);layout.addWidget(notice)
        layout.addWidget(QLabel('Admin password file: <workspace>/.sram_compare_admin.json (PBKDF2; mode 0600)'))
        setup=QPushButton('Configure administrator password (first setup)')
        setup.clicked.connect(self._setup_admin_password)
        layout.addWidget(setup)
        reset=QPushButton('Reset SQLite history database (backup first)')
        reset.setObjectName('danger')
        reset.clicked.connect(self._reset_database)
        layout.addWidget(reset)
        self.admin_info=QLabel('No destructive operations run automatically')
        self.admin_info.setWordWrap(True);layout.addWidget(self.admin_info)
        layout.addStretch(1)
        self.pages.addTab(tab,'Admin')

    def _setup_admin_password(self, *_: Any) -> None:
        if is_initialized(self._workspace_path()):
            QMessageBox.information(self,'Already configured',
                 'Administrator password already exists for this workspace. '
                 'This interface does not overwrite or recover existing passwords.')
            return
        password,ok=QInputDialog.getText(self,'Setup administrator password',
                     'New password (at least 12 characters):',QLineEdit.EchoMode.Password)
        if not ok:return
        repeated,ok=QInputDialog.getText(self,'Confirm administrator password',
                     'Repeat password:',QLineEdit.EchoMode.Password)
        if not ok:return
        if password!=repeated:
            QMessageBox.warning(self,'Password mismatch','Passwords do not match');return
        self._admin_task=self._start_background(initialize_admin_password,
               self._admin_setup_done,self._admin_error,str(self._workspace_path()),password)

    def _admin_setup_done(self, packet: Any) -> None:
        self.admin_info.setText('Administrator credential created: '+packet[1])

    def _reset_database(self, *_: Any) -> None:
        if self._history_busy:
            QMessageBox.information(self,'Busy','Another database task is still running')
            return
        password=self._admin_password_prompt()
        if password is None:return
        text,ok=QInputDialog.getText(self,'Reset database: final confirmation',
                    'Type RESET DATABASE to remove all imported snapshots:')
        if not ok or text!='RESET DATABASE':return
        if QMessageBox.warning(self,'Final database reset confirmation',
                   'All imported history snapshots will be erased from the selected database.\n'
                   'A backup is created first. Existing CSV and run directories stay unchanged.\n'
                   'Proceed?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                   QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        self._history_busy=True
        self.admin_info.setText('Creating SQLite backup and resetting snapshots in background…')
        self._admin_task=self._start_background(clear_history_database,
               self._admin_reset_done,self._admin_error,self.db_path.text().strip(),
               str(self._workspace_path()),password,'RESET DATABASE')

    def _admin_reset_done(self, packet: Any) -> None:
        self._history_busy=False
        result=packet[1]
        self.admin_info.setText(f"Reset {result['snapshots_removed']} snapshot(s). Backup: {result['backup']}")
        self._refresh_history()

    def _admin_error(self, error: str) -> None:
        self._history_busy=False
        self.admin_info.setText('Admin error: '+error)

    def _pdk_show_lineage(self, *_: Any) -> None:
        selected=self.pdk_table.selectionModel().selectedRows()
        if not selected:
            QMessageBox.information(self,'PDK lineage','Select a model in PDK Registry first');return
        model=self.pdk_model.rows[selected[0].row()][0]
        self.pdk_info.setText(f'Finding historical KPI snapshots for model {model}…')
        self._pdk_history_task=self._start_background(pdk_model_lineage,
             self._pdk_lineage_done,self._pdk_error,self.db_path.text().strip(),str(model))

    def _pdk_lineage_done(self, packet: Any) -> None:
        rows=packet[1]['rows']
        columns=['import_id','model_key','node','platform','version','source_scope','kpi_count','imported_at']
        self.pdk_lineage_model.replace(self.pdk_lineage_model.headers,[
             tuple(str(r.get(k) if r.get(k) is not None else '') for k in columns) for r in rows])
        model_key=packet[0][1]
        active=next((r for r in self.pdk_model.rows if str(r[0])==model_key),None)
        if active and rows:
            latest=rows[0]
            current=(str(active[3]),str(active[4]),str(active[5]))
            stored=(str(latest.get('node') or ''),str(latest.get('platform') or ''),
                    str(latest.get('version') or ''))
            status=('Current library matches latest historical revision' if current==stored else
                    'Current library differs from latest historical revision')
        else:
            status='No historical version match yet'
        self.pdk_info.setText(f'{len(rows)} historical snapshot(s). {status}. '
                              'Select two to compare their KPIs.')

    def _pdk_compare_lineage(self, *_: Any) -> None:
        selected=self.pdk_lineage_table.selectionModel().selectedRows()
        if len(selected)!=2:
            QMessageBox.information(self,'PDK comparison','Select exactly two historical snapshot rows')
            return
        ids=[int(self.pdk_lineage_model.rows[i.row()][0]) for i in selected]
        if ids[0]==ids[1]:return
        self.pages.setCurrentWidget(self.history_table.parentWidget())
        self._refresh_history_for_comparison=ids
        # Existing History panel already owns the comparison worker; use it.
        self._refresh_history()

    def _discover_profiles(self) -> None:
        previous = str(self.profile_path or "")
        dirs = (ROOT / "config", self._workspace_path() / "config")
        profiles = sorted({p.resolve() for folder in dirs if folder.exists()
                           for pat in ("*.yaml", "*.yml") for p in folder.glob(pat)})
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        for p in profiles:
            origin = "bundle" if p.parent == ROOT / "config" else "workspace"
            self.profile_combo.addItem(f"{p.name}  [{origin}]", str(p))
        if self.profile_path and self.profile_path.exists() and self.profile_path not in profiles:
            self.profile_combo.addItem(f"{self.profile_path.name}  [external]", str(self.profile_path))
        index = self.profile_combo.findData(previous)
        self.profile_combo.setCurrentIndex(index if index >= 0 else 0)
        self.profile_combo.blockSignals(False)
        self._profile_changed()

    def _profile_changed(self) -> None:
        selected = self.profile_combo.currentData()
        if not selected:
            return
        path = Path(str(selected))
        if path == self.profile_path:
            return
        if self._dirty or self.yaml_editor.document().isModified():
            answer = QMessageBox.question(self, "Discard changes?", "Unsaved profile edits will be lost. Continue?")
            if answer != QMessageBox.StandardButton.Yes:
                idx = self.profile_combo.findData(str(self.profile_path))
                self.profile_combo.blockSignals(True)
                if idx >= 0: self.profile_combo.setCurrentIndex(idx)
                self.profile_combo.blockSignals(False)
                return
        try:
            text = path.read_text(encoding="utf-8")
            raw = yaml.safe_load(text)
            if not isinstance(raw, dict):
                raise ValueError("YAML root must be a mapping")
            self.profile_path = path
            self.raw = raw
            self._dashboard_last = None
            self._invalidate_matrix_preview()
            self._fill_fields(raw)
            self._loading = True
            self.yaml_editor.setPlainText(text)
            self.yaml_editor.document().setModified(False)
            self._loading = False
            self._dirty = False
            self.statusBar().showMessage(f"Loaded Node profile: {path}")
            self._refresh_jobs()
            self._refresh_reports()
        except Exception as exc:
            QMessageBox.warning(self, "Cannot load YAML", f"{path}\n\n{exc}")

    def _browse_profile(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Select Node YAML", str(ROOT / "config"), "YAML (*.yaml *.yml)")
        if filename:
            path = str(Path(filename).resolve())
            index = self.profile_combo.findData(path)
            if index < 0:
                self.profile_combo.addItem(f"{Path(path).name}  [external]", path)
                index = self.profile_combo.count() - 1
            self.profile_combo.setCurrentIndex(index)

    def _duplicate_profile(self) -> None:
        """Make an editable node-specific profile without overwriting bundle defaults."""
        if self.profile_path is None:
            return
        if self._dirty or self.yaml_editor.document().isModified():
            QMessageBox.warning(self, "Unsaved edits", "Save the current YAML before duplicating.")
            return
        dest_dir = self._workspace_path() / "config"
        dest_dir.mkdir(parents=True, exist_ok=True)
        suggested = str(dest_dir / (self.profile_path.stem + "_node.yaml"))
        filename, _ = QFileDialog.getSaveFileName(self, "Create Node YAML", suggested, "YAML (*.yaml *.yml)")
        if not filename:
            return
        target = Path(filename).resolve()
        if target == self.profile_path.resolve():
            QMessageBox.warning(self, "Same file", "Choose a new filename for the Node profile.")
            return
        if target.exists():
            QMessageBox.warning(self, "File exists", "Choose a new filename (existing files will not be overwritten).")
            return
        try:
            # Assign a unique output profile id to avoid merging unrelated Node results.
            duplicated = deepcopy(self.raw)
            if not isinstance(duplicated.get("profile"), dict):
                duplicated["profile"] = {}
            import re
            duplicated["profile"]["id"] = re.sub(r"[^A-Za-z0-9_.-]+", "_", target.stem).strip("._") or "node"
            duplicated["profile"]["name"] = target.stem
            target.write_text(yaml.safe_dump(duplicated, allow_unicode=True, sort_keys=False), encoding="utf-8")
            self.profile_path = None
            self._discover_profiles()
            index = self.profile_combo.findData(str(target))
            if index < 0:
                self.profile_combo.addItem(f"{target.name}  [external]", str(target))
                index = self.profile_combo.count() - 1
            self.profile_combo.setCurrentIndex(index)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot duplicate profile", str(exc))

    def _workspace_path(self) -> Path:
        value = self.workspace_edit.text().strip() if hasattr(self, "workspace_edit") else str(self.workspace)
        return Path(value).expanduser().resolve() if value else self.workspace

    def _browse_workspace(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose working directory", str(self._workspace_path()))
        if folder:
            self.workspace_edit.setText(folder)
            self.workspace = Path(folder).resolve()
            self._discover_profiles()
            self._refresh_jobs()
            self._refresh_reports()

    @staticmethod
    def _nested(raw: dict, path: str, default: Any) -> Any:
        node: Any = raw
        fallback: Any = DEFAULTS
        for part in path.split("."):
            node = node.get(part) if isinstance(node, dict) else None
            fallback = fallback.get(part) if isinstance(fallback, dict) else None
        return node if node is not None else (fallback if fallback is not None else default)

    @staticmethod
    def _put(raw: dict, dotted: str, value: Any) -> None:
        node = raw
        keys = dotted.split(".")
        for key in keys[:-1]:
            if not isinstance(node.get(key), dict): node[key] = {}
            node = node[key]
        node[keys[-1]] = value

    def _fill_fields(self, raw: dict) -> None:
        self._loading = True
        try:
            for name, w in self.fields.items():
                default = 2.0 if name.startswith("tr.deltal_nm") else ""
                value = self._nested(raw, name, default)
                if isinstance(w, (QDoubleSpinBox, QSpinBox)):
                    w.setValue(float(value) if isinstance(w, QDoubleSpinBox) else int(value))
                elif isinstance(value, list):
                    w.setText(", ".join(str(x) for x in value))
                else:
                    w.setText(str(value if value is not None else ""))
            comparison = {**DEFAULTS.get("comparison", {}), **(raw.get("comparison") or {})}
            models = raw.get("models", {})
            for role in ("baseline", "target"):
                key = str(comparison.get(role) or "")
                block = models.get(key, {}) if isinstance(models.get(key), dict) else {}
                widgets = self.model_controls[role]
                widgets["key"].setText(key)
                widgets["name"].setText(str(block.get("name") or key))
                widgets["spice_lib"].setText(str(block.get("spice_lib") or ""))
            self._show_pdk_metadata(raw)
            self.cell_table.setRowCount(0)
            for cell_name, devices in raw.get("cells", {}).items():
                for dev in ("PU", "PG", "PD"):
                    props = devices.get(dev, {})
                    idx = self.cell_table.rowCount()
                    self.cell_table.insertRow(idx)
                    values = [cell_name, dev, props.get("spice_model_1", ""), props.get("spice_model_2", ""),
                              props.get("W", ""), props.get("L", ""), props.get("nfin", "")]
                    for c, value in enumerate(values):
                        item = QTableWidgetItem(str(value))
                        if c < 2: item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                        self.cell_table.setItem(idx, c, item)
        finally:
            self._loading = False
            self._dirty = False

    def _show_pdk_metadata(self, raw: dict) -> None:
        """Read-only display of metadata when model library paths are reachable."""
        # This is intentionally a placeholder until validation, because opening
        # remote model files must never block the GUI main thread.
        self.model_provenance.setText(
            "PDK Node / Platform / Version will be parsed from the .lib header "
            "during background validation and CLI execution (not saved in YAML)."
        )

    def _mark_dirty(self, *_: Any) -> None:
        if not self._loading: self._dirty = True

    def _raw_yaml_edited(self) -> None:
        if not self._loading: self._dirty = True

    def _config_page_changed(self, _index: int) -> None:
        # Both views reflect the last saved profile, not speculative unsaved edits.
        pass

    def _save_config(self) -> None:
        if self._saving:
            return
        if self.profile_path is None:
            QMessageBox.warning(self, "No profile", "Select a Node YAML profile first.")
            return
        advanced = self.config_pages.currentIndex() == 1
        try:
            if advanced:
                content = self.yaml_editor.toPlainText()
                updated = yaml.safe_load(content)
                if not isinstance(updated, dict): raise ValueError("YAML must contain a mapping")
            else:
                if self.yaml_editor.document().isModified():
                    raise ValueError("Unsaved Advanced YAML edits exist. Save them in the Advanced YAML tab first.")
                updated = update_model_mapping(self.raw, {
                    role: {name: widget.text().strip() for name, widget in widgets.items()}
                    for role, widgets in self.model_controls.items()
                })
                for name, widget in self.fields.items():
                    if name in ("simulation.temperature.points", "simulation.vop.points"):
                        value = _csv_list(widget.text(), name)
                    elif name == "simulation.dependency_corners":
                        value = [x.strip() for x in widget.text().split(",") if x.strip()]
                        if not value: raise ValueError("At least one dependency corner is required")
                    elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
                        value = widget.value()
                    else:
                        value = widget.text().strip()
                    self._put(updated, name, value)
                for row in range(self.cell_table.rowCount()):
                    vals = [self.cell_table.item(row, col).text().strip() for col in range(7)]
                    cell, dev, m1, m2, width, length, nfin = vals
                    for key, value in (("spice_model_1", m1), ("spice_model_2", m2)):
                        self._put(updated, f"cells.{cell}.{dev}.{key}", value)
                    for key, rawval in (("W", width), ("L", length), ("nfin", nfin)):
                        try:
                            value = int(rawval) if key == "nfin" else float(rawval)
                        except ValueError:
                            # Preserve explicit redactions; readiness checks will block runs.
                            if rawval.startswith(("REPLACE_", "YOUR_", "CHANGE_ME")) or "*" in rawval:
                                value = rawval
                            else: raise ValueError(f"cells.{cell}.{dev}.{key}: must be a number (or redacted marker)")
                        self._put(updated, f"cells.{cell}.{dev}.{key}", value)
                content = yaml.safe_dump(updated, allow_unicode=True, sort_keys=False, width=120)
            # All filesystem writes + validation happen in the worker thread.
            # Prepare the YAML snapshot in the GUI thread; worker never accesses widgets.
            self._saving = True
            self._save_updated = updated
            self._save_content = content
            self.save_button.setEnabled(False)
            self.profile_combo.setEnabled(False)
            self.config_pages.setEnabled(False)
            self._save_task = self._start_background(
                save_yaml_profile,
                self._save_done,
                self._save_failed,
                str(self.profile_path), str(self._workspace_path()), str(ROOT), content,
            )
        except Exception as exc:
            QMessageBox.critical(self, "Cannot save configuration", str(exc))

    @Slot(object)
    def _save_done(self, packet: tuple[tuple[str, ...], str]) -> None:
        _, path = packet
        updated, content = self._save_updated, self._save_content
        self._save_updated = self._save_content = None
        self._saving = False
        self._save_task = None
        self.save_button.setEnabled(True)
        self.profile_combo.setEnabled(True)
        self.config_pages.setEnabled(True)
        self.raw = updated
        self._fill_fields(updated)
        self._loading = True
        self.yaml_editor.setPlainText(content)
        self.yaml_editor.document().setModified(False)
        self._loading = False
        self._dirty = False
        self._log(f"Saved profile: {path}")
        self.statusBar().showMessage("Profile saved (previous version: .yaml.bak)")
        self._refresh_jobs()

    @Slot(str)
    def _save_failed(self, error: str) -> None:
        self._save_updated = self._save_content = None
        self._saving = False
        self._save_task = None
        self.save_button.setEnabled(True)
        self.profile_combo.setEnabled(True)
        self.config_pages.setEnabled(True)
        QMessageBox.critical(self, "Cannot save configuration", error)

    def _load_engine_config(self) -> dict:
        if self.profile_path is None: raise ValueError("Select a YAML profile")
        return load_config(self.profile_path, workspace_root=self._workspace_path(), resource_root=ROOT)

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

    def _start_background(self, function: Any, done: Any, failed: Any,
                          *args: Any) -> _BackgroundTask:
        worker = _BackgroundTask(function, *args)
        worker.signals.completed.connect(done)
        worker.signals.failed.connect(failed)
        self._pool.start(worker)
        return worker

    def _job_parameters(self) -> tuple[str, str, str, str] | None:
        if self.profile_path is None:
            return None
        return (str(self.profile_path), str(self._workspace_path()),
                str(ROOT), str(self.scope_box.currentData()), 500,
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
                   str(self.scope_box.currentData()), bool(self.force_box.isChecked()))
        self._launch_busy = True
        self._launch_request = request
        for button in self.action_buttons:
            button.setEnabled(False)
        self.statusBar().showMessage(f"Validating {command} in background…")
        self._launch_task = self._start_background(
            preflight_command, self._preflight_done, self._preflight_failed, *request[:4])

    @Slot(object)
    def _preflight_done(self, packet: tuple[tuple[str, ...], dict[str, Any]]) -> None:
        request = self._launch_request
        self._launch_busy = False
        self._launch_task = None
        self._launch_request = None
        # Drop stale requests if profile/workspace changed while scanning PDK.
        if (request is None or packet[0] != request[:4] or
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
            answer = QMessageBox.question(self, "Confirm PrimeSim execution",
                f"Execute '{command}' in {scope}?\n\n"
                "LSF/PrimeSim jobs may continue running after the GUI is closed.")
            if answer != QMessageBox.StandardButton.Yes:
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

    def _log(self, message: str) -> None:
        self._queue_log(message + "\n")

    def _results_dir(self) -> Path:
        # Avoid opening remote .lib headers on the Qt thread just to locate CSVs.
        configured = str(self.raw.get("profile", {}).get("id") or
                         (self.profile_path.stem if self.profile_path else "default"))
        profile_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", configured).strip("._") or "default"
        return self._workspace_path() / "results" / profile_id

    def _refresh_reports(self) -> None:
        if self.profile_path is None:
            return
        if self._report_busy:
            self._report_pending = True
            return
        params = (str(self.profile_path), str(self._workspace_path()), str(ROOT))
        self._report_busy = True
        self.report_info.setText("Discovering reports in background…")
        self._report_task = self._start_background(
            find_reports, self._report_done,
            self._report_failed, *params)

    @Slot(object)
    def _report_done(self, packet: tuple[tuple[str, ...], dict[str, Any]]) -> None:
        request, result = packet
        self._report_busy = False
        self._report_task = None
        current = (str(self.profile_path), str(self._workspace_path()), str(ROOT))
        if current == request:
            previous = self.report_box.currentData()
            self.report_box.blockSignals(True)
            self.report_box.clear()
            for label, path in result["files"]:
                self.report_box.addItem(label, path)
            index = self.report_box.findData(previous)
            if index >= 0:
                self.report_box.setCurrentIndex(index)
            self.report_box.blockSignals(False)
            self.report_info.setText(f"{len(result['files'])} CSV report(s) in {result['root']}")
            self._preview_report()
        else:
            self._report_pending = True
        if self._report_pending:
            self._report_pending = False
            self._refresh_reports()

    @Slot(str)
    def _report_failed(self, error: str) -> None:
        self._report_busy = False
        self._report_task = None
        self.report_info.setText(f"Cannot discover reports: {error}")
        if self._report_pending:
            self._report_pending = False
            self._refresh_reports()

    def _preview_report(self, *_: Any) -> None:
        filename = self.report_box.currentData()
        if not filename:
            self.report_model.replace([], [])
            return
        if self._preview_busy:
            self._preview_pending = True
            return
        self._preview_busy = True
        self.report_info.setText(f"Loading preview: {Path(str(filename)).name}…")
        self._preview_task = self._start_background(
            preview_csv, self._preview_done, self._preview_failed, str(filename))

    @Slot(object)
    def _preview_done(self, packet: tuple[tuple[str, ...], dict[str, Any]]) -> None:
        _, result = packet
        self._preview_busy = False
        self._preview_task = None
        if str(self.report_box.currentData() or "") == result["file"]:
            self.report_model.replace(result["headers"], result["rows"])
            self.report_info.setText(f"{Path(result['file']).name}: first {len(result['rows'])} rows shown")
        else:
            self._preview_pending = True
        if self._preview_pending:
            self._preview_pending = False
            self._preview_report()

    @Slot(str)
    def _preview_failed(self, error: str) -> None:
        self._preview_busy = False
        self._preview_task = None
        self.report_info.setText(f"Cannot load report: {error}")
        if self._preview_pending:
            self._preview_pending = False
            self._preview_report()

    def _open_results_folder(self) -> None:
        try:
            path = self._results_dir()
            path.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        except Exception as exc:
            QMessageBox.warning(self, "Cannot open results", str(exc))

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

    def _plot_source(self) -> str:
        scope = self.plot_scope.currentData() or 'all'
        root = self._results_dir()
        if scope != 'all':
            root = root/'modes'/scope
        return str(root/'kpi_results.csv')

    def _load_plots(self, *_: Any) -> None:
        if self.profile_path is None or self._plot_busy:
            return
        self._plot_busy = True
        source = self._plot_source()
        self.plot_info.setText('Loading plot catalog in background…')
        self._plot_task = self._start_background(build_plot_catalog, self._plots_done,
                    self._plots_failed, source)

    def _plots_done(self, packet: Any) -> None:
        self._plot_busy = False
        self._plot_task = None
        if packet[0][0] != self._plot_source():
            return
        result = packet[1]
        self._plot_catalog = result['curves']
        self.plot_info.setText(result['message'])
        self.plot_cell.blockSignals(True); self.plot_item.blockSignals(True)
        self.plot_cell.clear(); self.plot_item.clear()
        self.plot_cell.addItems(sorted({c['cell'] for c in self._plot_catalog}))
        self.plot_item.addItems(sorted({c['item'] for c in self._plot_catalog}))
        self.plot_cell.blockSignals(False); self.plot_item.blockSignals(False)
        self._filter_plot_curves()

    def _plots_failed(self, error: str) -> None:
        self._plot_busy = False
        self.plot_info.setText('Plot load error: '+error)

    def _filter_plot_curves(self, *_: Any) -> None:
        axis = self.plot_axis.currentText()
        cell = self.plot_cell.currentText()
        item = self.plot_item.currentText()
        self.plot_curve.blockSignals(True)
        self.plot_curve.clear()
        for index, c in enumerate(self._plot_catalog):
            if c['axis'] == axis and c['cell'] == cell and c['item'] == item:
                self.plot_curve.addItem(c['label'], index)
        self.plot_curve.blockSignals(False)
        self._draw_selected_plot()

    def _draw_selected_plot(self, *_: Any) -> None:
        index = self.plot_curve.currentData()
        if index is None or index >= len(self._plot_catalog):
            self.plot_canvas.set_curves([], self.plot_axis.currentText(), '', 'No matching curve')
            return
        curve = self._plot_catalog[index]
        model_keys = list(curve['data'])
        base = str(self.raw.get('comparison',{}).get('baseline') or (model_keys[0] if model_keys else ''))
        target = str(self.raw.get('comparison',{}).get('target') or (model_keys[1] if len(model_keys)>1 else ''))
        mode = self.plot_mode.currentText()
        plotted = (overlay_corner_series(self._plot_catalog, curve, mode, base, target)
                   if self.plot_overlay.isChecked() else selected_series(curve, mode, base, target))
        self.plot_canvas.set_curves(plotted['series'],
               curve['axis']+(' (°C)' if curve['axis']=='Temperature' else ' (V)'),
               plotted['unit'], curve['label'])
        if plotted.get('truncated'):
            self.plot_info.setText('Corner overlay limited to 8 visible series; narrow the selection for more.')

    def _export_plot(self, *_: Any) -> None:
        filename, _ = QFileDialog.getSaveFileName(self,'Export current plot',
                                  str(self._workspace_path()/'comparison_plot.png'),'PNG Image (*.png)')
        if filename:
            if not self.plot_canvas.grab().save(filename,'PNG'):
                QMessageBox.warning(self,'PNG export','Could not save image')

    def _export_plot_csv(self, *_: Any) -> None:
        if not self.plot_canvas.series:
            QMessageBox.information(self, 'No data', 'Select a plotted series first')
            return
        filename, _ = QFileDialog.getSaveFileName(self, 'Export visible series',
            str(self._workspace_path()/'comparison_plot.csv'),'CSV (*.csv)')
        if filename:
            try:
                n = write_plot_csv(filename, self.plot_canvas.series,
                    self.plot_axis.currentText(), self.plot_canvas.ylabel)
                self.plot_info.setText(f'Exported {n} visible data point(s) to {filename}')
            except OSError as exc:
                QMessageBox.warning(self,'CSV export',str(exc))

    def _browse_db(self, *_: Any) -> None:
        filename, _ = QFileDialog.getSaveFileName(self,'Select SQLite history DB',
                  self.db_path.text(), 'SQLite database (*.sqlite3 *.db)')
        if filename:
            self.db_path.setText(filename)
            self._refresh_history()

    def _parse_existing_runs(self, *_: Any) -> None:
        if self.profile_path is None:
            QMessageBox.warning(self,'Select profile','Select a Node YAML profile first')
            return
        QMessageBox.information(self,'Parse existing runs',
            'This runs the existing Parse + Report CLI workflow for the selected scope.\n'
            'It reads existing run results and does NOT submit any PrimeSim jobs.\n'
            'After completion, choose Import existing KPI to add the resulting CSV to SQLite.')
        self._start_command('parse-report')

    def _import_current_history(self, *_: Any) -> None:
        """List every existing canonical mode/profile CSV; never require a Run."""
        if self._history_busy:
            return
        self._history_busy = True
        self.history_info.setText('Finding existing KPI CSVs in background…')
        self._history_task = self._start_background(
            find_kpi_import_sources,self._choose_import_sources,self._history_error,
            str(self._workspace_path()))

    def _choose_import_sources(self, packet: Any) -> None:
        self._history_busy=False
        sources=packet[1]['sources']
        if not sources:
            QMessageBox.information(self,'Existing results not found',
              'No kpi_results.csv under results/<profile>/ or results/<profile>/modes/<scope>/.\n\n'
              'For older run directories with only .md0/.mt0 results, choose '
              'Jobs & Execution → Parse + Report (without running PrimeSim) first.')
            return
        dialog=QDialog(self)
        dialog.setWindowTitle('Choose existing KPI files for SQLite import')
        dialog.resize(900,480)
        vert=QVBoxLayout(dialog)
        note=QLabel('Select one or more CSVs. This imports existing results only; it never submits PrimeSim. '
                    'The current YAML is not assumed to describe other profiles.')
        note.setWordWrap(True);vert.addWidget(note)
        table=QTableView()
        model=_TableDataModel(['Profile','Mode','Size (KB)','Valid','CSV path'],dialog)
        model.replace(model.headers,[
            (r['profile_id'],r['scope'],str(round(r['bytes']/1024,1)),
             'Yes' if r['valid'] else 'No',r['path']) for r in sources])
        table.setModel(model)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        table.horizontalHeader().setSectionResizeMode(4,QHeaderView.ResizeMode.Stretch)
        vert.addWidget(table)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|
                                 QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
        vert.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            return
        indices=sorted({idx.row() for idx in table.selectionModel().selectedRows()})
        paths=[sources[i]['path'] for i in indices if sources[i]['valid']]
        if not paths:
            QMessageBox.warning(self,'Nothing selected','Select one or more valid KPI CSV rows')
            return
        answer=QMessageBox.question(self,'Import existing results',
               f'Import {len(paths)} selected CSV file(s) into SQLite?\n\n'
               'Shared databases require verified cross-host filesystem locks.\n'
               'Source CSVs will not be changed.')
        if answer!=QMessageBox.StandardButton.Yes:
            return
        self._history_busy=True
        self.history_info.setText(f'Importing {len(paths)} existing KPI file(s)…')
        self._history_task=self._start_background(import_many_sources,
           self._import_batch_done,self._history_error,str(self._workspace_path()),
           paths,self.db_path.text().strip(),str(self.profile_path or ''),
           str(self.raw.get('profile',{}).get('id') or (self.profile_path.stem if self.profile_path else '')))

    def _import_batch_done(self, packet: Any) -> None:
        self._history_busy=False
        rows=packet[1]['results']
        created=sum(not row['already_imported'] for row in rows)
        self.history_info.setText(f'Imported {created} new snapshot(s), '
                                  f'{len(rows)-created} already saved; {len(rows)} source(s).')
        self._refresh_history()

    def _selected_history_id(self) -> int | None:
        selected=self.history_table.selectionModel().selectedRows()
        if not selected:
            return None
        return int(self.history_model.rows[selected[0].row()][0])

    def _preview_selected_history(self, *_: Any) -> None:
        snapshot=self._selected_history_id()
        if snapshot is None or self._history_busy:
            QMessageBox.information(self,'Preview snapshot','Select a history row first')
            return
        self._history_busy=True
        self._history_task=self._start_background(preview_history_snapshot,
            self._history_preview_done,self._history_error,
            self.db_path.text().strip(),snapshot)

    def _history_preview_done(self, packet: Any) -> None:
        self._history_busy=False
        import json
        self._last_history_preview=packet[1]
        details=QMessageBox(self)
        details.setWindowTitle('SQLite snapshot preview (read-only)')
        details.setText(f"Snapshot #{self._last_history_preview['id']}  |  "
              f"{self._last_history_preview['profile_id']} / "
              f"{self._last_history_preview['source_scope']}  |  "
              f"{self._last_history_preview['row_count']} KPI rows")
        details.setDetailedText(json.dumps(self._last_history_preview,indent=2,ensure_ascii=False))
        details.exec()

    def _admin_password_prompt(self) -> str | None:
        if not is_initialized(self._workspace_path()):
            QMessageBox.warning(self,'Admin not initialized',
               'Open the Admin tab and configure an administrator password first.')
            return None
        value,ok=QInputDialog.getText(self,'Administrator confirmation',
                       'Administrator password:',QLineEdit.EchoMode.Password)
        return value if ok and value else None

    def _delete_selected_history(self, *_: Any) -> None:
        snapshot=self._selected_history_id()
        if snapshot is None or self._history_busy:
            QMessageBox.information(self,'Delete history','Select a history row first')
            return
        # Preview is retrieved immediately prior to deletion rather than relying
        # on a potentially stale GUI table row.
        self._history_busy=True
        self._history_task=self._start_background(preview_history_snapshot,
             self._history_delete_preview,self._history_error,self.db_path.text().strip(),snapshot)

    def _history_delete_preview(self, packet: Any) -> None:
        self._history_busy=False
        r=packet[1]
        if QMessageBox.warning(self,'Delete snapshot (backup required)',
               f"Delete ONLY snapshot #{r['id']} ({r['profile_id']}, {r['source_scope']})?\n"
               f"Rows: {r['row_count']}  SHA256: {r['csv_sha256'][:16]}…\n\n"
               'A SQLite backup is created before deletion. Original CSV files '
               'and simulation runs are never removed.',
               QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
               QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        password=self._admin_password_prompt()
        if password is None:
            return
        self._history_busy=True
        self._history_task=self._start_background(remove_history_snapshot,
            self._history_delete_done,self._history_error,self.db_path.text().strip(),
            int(r['id']),str(self._workspace_path()),password,r['csv_sha256'])

    def _history_delete_done(self, packet: Any) -> None:
        self._history_busy=False
        result=packet[1]
        self.history_info.setText(f"Deleted #{result['deleted_import_id']}. Backup: {result['backup']}")
        self._refresh_history()

    def _import_history_done(self, packet: Any) -> None:
        self._history_busy = False
        info = packet[1]
        self.history_info.setText(f"Import #{info['import_id']}: {info['rows']} rows "
                                  f"({'already saved' if info['already_imported'] else 'new snapshot'})")
        self._refresh_history()

    def _refresh_history(self, *_: Any) -> None:
        if self._history_busy:
            return
        self._history_busy = True
        self._history_task = self._start_background(browse_history,
               self._history_done,self._history_error,self.db_path.text().strip())

    def _history_done(self, packet: Any) -> None:
        self._history_busy = False
        rows = packet[1]['imports']
        self._selected_imports = rows
        self.history_model.replace(self.history_model.headers, [
           (str(r['id']),r['profile_id'],r['imported_at'],str(r['row_count']),
            r['source_path'],r['checksum']) for r in rows])
        for box in (self.history_a,self.history_b):
            box.blockSignals(True)
            box.clear()
            for r in rows:
                box.addItem(f"#{r['id']} {r['profile_id']} ({r['imported_at']})",r['id'])
            box.blockSignals(False)
        if len(rows)>1:
            self.history_a.setCurrentIndex(1)
        self.history_info.setText(f'{len(rows)} history snapshot(s)')
        pending=getattr(self,'_refresh_history_for_comparison',None)
        if pending:
            self._refresh_history_for_comparison=None
            ai=self.history_a.findData(pending[0]);bi=self.history_b.findData(pending[1])
            if ai>=0 and bi>=0:
                self.history_a.setCurrentIndex(ai);self.history_b.setCurrentIndex(bi)
                self._compare_history()

    def _browse_pdk_history(self, *_: Any) -> None:
        if self._history_busy:
            return
        self._history_busy=True
        self._history_task=self._start_background(browse_pdk_history,self._pdk_history_done,
            self._history_error,self.db_path.text().strip())

    def _pdk_history_done(self, packet: Any) -> None:
        self._history_busy=False
        rows=packet[1]['rows']
        columns=['model_key','node','platform','version','snapshots','last_import_utc']
        self.history_diff_model.replace(['Model','Node','Platform','PDK Version','Snapshots','Last import UTC'],
            [tuple(str(r.get(c) if r.get(c) is not None else '') for c in columns) for r in rows])
        self.history_info.setText(f'{len(rows)} distinct PDK revision(s) in the DB')

    def _check_db(self, *_: Any) -> None:
        if self._history_busy:
            return
        self._history_busy=True
        self._history_task=self._start_background(inspect_database,self._db_check_done,
            self._history_error,self.db_path.text().strip())

    def _db_check_done(self, packet: Any) -> None:
        self._history_busy=False
        data=packet[1]
        self.history_info.setText('DB: '+str(data))

    def _compare_history(self, *_: Any) -> None:
        a,b = self.history_a.currentData(),self.history_b.currentData()
        if not a or not b or a==b or self._history_busy:
            QMessageBox.information(self,'Version comparison','Select two different history snapshots')
            return
        self._history_busy = True
        self._history_task = self._start_background(detailed_version_comparison,self._history_comparison_done,
                         self._history_error,self.db_path.text().strip(),int(a),int(b),
                         self.version_item_filter.text().strip())

    def _history_comparison_done(self, packet: Any) -> None:
        self._history_busy = False
        result=packet[1]
        rows=result['rows']
        self._current_version_rows=rows
        cols=['model_key','cell','item','device','corner','statistic','temp','vop',
              'baseline_version','target_version','baseline','target','unit','gap',
              'symmetric_difference_pct','flag']
        headers=['Model','Cell','KPI','Device','Corner','Statistic','Temp','VOP',
                 'From PDK','To PDK','A','B','Unit','Gap','Sym diff %','Flag']
        self.history_diff_model.replace(headers,
                 [tuple(str(r[k]) if r.get(k) is not None else '' for k in cols) for r in rows])
        self.history_info.setText(f"{result['matching_count']} comparable rows, "
                f"showing {len(rows)}. Symmetric % is NOT a p-value or spec verdict.")

    def _export_version_diff(self, *_: Any) -> None:
        if not self._current_version_rows:
            QMessageBox.information(self,'No comparison','Compare two snapshots first')
            return
        filename, _ = QFileDialog.getSaveFileName(self,'Export version comparison',
            str(self._workspace_path()/'pdk_version_difference.csv'),'CSV (*.csv)')
        if filename:
            self._history_task=self._start_background(export_version_diff,
                self._version_export_done,self._history_error,filename,self._current_version_rows)

    def _version_export_done(self, packet: Any) -> None:
        self.history_info.setText(f"Exported {packet[1]} version difference rows")

    def _history_error(self, error: str) -> None:
        self._history_busy = False
        self.history_info.setText('History error: '+error)

    def _load_pdk_registry(self, *_: Any) -> None:
        if self.profile_path is None:
            return
        self.pdk_info.setText('Scanning .lib headers in background…')
        self._pdk_task = self._start_background(scan_pdk_registry,
             self._pdk_done,self._pdk_error,str(self.profile_path),
             str(self._workspace_path()),str(ROOT))

    def _pdk_done(self, packet: Any) -> None:
        if self.profile_path is None or packet[0][0] != str(self.profile_path):
            return
        rows = packet[1]['rows']
        self.pdk_model.replace(self.pdk_model.headers, rows)
        self.pdk_info.setText(f'{len(rows)} configured model library(ies)')

    def _pdk_error(self, error: str) -> None:
        self.pdk_info.setText('PDK scan error: '+error)

    def _invalidate_matrix_preview(self, *_: Any) -> None:
        self._matrix_run_ids = []
        self._matrix_config_sha256 = None
        if hasattr(self, 'matrix_summary'):
            self.matrix_summary.setText('Selection changed — Preview again before submitting')

    def _preview_matrix(self, *_: Any) -> None:
        if self.profile_path is None:
            QMessageBox.warning(self,'No profile','Select a Node profile first')
            return
        filters = {key: edit.text().strip() for key, edit in self.matrix_fields.items()}
        self._matrix_run_ids = []
        self.matrix_summary.setText('Preparing selection in background…')
        self._matrix_task = self._start_background(preview_job_matrix,self._matrix_done,
                self._matrix_error,str(self.profile_path),str(self._workspace_path()),
                str(ROOT),str(self.scope_box.currentData()),filters)

    def _matrix_done(self, packet: Any) -> None:
        info = packet[1]
        self._matrix_run_ids = list(info['run_ids'])
        self._matrix_config_sha256 = info['config_sha256']
        self.matrix_model.replace(self.matrix_model.headers,info['rows'])
        counts=info['cost']['counts']
        self.matrix_summary.setText(
            f"Selected {info['selected']}/{info['total']} | "
            f"Verified completed: {counts.get('VERIFIED_COMPLETED',0)} | "
            f"Reuse candidate: {counts.get('REUSE_CANDIDATE',0)} | "
            f"Build/submit check: {info['cost']['requires_build_or_submit']} | "
            f"MC upper bound: {info['cost']['upper_bound_mc_events']:,} events")

    def _matrix_error(self,error:str) -> None:
        self._matrix_run_ids = []
        self.matrix_summary.setText('Matrix error: '+error)

    def _run_matrix(self, *_: Any) -> None:
        if not self._matrix_run_ids:
            QMessageBox.information(self,'No selection','Preview and select jobs first')
            return
        import hashlib
        if self.profile_path is None or self._matrix_config_sha256 is None or (hashlib.sha256(
                self.profile_path.read_bytes()).hexdigest() != self._matrix_config_sha256):
            self._invalidate_matrix_preview()
            QMessageBox.warning(self,'Profile changed','YAML changed since preview; preview again.')
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.warning(self,'Busy','Another command is active')
            return
        result = QMessageBox.question(self,'Submit selected matrix',
                  f"Submit only the {len(self._matrix_run_ids)} selected jobs?\n"
                  'The normal summary/report can be generated after completion.')
        if result != QMessageBox.StandardButton.Yes:
            return
        self._matrix_task = self._start_background(save_selection_manifest,
            self._matrix_manifest_done,self._matrix_error,
            str(self._workspace_path()),self._matrix_run_ids)

    def _matrix_manifest_done(self, packet: Any) -> None:
        self._selected_run_list_file = packet[1]
        self._start_command('run-ids')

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
