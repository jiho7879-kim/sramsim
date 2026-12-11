from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Job:
    run_id: str
    model_key: str
    model_name: str
    spice_lib: str
    cell: str
    deck: str
    purpose: str
    corner: str
    variation: str
    temp: float
    vop: float
    mc_enabled: bool
    mc_events: int
    seed: int
    cell_cfg: dict[str, Any]
    pdk_node: str = ""
    pdk_platform: str = ""
    pdk_version: str = ""
    pdk_full_version: str = ""
    pdk_status: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def is_mc(self) -> bool:
        return self.mc_enabled


@dataclass
class ParsedRun:
    job: Job
    measures: dict[str, list[float]]
    statistics: dict[str, dict[str, float]]
    source_files: list[str]
    status: str = "PASS"
    error: str = ""


@dataclass
class KPIRecord:
    model_key: str
    model_name: str
    cell: str
    item: str
    device: str
    category: str
    statistic: str
    corner: str
    temp: float
    vop: float
    value_si: float
    unit_si: str
    source_measure: str
    purpose: str
    pdk_node: str = ""
    pdk_platform: str = ""
    pdk_version: str = ""
    pdk_full_version: str = ""
    pdk_status: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
