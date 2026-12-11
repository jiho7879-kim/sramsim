"""Backward-compatible report API.

The implementation lives in :mod:`sram_comparison.report_writer`.
Keeping this module thin avoids circular-import problems when older user code
still imports ``sram_comparison.reporter`` directly.
"""
from __future__ import annotations

from .report_writer import (
    RATIO_ITEMS,
    SKEW_ITEMS,
    display_scale,
    display_value,
    write_dependency_reports,
    write_kpi_csv,
    write_special_report,
)

__all__ = [
    "RATIO_ITEMS",
    "SKEW_ITEMS",
    "display_scale",
    "display_value",
    "write_dependency_reports",
    "write_kpi_csv",
    "write_special_report",
]
