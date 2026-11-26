from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import sys
import time
from pathlib import Path
from .models import Config

PROJECT_MARKERS = {'.git', '.hg', '.svn', 'pyproject.toml', 'package.json', 'Cargo.toml', 'go.mod', 'requirements.txt', 'Pipfile', 'setup.py', 'pom.xml', 'CMakeLists.txt', 'Gemfile', 'composer.json', 'pubspec.yaml', 'Package.swift'}
REPOSITORY_MARKERS = {'.git', '.hg', '.svn'}
PROTECTED = {'Library', 'Applications', 'System', 'node_modules', 'venv', '.venv', '__pycache__'}
PARTIAL = {'.part', '.partial', '.crdownload', '.download', '.tmp', '.swp', '.icloud'}
DATABASE = {'.db', '.sqlite', '.sqlite3', '.db-wal', '.db-shm', '.sqlite-wal', '.sqlite-shm'}
CODE = {'.py', '.js', '.ts', '.tsx', '.jsx', '.java', '.c', '.h', '.cpp', '.rs', '.go', '.sh', '.ipynb', '.swift'}

class SafetyError(RuntimeError):
    pass

def no_symlinks(path: Path) -> None:
    for p in (path, *path.parents):
        if p.is_symlink():
            raise SafetyError(f'Symbolic link: {p}')

def sha256(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise SafetyError('Not a regular file')
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
        return digest.hexdigest()

def fingerprint(path: Path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode):
        raise SafetyError('Not a regular file')
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns

def stable(path: Path, seconds: float):
    before = fingerprint(path)
    if time.time_ns() - before[3] < seconds * 1e9:
        raise SafetyError('File is too recent; retry after it settles')
    if seconds:
        time.sleep(seconds)
    if fingerprint(path) != before:
        raise SafetyError('File is changing')
    return before

class Safety:
    def __init__(self, config: Config):
        self.config = config
        self.root = Path(os.path.abspath(config.folder.expanduser()))
        config.folder = self.root
        config.state = Path(os.path.abspath(config.state.expanduser()))
        self.validate_root()

    def protected(self, path: Path) -> None:
        no_symlinks(path)
        if any(p in PROTECTED or p.startswith('.') for p in path.parts[1:]):
            raise SafetyError('Hidden or protected path')
        if not self.config.allow_icloud and any(p in {'Mobile Documents', 'CloudStorage', 'iCloud Drive'} for p in path.parts):
            raise SafetyError('Cloud-managed path requires --allow-icloud')
        directory = path if path.is_dir() else path.parent
        home = Path.home()
        for parent in (directory, *directory.parents):
            # A home-level package manifest often belongs to user tooling; it
            # does not make Downloads/Desktop programming projects. Real VCS
            # roots remain protected, even when the repository is the home dir.
            markers = REPOSITORY_MARKERS if parent == home else PROJECT_MARKERS
            if any((parent / marker).exists() for marker in markers):
                raise SafetyError(f'Programming project: {parent}')
            if parent == home:
                break
        if not self.config.allow_icloud and path.exists():
            st = path.stat()
            if getattr(st, 'st_flags', 0) & 0x40000000:
                raise SafetyError('Dataless/cloud placeholder')
            try:
                attrs = os.listxattr(path) if hasattr(os, 'listxattr') else (subprocess.check_output(['/usr/bin/xattr', str(path)], text=True, timeout=5).splitlines() if sys.platform == 'darwin' else [])
                if any('icloud' in a.lower() or 'fileprovider' in a.lower() for a in attrs):
                    raise SafetyError('Cloud-managed metadata requires --allow-icloud')
            except (OSError, subprocess.SubprocessError):
                raise SafetyError('Cannot inspect file metadata')

    def validate_root(self):
        if self.root == Path.home() or self.root == Path('/') or not self.root.is_dir():
            raise SafetyError('Select a specific existing folder, not home or filesystem root')
        if self.root.parts[1:2] in [('System',), ('usr',), ('bin',), ('sbin',), ('etc',), ('private',)]:
            # Temporary fixtures are allowed; other private directories are protected.
            if not str(self.root).startswith('/private/tmp/') and not str(self.root).startswith('/private/var/folders/'):
                raise SafetyError('System folder')
        self.protected(self.root)

    def check(self, path: Path):
        path = Path(os.path.abspath(path))
        if not path.is_relative_to(self.root) or path.is_relative_to(self.config.output) or path.is_relative_to(self.config.state):
            raise SafetyError('Outside approved input or inside output/state')
        self.protected(path)
        if path.suffix.lower() in PARTIAL | DATABASE | CODE or path.name.lower().endswith(('-wal', '-shm', '-journal')):
            raise SafetyError('Download, code, or application database')
        s = path.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
            raise SafetyError('Not an independent regular file')
        if s.st_size == 0 or s.st_size > self.config.max_bytes:
            raise SafetyError('Empty or above configured size limit')
        return path

    def files(self):
        def visit(directory):
            for p in sorted(directory.iterdir()):
                if p == self.config.output or p == self.config.state:
                    continue
                if p.is_dir() and self.config.recursive:
                    try:
                        self.protected(p)
                        yield from visit(p)
                    except (OSError, SafetyError):
                        continue
                elif not p.is_dir():
                    yield p
        yield from visit(self.root)
