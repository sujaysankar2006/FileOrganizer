import os
import threading
from pathlib import Path
import pytest
from aura.models import Config
from aura.engine import Organizer
from aura.safety import Safety, SafetyError
from aura.cli import main
from test_engine import engine

def test_symlink_and_hidden_and_database(tmp_path):
    e=engine(tmp_path)
    p=e.config.folder/'file.mp3'; p.write_bytes(b'content')
    link=e.config.folder/'link.mp3'; link.symlink_to(p)
    hidden=e.config.folder/'.hidden'; hidden.write_bytes(b'content')
    db=e.config.folder/'app.sqlite3'; db.write_bytes(b'content')
    for path in [link,hidden,db]:
        with pytest.raises(SafetyError): e.safety.check(path)

def test_output_symlink(tmp_path):
    e=engine(tmp_path)
    p=e.config.folder/'file.mp3'; p.write_bytes(b'content')
    other=tmp_path/'other'; other.mkdir()
    plans=e.preview()
    e.config.output.symlink_to(other,target_is_directory=True)
    assert e.apply(plans)[1][0]['status']=='error'
    assert not list(other.iterdir()) and p.exists()

def test_permission_error(tmp_path,monkeypatch):
    e=engine(tmp_path)
    p=e.config.folder/'file.mp3'; p.write_bytes(b'content')
    plans=e.preview()
    def denied(*args,**kwargs): raise PermissionError('Denied')
    monkeypatch.setattr(os,'link',denied)
    assert e.apply(plans)[1][0]['status']=='error'
    assert p.exists()
    assert e.recover()[0]['status']=='aborted'

def test_crash_after_source_removed(tmp_path,monkeypatch):
    e=engine(tmp_path)
    p=e.config.folder/'file.mp3'; p.write_bytes(b'content')
    original=e.db.update
    def fail(op,status,*args,**kwargs):
        if status=='completed': raise RuntimeError('Crash')
        return original(op,status,*args,**kwargs)
    monkeypatch.setattr(e.db,'update',fail)
    e.apply(e.preview())
    monkeypatch.setattr(e.db,'update',original)
    assert not p.exists()
    assert e.recover()[0]['status']=='completed'
    assert e.undo(last=True)[0]['status']=='undone'

def test_concurrent_duplicate_events(tmp_path):
    e=engine(tmp_path)
    p=e.config.folder/'file.mp3'; p.write_bytes(b'content')
    plans=e.preview(); results=[]
    def worker():
        worker_engine=Organizer(e.config)
        try: results.extend(worker_engine.apply(plans)[1])
        finally: worker_engine.db.close()
    threads=[threading.Thread(target=worker) for _ in range(2)]
    for t in threads:t.start()
    for t in threads:t.join()
    assert sum(r['status']=='completed' for r in results)==1
    assert len(list((e.config.output/'Audio').iterdir()))==1

def test_active_download_and_recent(tmp_path):
    e=engine(tmp_path)
    p=e.config.folder/'a.crdownload'; p.write_bytes(b'partial')
    assert e.preview()[0].action=='review'
    p.rename(e.config.folder/'a.mp3')
    e.config.stable_seconds=30
    assert e.preview()[0].action=='review'

def test_cli_preview_apply_undo(tmp_path,capsys):
    folder=tmp_path/'input';folder.mkdir()
    p=folder/'a.mp3';p.write_bytes(b'content')
    args=['--folder',str(folder),'--state',str(tmp_path/'state'),'--stable-seconds','0']
    assert main(['organize',*args])==0 and p.exists()
    assert main(['organize',*args,'--apply'])==0 and not p.exists()
    assert main(['undo',*args,'--last'])==0 and not p.exists()
    assert main(['undo',*args,'--last','--apply'])==0 and p.exists()

def test_recursive_exclusions(tmp_path):
    e=engine(tmp_path);e.config.recursive=True
    project=e.config.folder/'project';project.mkdir();(project/'package.json').write_text('{}')
    (project/'photo.jpg').write_bytes(b'photo')
    normal=e.config.folder/'normal';normal.mkdir();(normal/'a.mp3').write_bytes(b'audio')
    assert [Path(p.source).name for p in e.preview()]==['a.mp3']

def test_cloud_metadata_requires_approval(tmp_path,monkeypatch):
    e=engine(tmp_path)
    p=e.config.folder/'a.mp3';p.write_bytes(b'data')
    monkeypatch.setattr(os,'listxattr',lambda path:['com.apple.fileprovider.test'],raising=False)
    with pytest.raises(SafetyError): e.safety.check(p)
    e.config.allow_icloud=True
    assert e.safety.check(p)==p

def test_review_persisted(tmp_path):
    e=engine(tmp_path)
    p=e.config.folder/'unknown.pdf';p.write_bytes(b'corrupt')
    e.preview()
    assert e.db.pending()[0]['source']==str(p)

def test_modified_destination_blocks_undo(tmp_path):
    e=engine(tmp_path)
    p=e.config.folder/'a.mp3';p.write_bytes(b'original')
    _,results=e.apply(e.preview())
    target=Path(results[0]['destination']);target.write_bytes(b'edited')
    assert e.undo(last=True)[0]['status']=='error'
    assert target.read_bytes()==b'edited' and not p.exists()

def test_undo_crash_preserves_both(tmp_path,monkeypatch):
    e=engine(tmp_path)
    p=e.config.folder/'a.mp3';p.write_bytes(b'original')
    e.apply(e.preview())
    original=e.db.update
    def fail(operation,status,*args,**kwargs):
        if status=='undo_linked':raise RuntimeError('interrupt undo')
        return original(operation,status,*args,**kwargs)
    monkeypatch.setattr(e.db,'update',fail)
    assert e.undo(last=True)[0]['status']=='error'
    assert e.recover()[0]['status']=='needs_recovery'
    assert p.read_bytes()==b'original'
    assert (e.config.output/'Audio'/'a.mp3').read_bytes()==b'original'
