"""Configuration tab: widgets and handlers mixed into MainWindow."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml
from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDoubleSpinBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QTabWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)
from ..widgets import ROOT, _group, _line, _number, _delta_spin, _csv_list
from sram_comparison.config import DEFAULTS, load_config
from ..background_io import save_yaml_profile, update_model_mapping


class ConfigurationTabMixin:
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
