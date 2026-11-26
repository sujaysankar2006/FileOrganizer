import builtins
import threading
import time
from pathlib import Path
from aura.models import Config
from aura.engine import Organizer
from aura.watcher import watch
from aura.doctor import diagnose


def test_undo_last_scoped_to_folder(tmp_path):
    engines=[]
    for name in ['first','second']:
        folder=tmp_path/name;folder.mkdir()
        e=Organizer(Config(folder=folder,state=tmp_path/'state',stable_seconds=0))
        (folder/'a.mp3').write_bytes(name.encode())
        e.apply(e.preview());engines.append(e)
    assert engines[0].undo(last=True)[0]['status']=='undone'
    assert (tmp_path/'first'/'a.mp3').exists()
    assert not (tmp_path/'second'/'a.mp3').exists()
    for e in engines:e.db.close()


def test_recovery_scoped_to_folder(tmp_path,monkeypatch):
    folder=tmp_path/'first';folder.mkdir()
    e=Organizer(Config(folder=folder,state=tmp_path/'state',stable_seconds=0))
    (folder/'a.mp3').write_bytes(b'content')
    original=e.db.update
    def fail(operation,status,*args,**kwargs):
        if status=='linked':raise RuntimeError('interrupted')
        return original(operation,status,*args,**kwargs)
    monkeypatch.setattr(e.db,'update',fail)
    e.apply(e.preview())
    other=tmp_path/'second';other.mkdir()
    e2=Organizer(Config(folder=other,state=tmp_path/'state',stable_seconds=0))
    assert e2.recover()==[]
    assert e.db.rows()[0]['status']=='needs_recovery'
    e.db.close();e2.db.close()


def test_missing_watchdog_uses_polling(tmp_path,monkeypatch):
    original=builtins.__import__
    def importing(name,*args,**kwargs):
        if name.startswith('watchdog'):raise ModuleNotFoundError('watchdog unavailable')
        return original(name,*args,**kwargs)
    monkeypatch.setattr(builtins,'__import__',importing)
    folder=tmp_path/'input';folder.mkdir()
    stop=threading.Event();outputs=[];errors=[]
    def worker():
        e=Organizer(Config(folder=folder,state=tmp_path/'state',stable_seconds=0))
        def emit(rows):
            outputs.extend(rows)
            if any(row.get('status')=='completed' for row in rows):stop.set()
        try:watch(e,apply=True,interval=.1,emit=emit,stop_event=stop)
        except Exception as exc:errors.append(exc)
        finally:e.db.close()
    thread=threading.Thread(target=worker);thread.start()
    try:
        time.sleep(.15)
        (folder/'audio.mp3').write_bytes(b'synthetic sound')
        assert stop.wait(5)
    finally:
        stop.set();thread.join(3)
    assert not thread.is_alive() and not errors
    assert any(row.get('watch_backend')=='polling' for row in outputs)
    assert (folder/'Organized'/'Audio'/'audio.mp3').read_bytes()==b'synthetic sound'


def test_doctor_reports_missing_packages(monkeypatch):
    import aura.doctor as doctor
    original=doctor.importlib.import_module
    def importing(name):
        if name=='pypdf':raise ModuleNotFoundError('pypdf absent')
        return original(name)
    monkeypatch.setattr(doctor.importlib,'import_module',importing)
    report=diagnose()
    assert report['packages']['pypdf']['status']=='unavailable'
    assert 'uv sync' in report['install_command']
