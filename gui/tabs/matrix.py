"""Matrix tab: widgets and handlers mixed into MainWindow."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import (
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QGridLayout,
    QTableView, QVBoxLayout, QWidget,
)
from ..widgets import ROOT, _line, _TableDataModel
from ..background_io import preview_job_matrix, save_selection_manifest


class MatrixTabMixin:
    def _create_matrix_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        intro = QLabel("Simulation Matrix — filter exact planned jobs before submission. "
                       "Empty filter = ALL. Temp in °C, VOP in V. Scope comes from Jobs & Execution.")
        intro.setObjectName('muted'); intro.setWordWrap(True)
        layout.addWidget(intro)
        self.matrix_fields = {}
        formgroup = QGroupBox('Select subset of operating points / models')
        grid = QGridLayout(formgroup)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        for idx, (field, label, example) in enumerate((
                ('model_key','Model keys','AA, BB'),('cell','Cells','HD, HC'),
                ('corner','Corners','TT, SSG'),('deck','Decks','tr, snmr_iread'),
                ('variation','Variation','global, local, grand, fixed'),
                ('temp','Temperature (°C)','-40, 25'),('vop','VOP (V)','0.675, 0.75'))):
            edit = _line(placeholder=example+'  (blank = ALL)')
            edit.setMinimumWidth(145)
            edit.textChanged.connect(self._invalidate_matrix_preview)
            self.matrix_fields[field] = edit
            r,c = divmod(idx,2)
            grid.addWidget(QLabel(label),r,c*2)
            grid.addWidget(edit,r,c*2+1)
        help_text=QLabel('Comma-separated exact values. Blank fields include all planned jobs. '
                          'Use Preview before Run; existing/eligible jobs are not submitted twice.')
        help_text.setObjectName('muted');help_text.setWordWrap(True)
        grid.addWidget(help_text,4,0,1,4)
        layout.addWidget(formgroup)
        line = QHBoxLayout()
        b = QPushButton('Preview selected jobs')
        b.clicked.connect(self._preview_matrix)
        line.addWidget(b)
        b = QPushButton('Run selected matrix')
        b.setObjectName('primary')
        b.clicked.connect(self._run_matrix)
        line.addWidget(b)
        line.addStretch()
        self.matrix_summary = QLabel('No selection preview')
        line.addWidget(self.matrix_summary)
        layout.addLayout(line)
        self.matrix_table = QTableView()
        self.matrix_model = _TableDataModel(['Run ID','Model','Cell','Deck','Corner',
                                            'Variation','Temp °C','VOP V','Purpose','Preview status'],self)
        self.matrix_table.setModel(self.matrix_model)
        self.matrix_table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.matrix_table,1)
        self.pages.addTab(tab,'Simulation Matrix')

    def _invalidate_matrix_preview(self, *_: Any) -> None:
        self._matrix_run_ids = []
        self._matrix_config_sha256 = None
        if hasattr(self, 'matrix_summary'):
            self.matrix_summary.setText('Selection changed — Preview again before submitting')

    def _preview_matrix(self, *_: Any) -> None:
        if self.profile_path is None:
            QMessageBox.warning(self,'No profile','Select a Node profile first')
            return
        filters = {key: edit.text().strip() for key, edit in self.matrix_fields.items()}
        self._matrix_run_ids = []
        self.matrix_summary.setText('Preparing selection in background…')
        self._matrix_task = self._start_background(preview_job_matrix,self._matrix_done,
                self._matrix_error,str(self.profile_path),str(self._workspace_path()),
                str(ROOT),str(self.scope_box.currentData()),filters)

    def _matrix_done(self, packet: Any) -> None:
        info = packet[1]
        self._matrix_run_ids = list(info['run_ids'])
        self._matrix_config_sha256 = info['config_sha256']
        self.matrix_model.replace(self.matrix_model.headers,info['rows'])
        counts=info['cost']['counts']
        self.matrix_summary.setText(
            f"Selected {info['selected']}/{info['total']} | "
            f"Verified completed: {counts.get('VERIFIED_COMPLETED',0)} | "
            f"Reuse candidate: {counts.get('REUSE_CANDIDATE',0)} | "
            f"Build/submit check: {info['cost']['requires_build_or_submit']} | "
            f"MC upper bound: {info['cost']['upper_bound_mc_events']:,} events")

    def _matrix_error(self,error:str) -> None:
        self._matrix_run_ids = []
        self.matrix_summary.setText('Matrix error: '+error)

    def _run_matrix(self, *_: Any) -> None:
        if not self._matrix_run_ids:
            QMessageBox.information(self,'No selection','Preview and select jobs first')
            return
        import hashlib
        if self.profile_path is None or self._matrix_config_sha256 is None or (hashlib.sha256(
                self.profile_path.read_bytes()).hexdigest() != self._matrix_config_sha256):
            self._invalidate_matrix_preview()
            QMessageBox.warning(self,'Profile changed','YAML changed since preview; preview again.')
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.warning(self,'Busy','Another command is active')
            return
        result = QMessageBox.question(self,'Submit selected matrix',
                  f"Submit only the {len(self._matrix_run_ids)} selected jobs?\n"
                  'The normal summary/report can be generated after completion.')
        if result != QMessageBox.StandardButton.Yes:
            return
        self._matrix_task = self._start_background(save_selection_manifest,
            self._matrix_manifest_done,self._matrix_error,
            str(self._workspace_path()),self._matrix_run_ids)

    def _matrix_manifest_done(self, packet: Any) -> None:
        self._selected_run_list_file = packet[1]
        self._start_command('run-ids')
