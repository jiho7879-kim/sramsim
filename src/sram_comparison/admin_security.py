"""Application-level destructive-action guard, not an OS/database access control.

A shared OS account or direct SQLite access bypasses this GUI password.
Administrators must additionally set filesystem ACLs / permissions.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path

_ROUNDS = 300_000
_FILENAME = '.sram_compare_admin.json'


def credential_file(workspace: str | Path) -> Path:
    return Path(workspace).expanduser().resolve() / _FILENAME


def is_initialized(workspace: str | Path) -> bool:
    return credential_file(workspace).is_file()


def configure_password(workspace: str | Path, password: str) -> Path:
    """First-time setup only. Never overwrite an existing password silently."""
    if len(password) < 12:
        raise ValueError('Administrator password must contain at least 12 characters')
    path = credential_file(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, _ROUNDS)
    doc = {'kdf':'pbkdf2-sha256','rounds':_ROUNDS, 'salt':salt.hex(), 'digest':key.hex()}
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            json.dump(doc,stream)
            stream.write('\n')
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def verify_password(workspace: str | Path, password: str) -> bool:
    path = credential_file(workspace)
    try:
        doc = json.loads(path.read_text(encoding='utf-8'))
        if doc.get('kdf') != 'pbkdf2-sha256':
            return False
        rounds = int(doc['rounds'])
        if not (100_000 <= rounds <= 1_000_000):
            return False
        key = hashlib.pbkdf2_hmac('sha256', password.encode(),bytes.fromhex(doc['salt']),rounds)
        return hmac.compare_digest(key,bytes.fromhex(doc['digest']))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return False


def require_admin(workspace: str | Path, password: str) -> None:
    if not verify_password(workspace,password):
        raise PermissionError('Administrator password incorrect or administrator not configured')
