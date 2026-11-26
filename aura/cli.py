from __future__ import annotations
import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
from .models import Config
from .database import Database
from .engine import Organizer
from .safety import SafetyError, no_symlinks

def emit(value):
    print(json.dumps(value, indent=2, default=str), flush=True)

def parser():
    p = argparse.ArgumentParser(description='Aura Smart Organizer — preview first, optional AI, recoverable moves')
    sub = p.add_subparsers(dest='command',required=True)
    doctor = sub.add_parser('doctor', help='Check installed dependencies and optional local AI')
    doctor.add_argument('--check-ollama', action='store_true')
    doctor.add_argument('--check-codex', action='store_true')
    doctor.add_argument('--model', default='gemma3:4b')
    for name in ['scan','preview','organize','watch','duplicates','history','review','undo','recover','status','start','stop']:
        s = sub.add_parser(name)
        s.add_argument('--folder',type=Path, required=name in {'scan','preview','organize','watch','duplicates','undo','recover','start'})
        s.add_argument('--state',type=Path,default=Path('.aura'),help='Use the same state directory for history, undo and service commands')
        s.add_argument('--provider',choices=['none','rules','ollama','codex'],default='none')
        s.add_argument('--mode',choices=['ai','type'],default='ai',help='type sorts by extension and preserves names without requiring AI')
        s.add_argument('--model',help='Ollama defaults to gemma3:4b; Codex uses its built-in default')
        s.add_argument('--allow-remote-file',type=Path,action='append',default=[],metavar='PATH',
                       help='Explicitly permit sending this file content to Codex, including any sensitive content; repeat per file, valid for this invocation only')
        s.add_argument('--ai-timeout',type=float,default=120)
        s.add_argument('--ai-retries',type=int,default=2)
        s.add_argument('--ai-min-interval',type=float,default=2)
        s.add_argument('--recursive',action='store_true')
        s.add_argument('--allow-icloud',action='store_true')
        s.add_argument('--stable-seconds',type=float,default=3)
        s.add_argument('--threshold',type=float,default=.85)
        s.add_argument('--max-bytes',type=int,default=100*1024*1024)
        s.add_argument('--ocr',action='store_true')
        s.add_argument('--notify',action='store_true')
        if name in {'organize','watch','start','undo','recover'}: s.add_argument('--apply',action='store_true')
        if name == 'watch':
            s.add_argument('--interval',type=int,default=60)
            s.add_argument('--watch-backend',choices=['auto','watchdog','polling'],default='auto')
        if name == 'start':
            s.add_argument('--approve-service',action='store_true')
            s.add_argument('--login',action='store_true')
            s.add_argument('--schedule-seconds',type=int)
        if name == 'undo':
            group=s.add_mutually_exclusive_group(required=True)
            group.add_argument('--last',action='store_true')
            group.add_argument('--session')
            group.add_argument('--id')
    return p

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == 'doctor':
        from .doctor import main as doctor_main
        return doctor_main(argv[1:])
    args = parser().parse_args(argv)
    db = None
    try:
        state = args.state.expanduser().absolute()
        no_symlinks(state)
        db = Database(state)
        no_symlinks(state/'aura.log')
        handler = RotatingFileHandler(state/'aura.log',maxBytes=1_000_000,backupCount=3)
        logging.basicConfig(level=logging.INFO,handlers=[handler],force=True)
        if args.command == 'review': emit(db.pending()); return 0
        if args.command == 'history': emit(db.rows()); return 0
        if args.command == 'status':
            rows=db.rows()
            emit({'pending_review':len(db.pending()),'operations':len(rows),'completed':sum(r['status']=='completed' for r in rows), 'needs_recovery':sum(r['status'] in {'prepared','linked','needs_recovery','undo_prepared','undo_linked'} for r in rows),'state':str(state),'default_mode':'dry-run'})
            if sys.platform == 'darwin':
                from .macos import service
                print(service('status',None))
            return 0
        if args.command == 'stop':
            from .macos import service
            print(service('stop',None)); return 0
        config = Config(**{k:getattr(args,k) for k in Config.model_fields if hasattr(args,k)})
        config.state = state
        if config.provider == 'codex' and args.command in {'watch','start'}:
            raise ValueError('Codex is foreground scan/preview/organize only; remote consent cannot be persisted in automation')
        from .providers import create_provider
        provider = create_provider(config)
        engine = Organizer(config, provider)
        db.close(); db = engine.db
        if args.command == 'start':
            if args.schedule_seconds is not None and args.schedule_seconds < 60: raise ValueError('Minimum schedule interval is 60 seconds')
            from .macos import service
            print(service('start',config,args.approve_service,args.apply,args.schedule_seconds,args.login)); return 0
        if args.command == 'watch':
            if args.interval < 1: raise ValueError('Interval must be positive')
            print('Watching approved folder. '+('MOVEMENT ENABLED' if args.apply else 'DRY RUN'),flush=True)
            from .watcher import watch
            watch(engine,args.apply,args.interval,emit,backend=args.watch_backend); return 0
        if args.command == 'recover':
            result = engine.recover() if args.apply else [r for r in db.rows() if engine.in_scope(r) and r['status'] in {'prepared','linked','needs_recovery','undo_prepared','undo_linked'}]
            emit(result)
            return int(args.apply and any(r['status']=='needs_recovery' for r in result))
        if args.command == 'undo':
            if args.apply:
                result=engine.undo(args.id,args.session,args.last); emit(result)
                return int(any(r['status']=='error' for r in result))
            rows=engine.undo_candidates(args.id,args.session,args.last)
            emit({'dry_run':True,'undo':rows}); return 0
        print('Scanning approved folder; waiting for file stability…',file=sys.stderr)
        plans=engine.preview()
        emit([p.model_dump(mode='json') for p in plans if args.command != 'duplicates' or p.action=='duplicate'])
        if args.command=='organize' and args.apply:
            session,result=engine.apply(plans)
            emit({'session':session,'results':result})
            if config.notify:
                from .macos import notify
                try: notify(sum(r['status']=='completed' for r in result))
                except Exception: logging.warning('Notification failed')
            return int(any(r['status']=='error' for r in result))
        return 0
    except (Exception,) as exc:
        print(f'Aura: {exc}',file=sys.stderr)
        return 1
    finally:
        if db: db.close()

if __name__ == '__main__':
    raise SystemExit(main())
