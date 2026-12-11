from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence


REGISTRY_VERSION = "2026.11.26-v2"
DEVICE_ORDER = ("PU", "PG", "PD")



CATEGORY_DEVICE_DC = "Device DC"
CATEGORY_DEVICE_VARIATION = "Device Variation"
CATEGORY_LEAKAGE = "Leakage Current"
CATEGORY_CELL_CURRENT = "Cell Current"
CATEGORY_CELL_CURRENT_VARIATION = "Cell Current Variation"
CATEGORY_STANDBY = "Standby Current"
CATEGORY_RETENTION = "Retention Current"
CATEGORY_MARGIN = "Cell Margin"
CATEGORY_MISMATCH = "Mismatch"

@dataclass(frozen=True)
class ItemDefinition:
    item: str
    unit_si: str
    display_scale: float
    display_unit: str
    gap_type: str = "B/A"
    device_scope: str = "CELL"  # CELL or DEVICE
    pending_measure: bool = False


@dataclass(frozen=True)
class CategoryDefinition:
    category: str
    items: tuple[str, ...]
    statistics: tuple[str, ...]
    device_scope: str = "CELL"  # CELL or DEVICE


# PrimeSim source-measure registry.  This is the single source used by the
# calculator, parse diagnostics, and pre-check reporting.
TR_DEVICE_MEASURES: dict[str, dict[str, str]] = {
    "Vtsat": {"PU": "vtsat1_pu", "PG": "vtsat1_pg", "PD": "vtsat1_pd"},
    "Vtlin": {"PU": "vtlin1_pu", "PG": "vtlin1_pg", "PD": "vtlin1_pd"},
    "Idsat": {"PU": "idsat_pu", "PG": "idsat_pg", "PD": "idsat_pd"},
    "Idlin": {"PU": "idlin_pu", "PG": "idlin_pg", "PD": "idlin_pd"},
}

TR_LEAKAGE_MEASURES: dict[str, dict[str, str]] = {
    "Idoff": {"PU": "idoff_pu", "PG": "idoff_pg", "PD": "idoff_pd"},
    "Isoff": {"PU": "isoff_pu", "PG": "isoff_pg", "PD": "isoff_pd"},
    "Iboff": {"PU": "iboff_pu", "PG": "iboff_pg", "PD": "iboff_pd"},
    "Igoff": {"PU": "igoff_pu", "PG": "igoff_pg", "PD": "igoff_pd"},
    "Igon":  {"PU": "igon_pu",  "PG": "igon_pg",  "PD": "igon_pd"},
}

MISMATCH_MEASURES: dict[str, dict[str, str]] = {
    "Vtmm_sat": {"PU": "sdt_pu", "PG": "sdt_pg", "PD": "sdt_pd"},
    "Vtmm_lin": {"PU": "sdtlin_pu", "PG": "sdtlin_pg", "PD": "sdtlin_pd"},
    "Abeta_sat": {"PU": "ratio_idsat_pu", "PG": "ratio_idsat_pg", "PD": "ratio_idsat_pd"},
    "Abeta_lin": {"PU": "ratio_idlin_pu", "PG": "ratio_idlin_pg", "PD": "ratio_idlin_pd"},
}

STANDBY_MEASURES: dict[str, str] = {
    "Istby": "isb",
    "Idda": "idda",
    "Issa": "issa",
    "Ibl": "ibitline",
    "Iwl": "iwordline",
    "Inw": "inwell",
    "Ipw": "ipwell",
}

RETENTION_MEASURES: dict[str, str] = {
    "Iret": "retention",
    "Idda": "idda",
    "Issa": "issa",
    "Iwl": "iwordline",
    "Inw": "inwell",
    "Ipw": "ipwell",
}

CELL_MEASURES: dict[str, str] = {
    "Iread": "snmr_iread_mot",
    "SNMR": "snmr_diagonal",
    "BWRM": "bwrm_min",
    "Iwrite": "iwrite_min",
}


