"""Admin tab: widgets and handlers mixed into MainWindow."""
from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QLabel, QLineEdit, QMessageBox, QPushButton, QInputDialog, QVBoxLayout, QWidget,
)
from ..background_io import initialize_admin_password, clear_history_database
from sram_comparison.admin_security import is_initialized


class AdminTabMixin:
    def _create_admin_tab(self) -> None:
        tab=QWidget()
        layout=QVBoxLayout(tab)
        heading=QLabel('Administrator mode — destructive SQLite actions')
        heading.setObjectName('sectionTitle');layout.addWidget(heading)
        notice=QLabel('The password protects actions inside this application only. '
             'It does NOT prevent users with direct filesystem/SQLite access from modifying the DB. '
             'Use project account permissions and reliable cross-host locks.')
        notice.setWordWrap(True);layout.addWidget(notice)
        layout.addWidget(QLabel('Admin password file: <workspace>/.sram_compare_admin.json (PBKDF2; mode 0600)'))
        setup=QPushButton('Configure administrator password (first setup)')
        setup.clicked.connect(self._setup_admin_password)
        layout.addWidget(setup)
        reset=QPushButton('Reset SQLite history database (backup first)')
        reset.setObjectName('danger')
        reset.clicked.connect(self._reset_database)
        layout.addWidget(reset)
        self.admin_info=QLabel('No destructive operations run automatically')
        self.admin_info.setWordWrap(True);layout.addWidget(self.admin_info)
        layout.addStretch(1)
        self.pages.addTab(tab,'Admin')

    def _setup_admin_password(self, *_: Any) -> None:
        if is_initialized(self._workspace_path()):
            QMessageBox.information(self,'Already configured',
                 'Administrator password already exists for this workspace. '
                 'This interface does not overwrite or recover existing passwords.')
            return
        password,ok=QInputDialog.getText(self,'Setup administrator password',
                     'New password (at least 12 characters):',QLineEdit.EchoMode.Password)
        if not ok:return
        repeated,ok=QInputDialog.getText(self,'Confirm administrator password',
                     'Repeat password:',QLineEdit.EchoMode.Password)
        if not ok:return
        if password!=repeated:
            QMessageBox.warning(self,'Password mismatch','Passwords do not match');return
        self._admin_task=self._start_background(initialize_admin_password,
               self._admin_setup_done,self._admin_error,str(self._workspace_path()),password)

    def _admin_setup_done(self, packet: Any) -> None:
        self.admin_info.setText('Administrator credential created: '+packet[1])

    def _reset_database(self, *_: Any) -> None:
        if self._history_busy:
            QMessageBox.information(self,'Busy','Another database task is still running')
            return
        password=self._admin_password_prompt()
        if password is None:return
        text,ok=QInputDialog.getText(self,'Reset database: final confirmation',
                    'Type RESET DATABASE to remove all imported snapshots:')
        if not ok or text!='RESET DATABASE':return
        if QMessageBox.warning(self,'Final database reset confirmation',
                   'All imported history snapshots will be erased from the selected database.\n'
                   'A backup is created first. Existing CSV and run directories stay unchanged.\n'
                   'Proceed?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                   QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            return
        self._history_busy=True
        self.admin_info.setText('Creating SQLite backup and resetting snapshots in background…')
        self._admin_task=self._start_background(clear_history_database,
               self._admin_reset_done,self._admin_error,self.db_path.text().strip(),
               str(self._workspace_path()),password,'RESET DATABASE')

    def _admin_reset_done(self, packet: Any) -> None:
        self._history_busy=False
        result=packet[1]
        self.admin_info.setText(f"Reset {result['snapshots_removed']} snapshot(s). Backup: {result['backup']}")
        self._refresh_history()

    def _admin_error(self, error: str) -> None:
        self._history_busy=False
        self.admin_info.setText('Admin error: '+error)
