import plistlib
from pathlib import Path
from aura.models import Config
from aura.macos import launchd_plist

def test_launchd_preview_is_safe(tmp_path):
    c=Config(folder=tmp_path,state=tmp_path/'state')
    result=plistlib.loads(launchd_plist(c))
    assert '--apply' not in result['ProgramArguments']
    assert result['RunAtLoad'] is False
    assert result['ProgramArguments'][2]=='watch'
    assert not list(tmp_path.iterdir())

def test_schedule_approval_and_config(tmp_path):
    c=Config(folder=tmp_path,state=tmp_path/'state',allow_icloud=True,recursive=True)
    result=plistlib.loads(launchd_plist(c,apply=True,interval=300,login=True))
    assert result['StartInterval']==300
    assert result['RunAtLoad'] is True
    assert '--apply' in result['ProgramArguments']
    assert '--allow-icloud' in result['ProgramArguments']
    assert result['ProgramArguments'][2]=='organize'