ITEMS: dict[str, ItemDefinition] = {
    # Voltage / margin / mismatch voltage
    "Vtsat": ItemDefinition("Vtsat", "V", 1e3, "mV", "B-A", "DEVICE"),
    "Vtlin": ItemDefinition("Vtlin", "V", 1e3, "mV", "B-A", "DEVICE"),
    "DIBL": ItemDefinition("DIBL", "", 1.0, "TBD", "B-A", "DEVICE", True),
    "Ssat": ItemDefinition("Ssat", "", 1.0, "TBD", "B-A", "DEVICE", True),
    "Vtmm_sat": ItemDefinition("Vtmm_sat", "V", 1e3, "mV", "B-A", "DEVICE"),
    "Vtmm_lin": ItemDefinition("Vtmm_lin", "V", 1e3, "mV", "B-A", "DEVICE"),
    "SNMR": ItemDefinition("SNMR", "V", 1e3, "mV", "B-A"),
    "BWRM": ItemDefinition("BWRM", "V", 1e3, "mV", "B-A"),

    # Device / cell current
    "Idsat": ItemDefinition("Idsat", "A", 1e6, "uA", "B/A", "DEVICE"),
    "Idlin": ItemDefinition("Idlin", "A", 1e6, "uA", "B/A", "DEVICE"),
    "Igon": ItemDefinition("Igon", "A", 1e12, "pA", "B/A", "DEVICE"),
    "Idoff": ItemDefinition("Idoff", "A", 1e12, "pA", "B/A", "DEVICE"),
    "Isoff": ItemDefinition("Isoff", "A", 1e12, "pA", "B/A", "DEVICE"),
    "Igoff": ItemDefinition("Igoff", "A", 1e12, "pA", "B/A", "DEVICE"),
    "Iboff": ItemDefinition("Iboff", "A", 1e12, "pA", "B/A", "DEVICE"),
    "Iread": ItemDefinition("Iread", "A", 1e6, "uA"),
    "Iwrite": ItemDefinition("Iwrite", "A", 1e6, "uA"),

    # Standby / retention components are intentionally pA display KPIs.
    "Istby": ItemDefinition("Istby", "A", 1e12, "pA"),
    "Idda": ItemDefinition("Idda", "A", 1e12, "pA"),
    "Issa": ItemDefinition("Issa", "A", 1e12, "pA"),
    "Ibl": ItemDefinition("Ibl", "A", 1e12, "pA"),
    "Iwl": ItemDefinition("Iwl", "A", 1e12, "pA"),
    "Inw": ItemDefinition("Inw", "A", 1e12, "pA"),
    "Ipw": ItemDefinition("Ipw", "A", 1e12, "pA"),
    "Iret": ItemDefinition("Iret", "A", 1e12, "pA"),
    "Isb": ItemDefinition("Isb", "A", 1e12, "pA"),
    "Retention": ItemDefinition("Retention", "A", 1e12, "pA"),

    # Ratio mismatch
    "Abeta_sat": ItemDefinition("Abeta_sat", "ratio", 1.0, "ratio", "B/A", "DEVICE"),
    "Abeta_lin": ItemDefinition("Abeta_lin", "ratio", 1.0, "ratio", "B/A", "DEVICE"),

    # Derived / special report items
    "Iread_Center": ItemDefinition("Iread_Center", "A", 1e6, "uA"),
    "Iread_LocalSigma": ItemDefinition("Iread_LocalSigma", "A", 1e6, "uA"),
    "Iread_Worst": ItemDefinition("Iread_Worst", "A", 1e6, "uA"),
    "Iread_Fixed": ItemDefinition("Iread_Fixed", "A", 1e6, "uA"),
    "Iread_Sigma": ItemDefinition("Iread_Sigma", "A", 1e6, "uA"),
    "Iread_Minus3Sigma": ItemDefinition("Iread_Minus3Sigma", "A", 1e6, "uA"),
    "Iread_Minus6Sigma": ItemDefinition("Iread_Minus6Sigma", "A", 1e6, "uA"),
    "Leakage_Worst": ItemDefinition("Leakage_Worst", "A", 1e12, "pA"),
    "CV_I_6Sigma": ItemDefinition("CV_I_6Sigma", "ps", 1.0, "ps"),
}


CORNER_SPEC_GROUPS: tuple[CategoryDefinition, ...] = (
    CategoryDefinition(CATEGORY_DEVICE_DC, ("Vtsat", "Vtlin", "Idsat", "Idlin", "DIBL", "Ssat"), ("Fixed",), "DEVICE"),
    CategoryDefinition(CATEGORY_DEVICE_VARIATION, ("Vtsat", "Vtlin", "Idsat", "Idlin"),
                       ("Global 1sigma", "Local 1sigma", "Grand 1sigma"), "DEVICE"),
    CategoryDefinition(CATEGORY_LEAKAGE, ("Igon", "Idoff", "Isoff", "Igoff", "Iboff"), ("Fixed",), "DEVICE"),
    CategoryDefinition(CATEGORY_CELL_CURRENT, ("Iread", "Iwrite"), ("Fixed",), "CELL"),
    CategoryDefinition(CATEGORY_CELL_CURRENT_VARIATION, ("Iread",),
                       ("Global 1sigma", "Local 1sigma", "Grand 1sigma"), "CELL"),
    CategoryDefinition(CATEGORY_STANDBY, ("Istby", "Idda", "Issa", "Ibl", "Iwl", "Inw", "Ipw"), ("Fixed",), "CELL"),
    CategoryDefinition(CATEGORY_RETENTION, ("Iret", "Idda", "Issa", "Iwl", "Inw", "Ipw"), ("Fixed",), "CELL"),
    CategoryDefinition(CATEGORY_MARGIN, ("SNMR", "BWRM"), ("Grand Mean", "Grand 1sigma"), "CELL"),
    CategoryDefinition(CATEGORY_MISMATCH, ("Vtmm_sat", "Vtmm_lin", "Abeta_sat", "Abeta_lin"), ("Grand 1sigma",), "DEVICE"),
)


def item_definition(item: str) -> ItemDefinition | None:
    return ITEMS.get(item)


def display_scale(item: str) -> tuple[float, str]:
    spec = ITEMS.get(item)
    if spec is not None:
        return spec.display_scale, spec.display_unit
    return 1.0, "SI"


def gap_type(item: str) -> str:
    spec = ITEMS.get(item)
    return spec.gap_type if spec is not None else "B/A"


def is_pending_item(item: str) -> bool:
    spec = ITEMS.get(item)
    return bool(spec and spec.pending_measure)


def corner_spec_categories() -> list[tuple[str, list[str]]]:
    return [(g.category, list(g.items)) for g in CORNER_SPEC_GROUPS]


def corner_spec_statistics(category: str) -> list[str]:
    for group in CORNER_SPEC_GROUPS:
        if group.category == category:
            return list(group.statistics)
    return ["Fixed"]


def corner_spec_devices(category: str) -> list[str]:
    for group in CORNER_SPEC_GROUPS:
        if group.category == category:
            return list(DEVICE_ORDER) if group.device_scope == "DEVICE" else ["CELL"]
    return ["CELL"]


def pending_items() -> list[str]:
    return sorted(item for item, spec in ITEMS.items() if spec.pending_measure)


def all_registry_items() -> list[str]:
    seen: list[str] = []
    for group in CORNER_SPEC_GROUPS:
        for item in group.items:
            if item not in seen:
                seen.append(item)
    return seen
