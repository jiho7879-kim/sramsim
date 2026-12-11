"""PDK tab: widgets and handlers mixed into MainWindow."""
from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QAbstractItemView,
    QTableView, QVBoxLayout, QWidget,
)
from ..widgets import ROOT, _TableDataModel
from ..background_io import scan_pdk_registry, pdk_model_lineage


class PDKTabMixin:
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
