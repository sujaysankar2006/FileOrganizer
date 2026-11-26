from pathlib import Path
import pytest
from aura.models import Config
from aura.engine import Organizer
from aura.cli import main
from aura.macos import launchd_plist
import plistlib

@pytest.mark.parametrize('name,category', [
    ('IMG_123.JPG','Random Photos'),('photo.jpeg','Random Photos'),
    ('picture.png','Random Photos'),('picture.heic','Random Photos'),
    ('download.pdf','PDFs'),('installer.dmg','Installers'),
    ('disk.img','Installers'),('notes.txt','Documents'),
    ('Screenshot 2026.png','Screenshots')])
def test_type_mode_keeps_name_bytes_and_supports_undo(tmp_path,name,category):
    folder=tmp_path/'input';folder.mkdir()
    config=Config(folder=folder,state=tmp_path/'state',stable_seconds=0,mode='type')
    class NeverCall:
        def analyze(self,*args):raise AssertionError('Type mode must not use AI')
    engine=Organizer(config,NeverCall())
    source=folder/name;source.write_bytes(b'synthetic content')
    try:
        plans=engine.preview()
        assert plans[0].action=='move' and plans[0].analysis is None
        assert Path(plans[0].destination)==config.output/category/name
        assert source.exists() and not config.output.exists()
        session,result=engine.apply(plans)
        assert result[0]['status']=='completed'
        assert Path(plans[0].destination).read_bytes()==b'synthetic content'
        assert engine.undo(session=session)[0]['status']=='undone'
        assert source.read_bytes()==b'synthetic content'
    finally:engine.db.close()

def test_type_mode_retains_safety_and_duplicate_checks(tmp_path):
    folder=tmp_path/'input';folder.mkdir()
    for name,data in [('a.jpg',b'same'),('b.jpg',b'same'),('app.db',b'database'),('a.py',b'code'),('a.crdownload',b'partial')]:
        (folder/name).write_bytes(data)
    e=Organizer(Config(folder=folder,state=tmp_path/'state',mode='type',stable_seconds=0))
    try:
        plans={Path(p.source).name:p for p in e.preview()}
        assert plans['a.jpg'].action=='move'
        assert plans['b.jpg'].action=='duplicate'
        for name in ['app.db','a.py','a.crdownload']:assert plans[name].action=='review'
    finally:e.db.close()

def test_cli_type_mode_size_limit_is_configurable(tmp_path,capsys):
    folder=tmp_path/'input';folder.mkdir()
    p=folder/'installer.dmg';p.write_bytes(b'0123456789')
    args=['--folder',str(folder),'--state',str(tmp_path/'state'),'--mode','type','--stable-seconds','0','--apply']
    assert main(['organize',*args,'--max-bytes','5'])==0 and p.exists()
    assert main(['organize',*args,'--max-bytes','20'])==0 and not p.exists()

def test_launchd_preserves_type_mode(tmp_path):
    config=Config(folder=tmp_path,mode='type',max_bytes=2147483648)
    args=plistlib.loads(launchd_plist(config))['ProgramArguments']
    assert args[args.index('--mode')+1]=='type'
    assert args[args.index('--max-bytes')+1]=='2147483648'
