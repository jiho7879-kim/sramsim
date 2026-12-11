"""Offline regression tests for multi-mode import, administrator controls, backups."""
from __future__ import annotations

import csv
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from sram_comparison.admin_security import (configure_password,is_initialized,verify_password)
from sram_comparison.history_db import (check_database,delete_snapshot,import_kpi_csv,
    list_imports,pdk_lineage,preview_import,reset_database)
from sram_comparison.result_sources import (discover_kpi_sources,ensure_discovered_source)
from gui.background_io import import_many_sources

COLUMNS=['model_key','model_name','cell','item','device','category','statistic','corner',
         'temp','vop','value_si','unit_si','purpose','pdk_node','pdk_platform','pdk_version']

class V110HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.db=self.root/'history.sqlite3'
        self.base=self.root/'results'/'my_node'
        self.all=self.base/'kpi_results.csv'
        self.margin=self.base/'modes'/'margin'/'kpi_results.csv'
        self.special=self.base/'modes'/'special'/'kpi_results.csv'
        self.config=self.root/'my_node.yaml'
        self.config.write_text('simulation: {vop: {reference: 0.75}}\n')

    def write_sample(self,path,value):
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('w',newline='',encoding='utf-8') as f:
            writer=csv.DictWriter(f,fieldnames=COLUMNS);writer.writeheader()
            writer.writerow(dict(model_key='AA',model_name='A',cell='HD',item='SNMR',device='CELL',
               category='Global',statistic='mean',corner='TT',temp=25,vop=0.75,value_si=value,
               unit_si='V',purpose='dependency',pdk_node='AAA',pdk_platform='B',pdk_version='V1'))

    def test_no_run_required_and_mode_sources(self):
        for f, v in ((self.all,0.1),(self.margin,0.2),(self.special,0.3)):
            self.write_sample(f,v)
        discovered=discover_kpi_sources(self.root)
        self.assertEqual({r['scope'] for r in discovered},{'all','margin','special'})
        result=import_many_sources(str(self.root),[str(r['path']) for r in discovered],
                                   str(self.db),str(self.config))
        self.assertEqual(len(result['results']),3)
        self.assertEqual(len(list_imports(self.db)),3)
        self.assertEqual({preview_import(self.db,r['id'])['source_scope']
                          for r in list_imports(self.db)},{'all','margin','special'})
        self.assertEqual(check_database(self.db)['integrity'],'ok')
        with self.assertRaises(ValueError):
            ensure_discovered_source(self.root,self.root/'untrusted'/'kpi_results.csv')

    def test_identical_content_multiple_modes_keeps_source_links(self):
        self.write_sample(self.all,0.2);self.write_sample(self.margin,0.2)
        a=import_kpi_csv(self.db,self.all,'my_node')
        b=import_kpi_csv(self.db,self.margin,'my_node')
        self.assertEqual(a['import_id'],b['import_id'])
        sources=preview_import(self.db,a['import_id'])['sources']
        self.assertEqual({r['scope'] for r in sources},{'all','margin'})

    def test_admin_delete_reset_backups_and_cascade(self):
        self.write_sample(self.all,0.12); self.write_sample(self.margin,0.22)
        a=import_kpi_csv(self.db,self.all,'my_node')
        b=import_kpi_csv(self.db,self.margin,'my_node')
        self.assertFalse(is_initialized(self.root))
        with self.assertRaises(PermissionError):
            delete_snapshot(self.db,a['import_id'],workspace=self.root,
                            password='wrong',expected_sha256=preview_import(self.db,a['import_id'])['csv_sha256'])
        configure_password(self.root,'long secure password 2026')
        self.assertTrue(verify_password(self.root,'long secure password 2026'))
        self.assertFalse(verify_password(self.root,'wrong'))
        with self.assertRaises(FileExistsError):
            configure_password(self.root,'second secure password')
        with self.assertRaises(ValueError):
            delete_snapshot(self.db,a['import_id'],workspace=self.root,
                            password='long secure password 2026',expected_sha256='wrong')
        deleted=delete_snapshot(self.db,a['import_id'],workspace=self.root,
                    password='long secure password 2026',
                    expected_sha256=preview_import(self.db,a['import_id'])['csv_sha256'])
        self.assertTrue(Path(deleted['backup']).is_file())
        self.assertTrue(self.all.is_file())
        self.assertEqual(len(list_imports(self.db)),1)
        self.assertEqual(pdk_lineage(self.db,'AA')[0]['import_id'],b['import_id'])
        with self.assertRaises(ValueError):
            reset_database(self.db,workspace=self.root,password='long secure password 2026',
                           confirmation='wrong')
        result=reset_database(self.db,workspace=self.root,password='long secure password 2026',
                              confirmation='RESET DATABASE')
        self.assertTrue(Path(result['backup']).is_file())
        self.assertEqual(result['snapshots_removed'],1)
        self.assertEqual(list_imports(self.db),[])
        self.assertEqual(check_database(self.db)['integrity'],'ok')
        self.assertTrue(self.margin.is_file())
        # Database can still be used normally after reset.
        self.assertFalse(import_kpi_csv(self.db,self.all,'my_node')['already_imported'])

    def test_reset_refuses_concurrent_unbacked_import(self):
        from unittest.mock import patch
        import sram_comparison.history_db as history_db
        self.write_sample(self.all,0.1)
        import_kpi_csv(self.db,self.all,'my_node')
        configure_password(self.root,'long secure password 2026')
        original=history_db._backup_before_change
        def backup_then_import(db):
            backup=original(db)
            self.write_sample(self.special,0.5)
            import_kpi_csv(self.db,self.special,'my_node')
            return backup
        with patch.object(history_db,'_backup_before_change',side_effect=backup_then_import):
            with self.assertRaisesRegex(RuntimeError,'unbacked'):
                reset_database(self.db,workspace=self.root,password='long secure password 2026',
                               confirmation='RESET DATABASE')
        self.assertEqual(len(list_imports(self.db)),2)

    def test_populated_v2_migration_creates_backup(self):
        self.write_sample(self.all,0.1)
        first=import_kpi_csv(self.db,self.all,'my_node')
        con=sqlite3.connect(str(self.db))
        # Emulate a previous schema for its existing imported snapshot.
        con.execute('DROP TABLE import_sources')
        con.execute('PRAGMA user_version=2')
        con.commit();con.close()
        self.write_sample(self.all,0.9)
        second=import_kpi_csv(self.db,self.all,'my_node')
        self.assertNotEqual(first['import_id'],second['import_id'])
        self.assertTrue(list(self.root.glob('history.sqlite3.backup-*')))
        self.assertEqual(check_database(self.db)['schema_version'],3)

    def test_matrix_gui_uses_two_column_controls(self):
        text=(Path(__file__).resolve().parents[1]/'gui'/'tabs'/'matrix.py').read_text()
        self.assertIn('QGridLayout(formgroup)',text)
        self.assertIn("grid.addWidget(edit,r,c*2+1)",text)
        self.assertNotIn('form.addRow(field, edit)',text)

    def test_v2_schema_upgrades(self):
        con=sqlite3.connect(str(self.db));con.execute('PRAGMA user_version=2');con.commit();con.close()
        self.write_sample(self.all,0.33)
        import_kpi_csv(self.db,self.all,'my_node')
        self.assertEqual(check_database(self.db)['schema_version'],3)

if __name__=='__main__':unittest.main()
