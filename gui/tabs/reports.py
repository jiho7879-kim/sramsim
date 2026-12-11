"""Reports tab: widgets and handlers mixed into MainWindow."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableView,
    QVBoxLayout, QWidget,
)
from ..widgets import ROOT, _TableDataModel
from ..background_io import find_reports, preview_csv


class ReportsTabMixin:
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
