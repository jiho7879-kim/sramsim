"""Plot tab: widgets and handlers mixed into MainWindow."""
from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)
from ..plot_data import build_plot_catalog, selected_series, overlay_corner_series, write_plot_csv
from ..plot_canvas import ComparisonPlot


class PlotTabMixin:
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
        for label,value in [('ALL + Grand median','all_grand_median'),
                   ('Device + Grand median','device_grand_median'),
                   ('Margin + Grand median','margin_grand_median'),
                   ('Special + Grand median','special_grand_median'),
                   ('Corner Spec + Grand median','corner_spec_grand_median'),
                   ('Corner Spec full temp + Grand median','corner_spec_full_temp_grand_median')]:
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

    def _plot_source(self) -> str:
        scope = self.plot_scope.currentData() or 'all'
        return str(self._results_dir()/scope/'kpi_results.csv')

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
