"""Shared styling, small widget factories and background-task helpers for the GUI."""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QRunnable, Qt, Signal, Slot
from PySide6.QtWidgets import QDoubleSpinBox, QFormLayout, QGroupBox, QLineEdit, QSpinBox

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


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
