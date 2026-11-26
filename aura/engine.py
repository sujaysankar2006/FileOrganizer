from __future__ import annotations
import logging
import os
import uuid
from pathlib import Path
from .models import Config, Plan
from .safety import Safety, SafetyError, sha256, stable, fingerprint, no_symlinks
from .classifier import classify, unclear, sanitize, safe_generated_name, screenshot_filename
from .database import Database

log = logging.getLogger(__name__)

def sync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def unique_path(path: Path, reserved=None):
    reserved = reserved or set()
    candidate = path
    n = 1
    # Explicit casefold also keeps plans collision-free on case-sensitive test volumes.
    existing = {p.name.casefold() for p in path.parent.iterdir()} if path.parent.exists() else set()
    while os.path.lexists(candidate) or candidate.name.casefold() in existing or str(candidate).casefold() in reserved:
        candidate = path.with_name(f'{path.stem}_{n}{path.suffix}')
        n += 1
    return candidate

class Organizer:
    def __init__(self, config: Config, provider=None):
        self.config = config
        self.safety = Safety(config)
        self.db = Database(config.state)
        self.provider = provider
        self.analysis_cache = {}

    def known_hashes(self):
        hashes = {}
        for row in self.db.rows():
            p = Path(row['source'] if row['status'] == 'undone' else row['destination'])
            try:
                no_symlinks(p)
                if p.is_file() and sha256(p) == row['sha256']:
                    hashes.setdefault(row['sha256'], []).append(str(p))
            except (OSError, SafetyError):
                continue
        return hashes

    def preview(self):
        seen = self.known_hashes()
        reserved = set()
        plans = []
        for source in self.safety.files():
            try:
                self.safety.check(source)
                dev, inode, size, mtime = stable(source, self.config.stable_seconds)
                digest = sha256(source)
                if fingerprint(source) != (dev,inode,size,mtime):
                    raise SafetyError('File changed while hashing')
                plan = Plan(source=str(source), sha256=digest, size=size, mtime_ns=mtime, inode=inode, device=dev, action='move')
                duplicates = [p for p in seen.get(digest, []) if p != str(source)]
                seen.setdefault(digest, []).append(str(source))
                if duplicates:
                    plan.action = 'duplicate'
                    plan.reason = 'Identical content: ' + ', '.join(duplicates)
                    plans.append(plan)
                    continue
                category = classify(source)
                name = source.name
                subcategory = ''
                if self.config.mode == 'type':
                    plan.reason = 'Type-based organization; original filename preserved; no AI analysis'
                    if category == 'Random Photos' and screenshot_filename(source):
                        category = 'Screenshots'
                elif category in {'Random Photos', 'PDFs', 'Documents'}:
                    from .providers import RulesProvider, ReliableProvider
                    provider = self.provider
                    if not unclear(source.stem):
                        provider = RulesProvider(self.config.ocr)
                    if provider is None:
                        raise SafetyError('Content analysis unavailable; original retained for review')
                    cache_key = (id(provider), str(source), digest, mtime)
                    managed = isinstance(provider, (ReliableProvider, RulesProvider))
                    analysis = None if managed else self.analysis_cache.get(cache_key)
                    if analysis is None:
                        analysis = provider.analyze(source, category)
                        if not managed:
                            if len(self.analysis_cache) >= 256:
                                self.analysis_cache.pop(next(iter(self.analysis_cache)))
                            self.analysis_cache[cache_key] = analysis
                    if fingerprint(source) != (dev, inode, size, mtime) or sha256(source) != digest:
                        raise SafetyError('File changed during analysis')
                    expected = 'image' if category == 'Random Photos' else 'document'
                    if analysis.file_type != expected:
                        raise SafetyError('AI returned wrong file type')
                    if analysis.confidence < self.config.threshold or analysis.category == 'Needs Review':
                        raise SafetyError('Analysis uncertain; original retained for review. ' + analysis.description)
                    if category in {'PDFs','Documents'} and analysis.category != category:
                        raise SafetyError('Document container/category mismatch')
                    plan.analysis = analysis
                    category, subcategory = analysis.category, analysis.subcategory
                    if analysis.suggested_name and (expected == 'image' or unclear(source.stem)):
                        suggested = sanitize(analysis.suggested_name)
                        if not safe_generated_name(analysis.suggested_name) or not safe_generated_name(suggested):
                            raise SafetyError('Generated name failed privacy/name checks')
                        name = suggested + source.suffix
                destination = unique_path(self.config.output / category / subcategory / name, reserved)
                reserved.add(str(destination).casefold())
                plan.destination = str(destination)
                plans.append(plan)
            except Exception as exc:
                log.info('File held: %s (%s)', source, type(exc).__name__)
                plans.append(Plan(source=str(source), action='review', reason=str(exc)))
        self.db.observe(plans)
        return plans

    def apply(self, plans, session=None):
        session = session or uuid.uuid4().hex
        results = []
        with self.db.lock():
            for plan in plans:
                if plan.action != 'move':
                    continue
                operation = None
                try:
                    source = self.safety.check(Path(plan.source))
                    if fingerprint(source) != (plan.device,plan.inode,plan.size,plan.mtime_ns) or sha256(source) != plan.sha256:
                        raise SafetyError('Source changed since preview')
                    destination = Path(plan.destination)
                    if not destination.is_relative_to(self.config.output) or '..' in destination.parts:
                        raise SafetyError('Destination outside output')
                    no_symlinks(destination)
                    # Recheck duplicate journal under process lock.
                    if any(p != str(source) for p in self.known_hashes().get(plan.sha256, [])):
                        raise SafetyError('Duplicate discovered before apply')
                    destination = unique_path(destination)
                    plan = plan.model_copy(update={'destination': str(destination)})
                    operation = self.db.record(plan, session)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    no_symlinks(destination)
                    # Same-volume hard link is atomic and fails if the destination exists.
                    # No copy fallback: an uncertain cross-device operation must retain source.
                    os.link(source, destination, follow_symlinks=False)
                    sync_directory(destination.parent)
                    if fingerprint(source) != (plan.device,plan.inode,plan.size,plan.mtime_ns) or sha256(destination) != plan.sha256:
                        raise SafetyError('File changed during movement; both paths retained')
                    self.db.update(operation, 'linked')
                    source.unlink()
                    sync_directory(source.parent)
                    self.db.update(operation, 'completed')
                    self.db.resolve_observation(str(source))
                    results.append({'id': operation, 'status':'completed', 'destination':str(destination)})
                except Exception as exc:
                    if operation:
                        self.db.update(operation, 'needs_recovery', str(exc))
                    results.append({'id':operation, 'status':'error', 'error':str(exc)})
        return session, results

    def recover(self):
        results = []
        with self.db.lock():
            for row in self.db.rows():
                if row['status'] not in {'prepared','linked','needs_recovery','undo_prepared','undo_linked'}:
                    continue
                source, dest = Path(row['source']), Path(row['destination'])
                if not self.in_scope(row):
                    continue
                try:
                    no_symlinks(source); no_symlinks(dest)
                    src_ok = source.is_file() and sha256(source) == row['sha256']
                    dst_ok = dest.is_file() and sha256(dest) == row['sha256']
                    undo = row['undo_status'] == 'pending'
                    if src_ok and not os.path.lexists(dest):
                        status = 'undone' if undo else 'aborted'
                    elif dst_ok and not os.path.lexists(source) and not undo:
                        status = 'completed'
                    else:
                        status = 'needs_recovery'
                    self.db.update(row['id'], status, '' if status != 'needs_recovery' else 'Ambiguous paths; retained all files for manual review', 'done' if status == 'undone' else None)
                    results.append({'id':row['id'],'status':status})
                except Exception as exc:
                    results.append({'id':row['id'],'status':'needs_recovery','error':str(exc)})
        return results

    def in_scope(self, row):
        source, destination = Path(row['source']), Path(row['destination'])
        return (source.is_relative_to(self.safety.root)
                and not source.is_relative_to(self.config.output)
                and destination.is_relative_to(self.config.output)
                and '..' not in source.parts and '..' not in destination.parts)

    def undo_candidates(self, operation=None, session=None, last=False):
        rows = [r for r in self.db.rows() if r['status'] == 'completed' and self.in_scope(r)]
        if last:
            return rows[:1]
        if operation:
            return [r for r in rows if r['id'] == operation]
        if session:
            return [r for r in rows if r['session'] == session]
        raise SafetyError('Select an operation or session')

    def undo(self, operation=None, session=None, last=False):
        results = []
        with self.db.lock():
            rows = self.undo_candidates(operation, session, last)
            if not rows:
                raise SafetyError('No matching completed operation in the approved folder')
            for row in rows:
                try:
                    source, dest = Path(row['source']), Path(row['destination'])
                    if not source.is_relative_to(self.safety.root) or not dest.is_relative_to(self.config.output):
                        raise SafetyError('Undo requires the original approved --folder')
                    self.safety.protected(source)
                    no_symlinks(dest)
                    if os.path.lexists(source):
                        raise SafetyError('Original path occupied; nothing overwritten')
                    before = stable(dest, self.config.stable_seconds)
                    if sha256(dest) != row['sha256']:
                        raise SafetyError('Organized file changed; refusing undo')
                    self.db.update(row['id'], 'undo_prepared', undo_status='pending')
                    source.parent.mkdir(parents=True, exist_ok=True)
                    no_symlinks(source)
                    os.link(dest, source, follow_symlinks=False)
                    sync_directory(source.parent)
                    if fingerprint(dest) != before or sha256(source) != row['sha256']:
                        raise SafetyError('Changed during undo; both paths retained')
                    self.db.update(row['id'], 'undo_linked')
                    dest.unlink()
                    sync_directory(dest.parent)
                    self.db.update(row['id'], 'undone', undo_status='done')
                    results.append({'id':row['id'], 'status':'undone'})
                except Exception as exc:
                    results.append({'id':row['id'],'status':'error','error':str(exc)})
        return results
