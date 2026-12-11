"""Optional SQLite history store: additive snapshot imports, not part of simulation.

Designed for short writes and many readers. Uses rollback journal (never WAL) so a
shared filesystem can be used *only* when reliable cross-host POSIX locks are
verified. Do not put the database on an untrusted NFS/SMB mount.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from .result_sources import MODES, scope_from_csv
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 3


def database_path(workspace: str | Path, custom_path: str | Path | None = None) -> Path:
    if custom_path:
        p = Path(custom_path).expanduser()
        return p if p.is_absolute() else Path(workspace) / p
    return Path(workspace) / "sram_comparison_history.sqlite3"


def _connect(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        con = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True,
                              timeout=10.0)
        con.execute("PRAGMA query_only=ON")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(path), timeout=10.0)
        # Explicitly avoid SQLite WAL on network filesystems.
        con.execute("PRAGMA journal_mode=DELETE")
        con.execute("PRAGMA synchronous=FULL")
    con.execute("PRAGMA busy_timeout=10000")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _initialize(db: sqlite3.Connection) -> None:
    existing = int(db.execute("PRAGMA user_version").fetchone()[0])
    if existing > SCHEMA_VERSION:
        raise RuntimeError(f"Database schema v{existing} is newer than this app (v{SCHEMA_VERSION}); refusing downgrade")
    # On existing populated v1/v2 databases, preserve a recoverable copy before
    # making even additive schema changes. Do not backup fresh empty DBs.
    if 0 < existing < SCHEMA_VERSION:
        populated = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='imports'").fetchone()
        if populated:
            source_path = db.execute('PRAGMA database_list').fetchone()[2]
            if source_path:
                _backup_before_change(Path(source_path))
    db.executescript("""
    CREATE TABLE IF NOT EXISTS imports (
        id INTEGER PRIMARY KEY,
        profile_id TEXT NOT NULL,
        imported_at TEXT NOT NULL,
        source_path TEXT NOT NULL,
        csv_sha256 TEXT NOT NULL,
        config_sha256 TEXT NOT NULL DEFAULT '',
        row_count INTEGER NOT NULL DEFAULT 0,
        UNIQUE(profile_id, csv_sha256)
    );
    CREATE TABLE IF NOT EXISTS pdk_models (
        import_id INTEGER NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
        model_key TEXT NOT NULL,
        model_name TEXT,
        node TEXT,
        platform TEXT,
        version TEXT,
        library_path TEXT,
        PRIMARY KEY (import_id, model_key)
    );
    CREATE TABLE IF NOT EXISTS kpi_results (
        import_id INTEGER NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
        row_index INTEGER NOT NULL,
        model_key TEXT,
        cell TEXT,
        item TEXT,
        device TEXT,
        category TEXT,
        statistic TEXT,
        corner TEXT,
        temp REAL,
        vop REAL,
        value_si REAL,
        unit_si TEXT,
        purpose TEXT,
        pdk_node TEXT,
        pdk_platform TEXT,
        pdk_version TEXT,
        PRIMARY KEY (import_id, row_index)
    );
    CREATE INDEX IF NOT EXISTS ix_kpi_query ON kpi_results(item, cell, corner, model_key);
    CREATE INDEX IF NOT EXISTS ix_import_profile ON imports(profile_id, imported_at DESC);
    CREATE TABLE IF NOT EXISTS experiment_metadata (
        import_id INTEGER PRIMARY KEY REFERENCES imports(id) ON DELETE CASCADE,
        safe_config_json TEXT NOT NULL,
        config_sha256 TEXT NOT NULL,
        source_scope TEXT NOT NULL DEFAULT '',
        UNIQUE(import_id)
    );
    CREATE INDEX IF NOT EXISTS ix_pdk_revision ON pdk_models(node,platform,version);
    CREATE TABLE IF NOT EXISTS import_sources (
        import_id INTEGER NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
        scope TEXT NOT NULL,
        source_path TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        PRIMARY KEY(import_id,scope,source_path)
    );
    CREATE INDEX IF NOT EXISTS ix_import_sources_scope ON import_sources(scope,import_id);
    PRAGMA user_version=3;
    """)


def _file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def import_kpi_csv(db_path: str | Path, csv_file: str | Path, profile_id: str,
                   config_file: str | Path | None = None) -> dict[str, Any]:
    """Import immutable KPI snapshot once, even if invoked by several GUI clients.

    Locks are scoped to a single short BEGIN IMMEDIATE transaction (not simulation
    time). If SQLite is busy we report a clear error instead of retrying forever.
    """
    path, source = Path(db_path), Path(csv_file)
    if not source.is_file():
        raise FileNotFoundError(f"KPI file not found: {source}")
    digest = _file_hash(source)
    config_path = Path(config_file) if config_file else None
    cfg_hash = _file_hash(config_path) if config_path and config_path.is_file() else ""
    con = _connect(path)
    try:
        _initialize(con)
        with con:  # BEGIN IMMEDIATE ensures concurrent importers serialize
            con.execute("BEGIN IMMEDIATE")
            match = con.execute("SELECT id,row_count FROM imports WHERE profile_id=? AND csv_sha256=?",
                                (profile_id, digest)).fetchone()
            if match:
                con.execute("""INSERT OR IGNORE INTO import_sources(import_id,scope,source_path,observed_at)
                    VALUES (?,?,?,?)""",(int(match[0]),scope_from_csv(source),str(source.resolve()),
                    datetime.now(timezone.utc).isoformat(timespec='seconds')))
                return {"import_id": match[0], "rows": match[1], "already_imported": True,
                        "database": str(path)}
            cur = con.execute("INSERT INTO imports(profile_id,imported_at,source_path,csv_sha256,config_sha256) VALUES (?,?,?,?,?)",
                              (profile_id, datetime.now(timezone.utc).isoformat(timespec='seconds'), str(source.resolve()), digest, cfg_hash))
            import_id = int(cur.lastrowid)
            models: dict[str, tuple] = {}
            batch: list[tuple] = []
            n = 0
            with source.open(newline='', encoding='utf-8-sig') as stream:
                reader = csv.DictReader(stream)
                if not {'model_key', 'cell', 'item', 'value_si'}.issubset(reader.fieldnames or []):
                    raise ValueError("CSV is not a kpi_results.csv: missing required columns")
                for row in reader:
                    n += 1
                    key = row.get('model_key', '')
                    models.setdefault(key, (import_id, key, row.get('model_name',''), row.get('pdk_node',''),
                                            row.get('pdk_platform',''), row.get('pdk_version',''), ''))
                    raw_value = row.get('value_si','')
                    try:
                        val = float(raw_value) if raw_value else None
                    except ValueError:
                        val = None
                    # Preserve null rather than NaN in SQLite.
                    if val is not None and not __import__('math').isfinite(val):
                        val = None
                    batch.append((import_id,n,key,row.get('cell',''),row.get('item',''),row.get('device',''),
                                  row.get('category',''),row.get('statistic',''),row.get('corner',''),
                                  _float_or_none(row.get('temp')), _float_or_none(row.get('vop')),
                                  val,row.get('unit_si',''),row.get('purpose',''),row.get('pdk_node',''),
                                  row.get('pdk_platform',''),row.get('pdk_version','')))
                    if len(batch) >= 1000:
                        _insert_batch(con, batch)
                        batch.clear()
                if batch:
                    _insert_batch(con, batch)
            con.executemany("INSERT INTO pdk_models VALUES (?,?,?,?,?,?,?)", models.values())
            con.execute("UPDATE imports SET row_count=? WHERE id=?", (n, import_id))
            con.execute("""INSERT INTO import_sources(import_id,scope,source_path,observed_at)
                VALUES (?,?,?,?)""",(import_id,scope_from_csv(source),str(source.resolve()),
                datetime.now(timezone.utc).isoformat(timespec='seconds')))
            safe = _safe_config_summary(config_path)
            con.execute('INSERT INTO experiment_metadata(import_id,safe_config_json,config_sha256,source_scope) VALUES (?,?,?,?)',
                        (import_id,json.dumps(safe,sort_keys=True),cfg_hash,scope_from_csv(source)))
        return {"import_id": import_id, "rows": n, "already_imported": False,
                "database": str(path)}
    finally:
        con.close()


def _float_or_none(value: Any) -> float | None:
    try:
        x = float(value)
        return x if __import__('math').isfinite(x) else None
    except (ValueError, TypeError):
        return None


def _insert_batch(con: sqlite3.Connection, rows: list[tuple]) -> None:
    con.executemany("INSERT INTO kpi_results VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)


def list_imports(db_path: str | Path, limit: int = 200) -> list[dict[str, Any]]:
    path = Path(db_path)
    if not path.is_file():
        return []
    con = _connect(path, readonly=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute("SELECT id,profile_id,imported_at,row_count,source_path,substr(csv_sha256,1,12) AS checksum FROM imports ORDER BY id DESC LIMIT ?", (min(1000,max(1,limit)),))]
    finally:
        con.close()


def compare_imports(db_path: str | Path, baseline_id: int, target_id: int,
                    *, item: str = '', limit: int = 250) -> list[dict[str, Any]]:
    """Compare matching KPI rows across *historical* snapshots, not just model A/B.

    Only one value per (model_key,cell,item,device,category,statistic,corner,temp,vop,purpose)
    is included; distinct versions remain separate via import IDs.
    """
    con = _connect(Path(db_path), readonly=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in con.execute("""
          SELECT a.model_key, a.cell, a.item, a.device, a.corner,
                 a.statistic, a.temp, a.vop, a.value_si AS baseline_si,
                 b.value_si AS target_si, (b.value_si-a.value_si) AS delta_si,
                 CASE WHEN a.value_si != 0 THEN b.value_si/a.value_si END AS ratio
          FROM kpi_results a JOIN kpi_results b ON
            a.model_key=b.model_key AND a.cell=b.cell AND a.item=b.item AND
            a.device=b.device AND a.category=b.category AND
            a.statistic=b.statistic AND a.corner=b.corner AND
            a.temp=b.temp AND a.vop=b.vop AND a.purpose=b.purpose
          WHERE a.import_id=? AND b.import_id=? AND (?='' OR a.item=?)
            AND a.value_si IS NOT NULL AND b.value_si IS NOT NULL
          ORDER BY abs(b.value_si-a.value_si) DESC LIMIT ?
        """, (baseline_id,target_id,item,item,max(1,min(limit,1000))))]
    finally:
        con.close()


def _safe_config_summary(path: Path | None) -> dict[str, Any]:
    """Whitelisted config facts only: never store model paths, PDK names or secrets."""
    if path is None or not path.is_file():
        return {}
    try:
        import yaml
        raw = yaml.safe_load(path.read_text(encoding='utf-8')) or {}
        if not isinstance(raw,dict):
            return {}
        sim = raw.get('simulator') or {}
        operating=raw.get('simulation') or {}
        return {
            'simulator_version':str(sim.get('version','')),
            'mc_events':int(sim.get('mc_events',10000)),
            'seed':int(sim.get('seed',12345)),
            'reference_vop':(operating.get('vop') or {}).get('reference'),
            'reference_temp':(operating.get('temperature') or {}).get('reference'),
            'cells':sorted((raw.get('cells') or {}).keys()),
            'model_keys':sorted((raw.get('models') or {}).keys()),
        }
    except (OSError,ValueError,TypeError,ImportError):
        return {}


def list_pdk_revisions(db_path: str | Path, limit: int = 500) -> list[dict[str, Any]]:
    """Read-only PDK version registry aggregated from imported KPI snapshots."""
    path=Path(db_path)
    if not path.is_file():
        return []
    con=_connect(path,readonly=True)
    con.row_factory=sqlite3.Row
    try:
        return [dict(row) for row in con.execute("""
        SELECT p.model_key,p.node,p.platform,p.version,
               count(DISTINCT p.import_id) AS snapshots,
               max(i.imported_at) AS last_import_utc
        FROM pdk_models p JOIN imports i ON i.id=p.import_id
        GROUP BY p.model_key,p.node,p.platform,p.version
        ORDER BY last_import_utc DESC LIMIT ?
        """,(max(1,min(10000,limit)),))]
    finally:
        con.close()


def read_experiment_metadata(db_path: str | Path, import_id: int) -> dict[str, Any]:
    path=Path(db_path)
    if not path.is_file():
        return {}
    con=_connect(path,readonly=True)
    try:
        row=con.execute("""SELECT e.safe_config_json,e.config_sha256,e.source_scope,
            i.csv_sha256,i.row_count,i.imported_at FROM experiment_metadata e
            JOIN imports i ON i.id=e.import_id WHERE import_id=?""",(import_id,)).fetchone()
        if not row:
            return {}
        return {'config':json.loads(row[0]),'config_sha256':row[1],
                'source_scope':row[2],'csv_sha256':row[3],
                'row_count':row[4],'imported_at':row[5]}
    finally:
        con.close()


def check_database(db_path: str | Path) -> dict[str, Any]:
    """Read-only SQLite integrity check; cannot certify shared NFS/SMB locks."""
    path=Path(db_path)
    if not path.is_file():
        return {'exists':False,'message':'No SQLite file'}
    con=_connect(path,readonly=True)
    try:
        return {'exists':True,'schema_version':con.execute('PRAGMA user_version').fetchone()[0],
                'journal_mode':con.execute('PRAGMA journal_mode').fetchone()[0],
                'integrity':con.execute('PRAGMA quick_check').fetchone()[0],
                'warning':'This check does not certify cross-host file locking.'}
    finally:
        con.close()


def compare_revisions(db_path: str | Path, baseline_id: int, target_id: int,
                      *, model_key: str = '', item: str = '', cell: str = '',
                      corner: str = '', limit: int = 500) -> dict[str, Any]:
    """Compare two revisions at *identical* metric/conditions and model key.

    Score is symmetric effect size 200*|B-A|/(|A|+|B|), not a statistical
    significance or sign-off criterion. Different PDK node/platform is flagged.
    """
    from .kpi_registry import display_scale, gap_type
    path=Path(db_path)
    if not path.is_file():
        return {'rows':[],'matching_count':0,'warning':'No database file'}
    con=_connect(path,readonly=True)
    con.row_factory=sqlite3.Row
    try:
        # Reject absent imports instead of returning an apparently valid empty comparison.
        found=con.execute('SELECT id FROM imports WHERE id IN (?,?)',
                          (int(baseline_id),int(target_id))).fetchall()
        if baseline_id == target_id or len(found)!=2:
            raise ValueError('Select two different, existing snapshot IDs')
        matched=con.execute("""SELECT a.model_key,a.cell,a.item,a.device,a.category,
                 a.statistic,a.purpose,a.corner,a.temp,a.vop,a.unit_si,
                 a.value_si AS a_si,b.value_si AS b_si,
                 a.pdk_node AS a_node,b.pdk_node AS b_node,
                 a.pdk_platform AS a_platform,b.pdk_platform AS b_platform,
                 a.pdk_version AS a_version,b.pdk_version AS b_version
              FROM kpi_results a JOIN kpi_results b ON
                a.model_key=b.model_key AND a.cell=b.cell AND a.item=b.item AND
                a.device=b.device AND a.category=b.category AND a.statistic=b.statistic
                AND a.purpose=b.purpose AND a.corner=b.corner AND
                a.temp=b.temp AND a.vop=b.vop AND a.unit_si=b.unit_si
              WHERE a.import_id=? AND b.import_id=?
                AND (?='' OR a.model_key=?) AND (?='' OR a.item=?)
                AND (?='' OR a.cell=?) AND (?='' OR a.corner=?)
                AND a.value_si IS NOT NULL AND b.value_si IS NOT NULL
              """,(baseline_id,target_id,model_key,model_key,item,item,cell,cell,corner,corner)).fetchall()
        rows=[]
        for r in matched:
            a=float(r['a_si']);b=float(r['b_si'])
            if not __import__('math').isfinite(a) or not __import__('math').isfinite(b):
                continue
            scale,unit=display_scale(r['item'])
            if r['device']=='PU' and r['item'] in ('Vtsat','Vtlin'):
                a,b=abs(a),abs(b)
            if r['item'] in ('Iread','Iread_Fixed','Iread_Sigma','Iread_Center','Iread_LocalSigma'):
                a,b=abs(a),abs(b)
            a*=scale;b*=scale
            gapkind=gap_type(r['item'])
            gap=b-a if gapkind=='B-A' else (b/a if a != 0 else None)
            denom=abs(a)+abs(b)
            pct=200*abs(b-a)/denom if denom else None
            family_match=(r['a_node'],r['a_platform'])==(r['b_node'],r['b_platform'])
            if not family_match:
                flag='DIFFERENT_NODE_PLATFORM'
            elif a*b<0:
                flag='SIGN_FLIP'
            elif denom==0:
                flag='BOTH_ZERO'
            else:
                flag=''
            rows.append({'model_key':r['model_key'],'cell':r['cell'],'item':r['item'],
                'device':r['device'],'category':r['category'],'statistic':r['statistic'],
                'purpose':r['purpose'],'corner':r['corner'],'temp':r['temp'],'vop':r['vop'],
                'baseline':a,'target':b,'unit':unit,'gap_type':gapkind,'gap':gap,
                'relative_change_pct':(100*(b-a)/abs(a) if a else None),
                'symmetric_difference_pct':pct,
                'baseline_version':r['a_version'],'target_version':r['b_version'],
                'baseline_node':r['a_node'],'target_node':r['b_node'],
                'flag':flag})
        rows.sort(key=lambda r:(r['symmetric_difference_pct'] is None,
                                -(r['symmetric_difference_pct'] or 0),r['item'],r['cell']))
        return {'rows':rows[:max(1,min(limit,10000))], 'matching_count':len(rows),
                'truncated':len(rows)>limit,
                'warning':'Effect-size ranking is not a statistical p-value or specification result.'}
    finally:
        con.close()


def preview_import(db_path: str | Path, import_id: int) -> dict[str, Any]:
    """Bounded read-only preview; shows exact scope, PDK and KPI composition."""
    path = Path(db_path)
    if not path.is_file():
        raise FileNotFoundError('Database not found')
    con = _connect(path, readonly=True)
    con.row_factory = sqlite3.Row
    try:
        row = con.execute('''SELECT i.id,i.profile_id,i.imported_at,i.source_path,i.row_count,
            i.csv_sha256,i.config_sha256,COALESCE(e.source_scope,'') AS source_scope
            FROM imports i LEFT JOIN experiment_metadata e ON e.import_id=i.id
            WHERE i.id=?''',(int(import_id),)).fetchone()
        if row is None:
            raise ValueError('Snapshot does not exist')
        summary = dict(row)
        if summary['source_scope'] not in MODES:
            # v1/v2 snapshots stored parent directory name as scope, e.g. profile ID.
            summary['source_scope'] = scope_from_csv(summary['source_path'])
        has_sources=con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='import_sources'").fetchone()
        summary['sources'] = ([dict(r) for r in con.execute("""SELECT scope,source_path,observed_at
                 FROM import_sources WHERE import_id=? ORDER BY scope,source_path""", (int(import_id),))]
                 if has_sources else [])
        if not summary['sources']:
            summary['sources'] = [{'scope':scope_from_csv(summary['source_path']),
                                    'source_path':summary['source_path'],'observed_at':''}]
        summary['models'] = [dict(r) for r in con.execute('''SELECT model_key,model_name,node,platform,version
            FROM pdk_models WHERE import_id=? ORDER BY model_key''',(int(import_id),))]
        summary['kpi_groups'] = [dict(r) for r in con.execute('''SELECT item,COUNT(*) AS rows
            FROM kpi_results WHERE import_id=? GROUP BY item ORDER BY rows DESC LIMIT 40''',(int(import_id),))]
        return summary
    finally:
        con.close()


def _backup_before_change(source: Path) -> str:
    """Online consistent SQLite backup before deleting rows; fail closed on errors."""
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup = source.with_name(source.name + '.backup-' + stamp)
    dst = sqlite3.connect(str(backup))
    try:
        original = sqlite3.connect(str(source), timeout=10)
        try:
            original.backup(dst)
        finally:
            original.close()
    except BaseException:
        dst.close()
        backup.unlink(missing_ok=True)
        raise
    dst.close()
    return str(backup)


def delete_snapshot(db_path: str | Path, import_id: int, *, workspace: str | Path,
                    password: str, expected_sha256: str) -> dict[str, Any]:
    """Verified single-snapshot deletion, cascade + backup, never remove source CSV."""
    from .admin_security import require_admin
    require_admin(workspace,password)
    path = Path(db_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError('Database not found')
    original = preview_import(path,int(import_id))
    if original['csv_sha256'] != expected_sha256:
        raise ValueError('Selected history changed; refresh preview and retry')
    backup = _backup_before_change(path)
    con = _connect(path)
    try:
        con.execute('BEGIN IMMEDIATE')
        row = con.execute('SELECT csv_sha256 FROM imports WHERE id=?',(int(import_id),)).fetchone()
        if not row or row[0] != expected_sha256:
            raise ValueError('Snapshot changed during deletion; retry')
        con.execute('DELETE FROM imports WHERE id=?',(int(import_id),))
        con.commit()
        return {'deleted_import_id':int(import_id),'backup':backup}
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def reset_database(db_path: str | Path, *, workspace: str | Path, password: str,
                   confirmation: str) -> dict[str, Any]:
    """Reset stored snapshots without unlinking DB or its schema; backup first."""
    from .admin_security import require_admin
    require_admin(workspace,password)
    if confirmation != 'RESET DATABASE':
        raise ValueError('Type RESET DATABASE exactly')
    path = Path(db_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError('Database not found')
    backup = _backup_before_change(path)
    # Another client can import between the backup and our write lock. Never
    # delete rows not present in the pre-reset backup.
    backup_con = sqlite3.connect(backup)
    try:
        backed_up_rows = backup_con.execute('SELECT id,csv_sha256 FROM imports ORDER BY id').fetchall()
    finally:
        backup_con.close()
    con = _connect(path)
    try:
        con.execute('BEGIN IMMEDIATE')
        current_rows = con.execute('SELECT id,csv_sha256 FROM imports ORDER BY id').fetchall()
        if current_rows != backed_up_rows:
            raise RuntimeError('History changed since backup; retry reset so no unbacked import is lost')
        count = len(current_rows)
        con.execute('DELETE FROM imports')
        con.commit()
        return {'snapshots_removed':count,'backup':backup}
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def pdk_lineage(db_path: str | Path, model_key: str = '', limit: int = 200) -> list[dict[str, Any]]:
    """Snapshot links for PDK library metadata; no PDK file modification."""
    path=Path(db_path)
    if not path.is_file():
        return []
    con=_connect(path,readonly=True)
    con.row_factory=sqlite3.Row
    try:
        return [dict(r) for r in con.execute('''SELECT i.id AS import_id,i.profile_id,i.imported_at,
                COALESCE(e.source_scope,'') AS source_scope,p.model_key,p.node,p.platform,p.version,
                (SELECT count(*) FROM kpi_results k WHERE k.import_id=i.id AND k.model_key=p.model_key) AS kpi_count
            FROM pdk_models p JOIN imports i ON i.id=p.import_id
            LEFT JOIN experiment_metadata e ON e.import_id=i.id
            WHERE (?='' OR p.model_key=?)
            ORDER BY i.id DESC LIMIT ?''',(model_key,model_key,max(1,min(limit,1000))))]
    finally:
        con.close()
