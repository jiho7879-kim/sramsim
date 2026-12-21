"""File layout inside results/<profile>/<mode>/ (v1.2.8).

kpi_results.csv stays at the top of the mode folder (History import source).
Everything else is grouped by purpose:

* reports/      comparison tables for review
* review/       automatic model-gap ranking and trend alerts
* diagnostics/  run plan, parse index, precheck, parse diagnostics
"""
from __future__ import annotations

from pathlib import Path

OUTPUT_FILES: dict[str, str] = {
    "kpi_results": "kpi_results.csv",
    "temperature_report": "reports/dependency_temperature.csv",
    "vdd_report": "reports/dependency_vdd.csv",
    "special_report": "reports/special_points.csv",
    "kpi_summary_report": "reports/kpi_summary.csv",
    "corner_spec_report": "reports/corner_spec_wide.csv",
    "corner_spec_long": "reports/corner_spec_long.csv",
    "grand_median_skew": "reports/grand_median_skew.csv",
    "model_difference_ranking": "review/model_gap_ranking.csv",
    "dependency_trend_alerts": "review/trend_alerts.csv",
    "run_plan": "diagnostics/run_plan.csv",
    "raw_results_index": "diagnostics/parse_index.csv",
    "precheck_report": "diagnostics/precheck.csv",
    "precheck_summary": "diagnostics/precheck_summary.txt",
    "parse_diagnostics": "diagnostics/parse_diagnostics.csv",
}


def output_path(mode_dir: Path, key: str) -> Path:
    return Path(mode_dir) / OUTPUT_FILES[key]
