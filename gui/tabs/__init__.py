"""Per-tab mixins that make up MainWindow."""
from __future__ import annotations

from .dashboard import DashboardTabMixin
from .config import ConfigurationTabMixin
from .jobs import JobsTabMixin
from .reports import ReportsTabMixin
from .plot import PlotTabMixin
from .history import HistoryTabMixin
from .matrix import MatrixTabMixin
from .pdk import PDKTabMixin
from .admin import AdminTabMixin

__all__ = ["DashboardTabMixin", "ConfigurationTabMixin", "JobsTabMixin", "ReportsTabMixin", "PlotTabMixin", "HistoryTabMixin", "MatrixTabMixin", "PDKTabMixin", "AdminTabMixin"]
