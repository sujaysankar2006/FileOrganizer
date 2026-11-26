"""One worker owns scanning and writes; filesystem events only wake it up."""
from __future__ import annotations
import logging
import threading

log = logging.getLogger(__name__)


def watch(engine, apply=False, interval=60, emit=print, backend='auto', stop_event=None):
    if interval <= 0:
        raise ValueError('Watch interval must be positive')
    if backend not in {'auto', 'watchdog', 'polling'}:
        raise ValueError('Unknown watch backend')
    stop = stop_event or threading.Event()
    wake = threading.Event()
    observer = None
    if backend != 'polling':
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError as exc:
            if backend == 'watchdog':
                raise RuntimeError('Watchdog is unavailable. Install dependencies or use --watch-backend polling.') from exc
            log.warning('Watchdog unavailable: using periodic polling every %s seconds', interval)
            emit([{'watch_backend': 'polling', 'interval_seconds': interval,
                   'reason': 'Watchdog unavailable; polling remains active'}])
        else:
            class Handler(FileSystemEventHandler):
                def on_any_event(self, event):
                    if event.event_type in {'created','modified','moved','closed'} and not event.is_directory:
                        from pathlib import Path
                        p = Path(getattr(event,'dest_path','') or event.src_path)
                        if not p.is_relative_to(engine.config.output) and not p.is_relative_to(engine.config.state):
                            wake.set()
            observer = Observer()
            observer.schedule(Handler(), str(engine.config.folder), recursive=engine.config.recursive)
    last_display = None
    try:
        if observer is not None:
            observer.start()
        while not stop.is_set():
            wake.clear()
            plans = engine.preview()
            display = [p.model_dump(mode='json') for p in plans]
            if display != last_display:
                emit(display)
                last_display = display
            if apply:
                _, results = engine.apply(plans)
                if results:
                    emit(results)
                    if engine.config.notify:
                        from .macos import notify
                        try:
                            notify(sum(r['status']=='completed' for r in results))
                        except Exception:
                            log.warning('Notification failed')
            # Bounded waits let dashboard callers stop without waiting a full scan interval.
            remaining = interval
            while remaining > 0 and not stop.is_set():
                duration = min(.2, remaining)
                if wake.wait(duration):
                    break
                remaining -= duration
            stop.wait(max(.1, engine.config.stable_seconds))
    except KeyboardInterrupt:
        pass
    finally:
        if observer is not None and observer.is_alive():
            observer.stop()
            observer.join()
