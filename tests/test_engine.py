import pytest
from aura.models import Config
from aura.engine import Organizer

def engine(tmp_path):
    folder = tmp_path / 'input'; folder.mkdir()
    return Organizer(Config(folder=folder,state=tmp_path/'state',stable_seconds=0))

def test_dry_move_collision_undo(tmp_path):
    e = engine(tmp_path)
    p = e.config.folder/'song.mp3'; p.write_bytes(b'fake audio')
    plans = e.preview()
    assert p.exists() and not e.config.output.exists()
    target = e.config.output/'Audio'/'song.mp3'
    target.parent.mkdir(parents=True); target.write_bytes(b'existing')
    session, result = e.apply(plans)
    assert result[0]['status'] == 'completed'
    assert target.read_bytes() == b'existing'
    assert not p.exists()
    assert e.undo(session=session)[0]['status'] == 'undone'
    assert p.read_bytes() == b'fake audio'

def test_duplicate_and_stale(tmp_path):
    e = engine(tmp_path)
    a = e.config.folder/'a.mp3'; a.write_bytes(b'same')
    b = e.config.folder/'b.mp3'; b.write_bytes(b'same')
    plans = e.preview()
    assert [p.action for p in plans] == ['move','duplicate']
    a.write_bytes(b'changed')
    assert e.apply(plans)[1][0]['status'] == 'error'
    assert a.exists() and b.exists()

def test_recovery_retains_both(tmp_path, monkeypatch):
    e = engine(tmp_path)
    p = e.config.folder/'a.mp3'; p.write_bytes(b'content')
    original = e.db.update
    def fail(op,status,*args,**kwargs):
        if status == 'linked': raise RuntimeError('simulated crash')
        return original(op,status,*args,**kwargs)
    monkeypatch.setattr(e.db,'update',fail)
    assert e.apply(e.preview())[1][0]['status'] == 'error'
    assert p.exists()
    assert e.recover()[0]['status'] == 'needs_recovery'
    assert p.exists()

def test_undo_changed_and_occupied(tmp_path):
    e = engine(tmp_path)
    p = e.config.folder/'a.mp3'; p.write_bytes(b'content')
    _, result = e.apply(e.preview())
    p.write_bytes(b'new')
    assert e.undo(last=True)[0]['status'] == 'error'
    assert p.read_bytes() == b'new'

def test_no_ai_holds_images(tmp_path):
    e = engine(tmp_path)
    p=e.config.folder/'img.jpg'; p.write_bytes(b'corrupt')
    assert e.preview()[0].action == 'review'
    assert not e.apply(e.preview())[1]
