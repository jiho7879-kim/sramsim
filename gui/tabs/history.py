"""History tab: widgets and handlers mixed into MainWindow."""
from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QDialog, QDialogButtonBox, QInputDialog, QAbstractItemView, QTableView,
    QVBoxLayout, QWidget,
)
from ..widgets import _line, _TableDataModel
from ..background_io import (
    browse_history, browse_pdk_history, inspect_database, detailed_version_comparison,
    export_version_diff, find_kpi_import_sources, import_many_sources,
    preview_history_snapshot, remove_history_snapshot,
)
from sram_comparison.admin_security import is_initialized


class HistoryTabMixin:
    def _create_history_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        notice = QLabel("SQLite snapshots are optional. Shared DB files require verified cross-host file locking. "
                        "Rollback journal (not WAL) is used; imports are explicit and never block PrimeSim.")
        notice.setWordWrap(True)
        notice.setObjectName("muted")
        layout.addWidget(notice)
        row = QHBoxLayout()
        row.addWidget(QLabel("Database"))
        self.db_path = _line(self._workspace_path() / "sram_comparison_history.sqlite3")
        row.addWidget(self.db_path, 1)
        for name, callback in (("Browse", self._browse_db),
                               ("Import existing KPI…", self._import_current_history),
                               ("Parse existing runs", self._parse_existing_runs),
                               ("Refresh history", self._refresh_history),
                               ("PDK versions", self._browse_pdk_history),
                               ("Check DB", self._check_db)):
            b = QPushButton(name)
            b.clicked.connect(callback)
            row.addWidget(b)
        layout.addLayout(row)
        self.history_info = QLabel("No database loaded")
        layout.addWidget(self.history_info)
        self.history_table = QTableView()
        self.history_model = _TableDataModel(["ID", "Profile", "Imported (UTC)", "Rows", "CSV", "SHA256"], self)
        self.history_table.setModel(self.history_model)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.history_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.history_table, 1)
        history_actions = QHBoxLayout()
        b = QPushButton('Preview selected snapshot')
        b.clicked.connect(self._preview_selected_history)
        history_actions.addWidget(b)
        b = QPushButton('Delete selected snapshot (Admin)')
        b.setObjectName('danger')
        b.clicked.connect(self._delete_selected_history)
        history_actions.addWidget(b)
        history_actions.addStretch(1)
        layout.addLayout(history_actions)
        comparison = QHBoxLayout()
        comparison.addWidget(QLabel("Historical comparison"))
        self.history_a = QComboBox()
        self.history_b = QComboBox()
        comparison.addWidget(self.history_a, 1)
        comparison.addWidget(QLabel("vs"))
        comparison.addWidget(self.history_b, 1)
        self.version_item_filter = _line(placeholder='KPI (blank = all)')
        comparison.addWidget(self.version_item_filter)
        b = QPushButton("Compare versions")
        b.clicked.connect(self._compare_history)
        comparison.addWidget(b)
        export_button = QPushButton("Export diff CSV")
        export_button.clicked.connect(self._export_version_diff)
        comparison.addWidget(export_button)
        self._current_version_rows = []
        layout.addLayout(comparison)
        self.history_diff = QTableView()
        self.history_diff_model = _TableDataModel(["Model", "Cell", "Item", "Device", "Corner", "Stat", "Temp", "VOP", "Baseline", "Target", "Delta", "Ratio"], self)
        self.history_diff.setModel(self.history_diff_model)
        layout.addWidget(self.history_diff, 1)
        self.pages.addTab(tab, "History / DB")

    def _browse_db(self, *_: Any) -> None:
        filename, _ = QFileDialog.getSaveFileName(self,'Select SQLite history DB',
                  self.db_path.text(), 'SQLite database (*.sqlite3 *.db)')
        if filename:
            self.db_path.setText(filename)
            self._refresh_history()

    def _parse_existing_runs(self, *_: Any) -> None:
        if self.profile_path is None:
            QMessageBox.warning(self,'Select profile','Select a Node YAML profile first')
            return
        QMessageBox.information(self,'Parse existing runs',
            'This runs the existing Parse + Report CLI workflow for the selected scope.\n'
            'It reads existing run results and does NOT submit any PrimeSim jobs.\n'
            'After completion, choose Import existing KPI to add the resulting CSV to SQLite.')
        self._start_command('parse-report')

    def _import_current_history(self, *_: Any) -> None:
        """List every existing canonical mode/profile CSV; never require a Run."""
        if self._history_busy:
            return
        self._history_busy = True
        self.history_info.setText('Finding existing KPI CSVs in background…')
        self._history_task = self._start_background(
            find_kpi_import_sources,self._choose_import_sources,self._history_error,
            str(self._workspace_path()))

    def _choose_import_sources(self, packet: Any) -> None:
        self._history_busy=False
        sources=packet[1]['sources']
        if not sources:
            QMessageBox.information(self,'Existing results not found',
              'No kpi_results.csv under results/<profile>/<mode>/ (or the legacy results/<profile>/ and results/<profile>/modes/<mode>/).\n\n'
              'For older run directories with only .md0/.mt0 results, choose '
              'Jobs & Execution → Parse + Report (without running PrimeSim) first.')
            return
        dialog=QDialog(self)
        dialog.setWindowTitle('Choose existing KPI files for SQLite import')
        dialog.resize(900,480)
        vert=QVBoxLayout(dialog)
        note=QLabel('Select one or more CSVs. This imports existing results only; it never submits PrimeSim. '
                    'The current YAML is not assumed to describe other profiles.')
        note.setWordWrap(True);vert.addWidget(note)
        table=QTableView()
        model=_TableDataModel(['Profile','Mode','Size (KB)','Valid','CSV path'],dialog)
        model.replace(model.headers,[
            (r['profile_id'],r['scope'],str(round(r['bytes']/1024,1)),
             'Yes' if r['valid'] else 'No',r['path']) for r in sources])
        table.setModel(model)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        table.horizontalHeader().setSectionResizeMode(4,QHeaderView.ResizeMode.Stretch)
        vert.addWidget(table)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|
                                 QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
        vert.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            return
        indices=sorted({idx.row() for idx in table.selectionModel().selectedRows()})
        paths=[sources[i]['path'] for i in indices if sources[i]['valid']]
        if not paths:
            QMessageBox.warning(self,'Nothing selected','Select one or more valid KPI CSV rows')
            return
        answer=QMessageBox.question(self,'Import existing results',
               f'Import {len(paths)} selected CSV file(s) into SQLite?\n\n'
               'Shared databases require verified cross-host filesystem locks.\n'
               'Source CSVs will not be changed.')
        if answer!=QMessageBox.StandardButton.Yes:
            return
        self._history_busy=True
        self.history_info.setText(f'Importing {len(paths)} existing KPI file(s)…')
        self._history_task=self._start_background(import_many_sources,
           self._import_batch_done,self._history_error,str(self._workspace_path()),
           paths,self.db_path.text().strip(),str(self.profile_path or ''),
           str(self.raw.get('profile',{}).get('id') or (self.profile_path.stem if self.profile_path else '')))

    def _import_batch_done(self, packet: Any) -> None:
        self._history_busy=False
        rows=packet[1]['results']
        created=sum(not row['already_imported'] for row in rows)
        self.history_info.setText(f'Imported {created} new snapshot(s), '
                                  f'{len(rows)-created} already saved; {len(rows)} source(s).')
        self._refresh_history()

    def _selected_history_id(self) -> int | None:
        selected=self.history_table.selectionModel().selectedRows()
        if not selected:
            return None
        return int(self.history_model.rows[selected[0].row()][0])

    def _preview_selected_history(self, *_: Any) -> None:
        snapshot=self._selected_history_id()
        if snapshot is None or self._history_busy:
            QMessageBox.information(self,'Preview snapshot','Select a history row first')
            return
        self._history_busy=True
        self._history_task=self._start_background(preview_history_snapshot,
            self._history_preview_done,self._history_error,
            self.db_path.text().strip(),snapshot)

    def _history_preview_done(self, packet: Any) -> None:
        self._history_busy=False
        import json
        self._last_history_preview=packet[1]
        details=QMessageBox(self)
        details.setWindowTitle('SQLite snapshot preview (read-only)')
        details.setText(f"Snapshot #{self._last_history_preview['id']}  |  "
              f"{self._last_history_preview['profile_id']} / "
              f"{self._last_history_preview['source_scope']}  |  "
              f"{self._last_history_preview['row_count']} KPI rows")
        details.setDetailedText(json.dumps(self._last_history_preview,indent=2,ensure_ascii=False))
        details.exec()

    def _admin_password_prompt(self) -> str | None:
        if not is_initialized(self._workspace_path()):
            QMessageBox.warning(self,'Admin not initialized',
               'Open the Admin tab and configure an administrator password first.')
            return None
        value,ok=QInputDialog.getText(self,'Administrator confirmation',
                       'Administrator password:',QLineEdit.EchoMode.Password)
        return value if ok and value else None

    def _delete_selected_history(self, *_: Any) -> None:
        snapshot=self._selected_history_id()
        if snapshot is None or self._history_busy:
            QMessageBox.information(self,'Delete history','Select a history row first')
            return
        # Preview is retrieved immediately prior to deletion rather than relying
        # on a potentially stale GUI table row.
        self._history_busy=True
        self._history_task=self._start_background(preview_history_snapshot,
             self._history_delete_preview,self._history_error,self.db_path.text().strip(),snapshot)

    def _history_delete_preview(self, packet: Any) -> None:
        self._history_busy=False
        r=packet[1]
        if QMessageBox.warning(self,'Delete snapshot (backup required)',
               f"Delete ONLY snapshot #{r['id']} ({r['profile_id']}, {r['source_scope']})?\n"
               f"Rows: {r['row_count']}  SHA256: {r['csv_sha256'][:16]}…\n\n"
               'A SQLite backup is created before deletion. Original CSV files '
               'and simulation runs are never removed.',
               QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
               QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        password=self._admin_password_prompt()
        if password is None:
            return
        self._history_busy=True
        self._history_task=self._start_background(remove_history_snapshot,
            self._history_delete_done,self._history_error,self.db_path.text().strip(),
            int(r['id']),str(self._workspace_path()),password,r['csv_sha256'])

    def _history_delete_done(self, packet: Any) -> None:
        self._history_busy=False
        result=packet[1]
        self.history_info.setText(f"Deleted #{result['deleted_import_id']}. Backup: {result['backup']}")
        self._refresh_history()

    def _import_history_done(self, packet: Any) -> None:
        self._history_busy = False
        info = packet[1]
        self.history_info.setText(f"Import #{info['import_id']}: {info['rows']} rows "
                                  f"({'already saved' if info['already_imported'] else 'new snapshot'})")
        self._refresh_history()

    def _refresh_history(self, *_: Any) -> None:
        if self._history_busy:
            return
        self._history_busy = True
        self._history_task = self._start_background(browse_history,
               self._history_done,self._history_error,self.db_path.text().strip())

    def _history_done(self, packet: Any) -> None:
        self._history_busy = False
        rows = packet[1]['imports']
        self._selected_imports = rows
        self.history_model.replace(self.history_model.headers, [
           (str(r['id']),r['profile_id'],r['imported_at'],str(r['row_count']),
            r['source_path'],r['checksum']) for r in rows])
        for box in (self.history_a,self.history_b):
            box.blockSignals(True)
            box.clear()
            for r in rows:
                box.addItem(f"#{r['id']} {r['profile_id']} ({r['imported_at']})",r['id'])
            box.blockSignals(False)
        if len(rows)>1:
            self.history_a.setCurrentIndex(1)
        self.history_info.setText(f'{len(rows)} history snapshot(s)')
        pending=getattr(self,'_refresh_history_for_comparison',None)
        if pending:
            self._refresh_history_for_comparison=None
            ai=self.history_a.findData(pending[0]);bi=self.history_b.findData(pending[1])
            if ai>=0 and bi>=0:
                self.history_a.setCurrentIndex(ai);self.history_b.setCurrentIndex(bi)
                self._compare_history()

    def _browse_pdk_history(self, *_: Any) -> None:
        if self._history_busy:
            return
        self._history_busy=True
        self._history_task=self._start_background(browse_pdk_history,self._pdk_history_done,
            self._history_error,self.db_path.text().strip())

    def _pdk_history_done(self, packet: Any) -> None:
        self._history_busy=False
        rows=packet[1]['rows']
        columns=['model_key','node','platform','version','snapshots','last_import_utc']
        self.history_diff_model.replace(['Model','Node','Platform','PDK Version','Snapshots','Last import UTC'],
            [tuple(str(r.get(c) if r.get(c) is not None else '') for c in columns) for r in rows])
        self.history_info.setText(f'{len(rows)} distinct PDK revision(s) in the DB')

    def _check_db(self, *_: Any) -> None:
        if self._history_busy:
            return
        self._history_busy=True
        self._history_task=self._start_background(inspect_database,self._db_check_done,
            self._history_error,self.db_path.text().strip())

    def _db_check_done(self, packet: Any) -> None:
        self._history_busy=False
        data=packet[1]
        self.history_info.setText('DB: '+str(data))

    def _compare_history(self, *_: Any) -> None:
        a,b = self.history_a.currentData(),self.history_b.currentData()
        if not a or not b or a==b or self._history_busy:
            QMessageBox.information(self,'Version comparison','Select two different history snapshots')
            return
        self._history_busy = True
        self._history_task = self._start_background(detailed_version_comparison,self._history_comparison_done,
                         self._history_error,self.db_path.text().strip(),int(a),int(b),
                         self.version_item_filter.text().strip())

    def _history_comparison_done(self, packet: Any) -> None:
        self._history_busy = False
        result=packet[1]
        rows=result['rows']
        self._current_version_rows=rows
        cols=['model_key','cell','item','device','corner','statistic','temp','vop',
              'baseline_version','target_version','baseline','target','unit','gap',
              'symmetric_difference_pct','flag']
        headers=['Model','Cell','KPI','Device','Corner','Statistic','Temp','VOP',
                 'From PDK','To PDK','A','B','Unit','Gap','Sym diff %','Flag']
        self.history_diff_model.replace(headers,
                 [tuple(str(r[k]) if r.get(k) is not None else '' for k in cols) for r in rows])
        self.history_info.setText(f"{result['matching_count']} comparable rows, "
                f"showing {len(rows)}. Symmetric % is NOT a p-value or spec verdict.")

    def _export_version_diff(self, *_: Any) -> None:
        if not self._current_version_rows:
            QMessageBox.information(self,'No comparison','Compare two snapshots first')
            return
        filename, _ = QFileDialog.getSaveFileName(self,'Export version comparison',
            str(self._workspace_path()/'pdk_version_difference.csv'),'CSV (*.csv)')
        if filename:
            self._history_task=self._start_background(export_version_diff,
                self._version_export_done,self._history_error,filename,self._current_version_rows)

    def _version_export_done(self, packet: Any) -> None:
        self.history_info.setText(f"Exported {packet[1]} version difference rows")

    def _history_error(self, error: str) -> None:
        self._history_busy = False
        self.history_info.setText('History error: '+error)
