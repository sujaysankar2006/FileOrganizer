from pathlib import Path
import pytest
from aura.models import Config, Analysis
from aura.safety import Safety, SafetyError
from aura.classifier import classify, sanitize, unclear

def test_classification():
    assert classify(Path('a.JPG')) == 'Random Photos'
    assert classify(Path('a.pdf')) == 'PDFs'
    assert sanitize('../../Yellow / Flower') == 'Yellow_Flower'
    assert unclear('document(1)')
    assert not unclear('Machine_Learning_Notes')

def test_protection(tmp_path):
    s = Safety(Config(folder=tmp_path))
    p = tmp_path / 'x.txt'; p.write_text('hello')
    assert s.check(p) == p
    (tmp_path / '.git').mkdir()
    with pytest.raises(SafetyError): s.check(p)

def test_validation():
    with pytest.raises(ValueError):
        Analysis(file_type='image', category='../../escape', confidence=.9)

@pytest.mark.parametrize('marker', ['package.json', 'pyproject.toml', 'requirements.txt'])
def test_home_manifest_does_not_block_downloads(tmp_path, monkeypatch, marker):
    home = tmp_path / 'home'
    downloads = home / 'Downloads'
    downloads.mkdir(parents=True)
    (home / marker).write_text('{}')
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    source = downloads / 'sound.wav'
    source.write_bytes(b'synthetic audio')
    safety = Safety(Config(folder=downloads))
    assert safety.check(source) == source

@pytest.mark.parametrize('marker', ['.git', '.hg', '.svn'])
def test_home_repository_still_protected(tmp_path, monkeypatch, marker):
    home = tmp_path / 'home'
    downloads = home / 'Downloads'
    downloads.mkdir(parents=True)
    (home / marker).mkdir()
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    with pytest.raises(SafetyError, match='Programming project'):
        Safety(Config(folder=downloads))

@pytest.mark.parametrize('relative', ['Downloads', 'Downloads/project', 'projects/app/assets'])
def test_real_project_ancestors_still_protected(tmp_path, monkeypatch, relative):
    home = tmp_path / 'home'
    target = home / relative
    target.mkdir(parents=True)
    project = target if relative == 'Downloads' else target.parent
    (project / 'package.json').write_text('{}')
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    with pytest.raises(SafetyError, match='Programming project'):
        Safety(Config(folder=target))

def test_home_itself_remains_disallowed(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    with pytest.raises(SafetyError, match='not home'):
        Safety(Config(folder=home))
