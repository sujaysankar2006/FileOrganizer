from __future__ import annotations
import contextlib
import fcntl
import json
import os
import sqlite3
import uuid
from pathlib import Path
from .safety import no_symlinks, SafetyError

class Database:
    def __init__(self, directory: Path):
        no_symlinks(directory)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.directory = directory
        path = directory / 'history.sqlite3'
        no_symlinks(path)
        self.connection = sqlite3.connect(path, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute('PRAGMA journal_mode=WAL')
        self.connection.execute('PRAGMA synchronous=FULL')
        self.connection.executescript('''
        CREATE TABLE IF NOT EXISTS operations (
          id TEXT PRIMARY KEY, session TEXT NOT NULL, source TEXT NOT NULL,
          destination TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
          original_name TEXT NOT NULL, generated_name TEXT NOT NULL,
          file_type TEXT, classification TEXT, confidence REAL,
          status TEXT NOT NULL, undo_status TEXT NOT NULL DEFAULT 'none',
          error TEXT, created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
          updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
        CREATE TABLE IF NOT EXISTS observations (
          source TEXT PRIMARY KEY, action TEXT NOT NULL, reason TEXT,
          plan TEXT NOT NULL, observed_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
        CREATE INDEX IF NOT EXISTS hash_idx ON operations(sha256);
        CREATE INDEX IF NOT EXISTS session_idx ON operations(session);
        ''')
        os.chmod(path, 0o600)

    @contextlib.contextmanager
    def lock(self):
        p = self.directory / 'engine.lock'
        no_symlinks(p)
        fd = os.open(p, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def record(self, plan, session):
        operation = uuid.uuid4().hex
        analysis = plan.analysis
        with self.connection:
            self.connection.execute('''INSERT INTO operations
            (id,session,source,destination,sha256,size,original_name,generated_name,file_type,classification,confidence,status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''', (
                operation, session, plan.source, plan.destination or '', plan.sha256, plan.size,
                Path(plan.source).name, Path(plan.destination).name if plan.destination else '',
                analysis.file_type if analysis else 'other', analysis.model_dump_json() if analysis else '{}',
                analysis.confidence if analysis else 0, 'prepared'))
        return operation

    def update(self, operation, status, error='', undo_status=None):
        with self.connection:
            self.connection.execute("UPDATE operations SET status=?,error=?,undo_status=COALESCE(?,undo_status),updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?", (status,error,undo_status,operation))

    def rows(self):
        return [dict(r) for r in self.connection.execute('SELECT * FROM operations ORDER BY created_at DESC, rowid DESC')]

    def observe(self, plans):
        with self.connection:
            self.connection.executemany("INSERT INTO observations(source,action,reason,plan) VALUES (?,?,?,?) ON CONFLICT(source) DO UPDATE SET action=excluded.action,reason=excluded.reason,plan=excluded.plan,observed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')", [(p.source,p.action,p.reason,p.model_dump_json()) for p in plans])

    def resolve_observation(self, source):
        with self.connection:
            self.connection.execute('DELETE FROM observations WHERE source=?', (source,))

    def pending(self):
        return [dict(r) for r in self.connection.execute("SELECT * FROM observations WHERE action IN ('review','duplicate') ORDER BY observed_at DESC")]

    def close(self):
        self.connection.close()
