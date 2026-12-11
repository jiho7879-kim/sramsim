"""Dashboard tab: widgets and handlers mixed into MainWindow."""
from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableView,
    QVBoxLayout, QWidget,
)
from ..widgets import ROOT, _TableDataModel
from ..background_io import dashboard_snapshot, export_dashboard


class DashboardTabMixin:
    def _create_dashboard_tab(self) -> None:
        tab=QWidget()
        layout=QVBoxLayout(tab)
        heading=QHBoxLayout()
        label=QLabel('Dashboard  /  observed results only')
        label.setObjectName('sectionTitle')
        heading.addWidget(label,1)
        refresh=QPushButton('Refresh dashboard')
        refresh.clicked.connect(self._refresh_dashboard)
        heading.addWidget(refresh)
        export=QPushButton('Export snapshot JSON')
        export.clicked.connect(self._export_dashboard)
        heading.addWidget(export)
        layout.addLayout(heading)
        self.dashboard_status=QLabel('Select Node YAML and refresh. No PrimeSim jobs are started.')
        self.dashboard_status.setObjectName('muted')
        self.dashboard_status.setWordWrap(True)
        layout.addWidget(self.dashboard_status)
        self.dashboard_jobs=QLabel('Jobs: no status loaded')
        self.dashboard_jobs.setWordWrap(True)
        layout.addWidget(self.dashboard_jobs)
        self.dashboard_kpis=QLabel('KPIs: no report loaded')
        self.dashboard_kpis.setWordWrap(True)
        layout.addWidget(self.dashboard_kpis)
        layout.addWidget(QLabel('Largest paired Model differences (review candidates, not specification failures)'))
        self.dashboard_table=QTableView()
        self.dashboard_model=_TableDataModel(['Cell','KPI','Corner','Temp','VOP',
            'A','B','Unit','Gap','Gap Type','Symmetric Diff %','Flag'],self)
        self.dashboard_table.setModel(self.dashboard_model)
        self.dashboard_table.setAlternatingRowColors(True)
        self.dashboard_table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.dashboard_table,1)
        self.pages.addTab(tab,'Dashboard')

    def _refresh_dashboard(self, *_: Any) -> None:
        if self.profile_path is None or self._dashboard_busy:
            return
        self._dashboard_busy=True
        self.dashboard_status.setText('Reading observed job status and KPI results in background…')
        self._dashboard_task=self._start_background(dashboard_snapshot,
            self._dashboard_done,self._dashboard_error,str(self.profile_path),
            str(self._workspace_path()),str(ROOT),str(self.scope_box.currentData() or 'all'))

    def _dashboard_done(self, packet: Any) -> None:
        self._dashboard_busy=False
        if self.profile_path is None or packet[0][0]!=str(self.profile_path):
            return
        value=packet[1]
        self._dashboard_last=value
        jobs=value['jobs']; kpi=value['kpi']
        self.dashboard_status.setText(f"{value['profile_id']} / {value['scope']}  |  "
              f"{kpi['message']}  |  {kpi.get('warning','')}")
        self.dashboard_jobs.setText('Jobs (planned): '+str(jobs['total'])+' | '
             +', '.join(f'{k}: {n}' for k,n in sorted(jobs['counts'].items())))
        self.dashboard_kpis.setText(f"KPI rows: {kpi['rows']} | finite: {kpi['valid_rows']} | "
             f"invalid: {kpi['invalid_rows']} | matching A/B observations: {kpi['compared']} "
             f"{'(first rows only)' if kpi['truncated'] else ''}")
        cols=['cell','item','corner','temp','vop','baseline','target','unit','gap',
              'gap_type','symmetric_difference_pct','flag']
        self.dashboard_model.replace(self.dashboard_model.headers,
              [tuple(str(row[k]) if row.get(k) is not None else '' for k in cols)
                for row in kpi['ranked']])

    def _dashboard_error(self, error: str) -> None:
        self._dashboard_busy=False
        self.dashboard_status.setText('Dashboard error: '+error)

    def _export_dashboard(self, *_: Any) -> None:
        if self._dashboard_last is None:
            QMessageBox.information(self,'No dashboard','Refresh dashboard first')
            return
        filename,_=QFileDialog.getSaveFileName(self,'Save dashboard summary',
            str(self._workspace_path()/'dashboard_summary.json'),'JSON (*.json)')
        if filename:
            self._dashboard_task=self._start_background(export_dashboard,
                self._dashboard_exported,self._dashboard_error,filename,self._dashboard_last)

    def _dashboard_exported(self, packet: Any) -> None:
        self.dashboard_status.setText('Saved dashboard summary: '+packet[1])
