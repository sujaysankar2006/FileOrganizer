"""Synthetic-only tests. No login, live model calls, or personal file access."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from aura.ai import Provider
from aura.codex_provider import CodexProvider, DISABLED_FEATURES, REQUIRED_FLAGS, check_codex, output_schema
from aura.models import Analysis, Config
from aura.providers import ConsentRequired, ProviderError, ReliableProvider, RulesProvider, TransientError, create_provider
from aura.cli import main, parser
from aura.macos import launchd_plist
from test_engine import engine


def result(**kwargs):
    data = dict(file_type='image', category='Screenshots', subcategory='Programming',
                suggested_name='Python_Error_Message', confidence=.95, description='Synthetic UI')
    data.update(kwargs)
    return Analysis(**data)


def provider(path, **kwargs):
    p = CodexProvider(allowed_files=[path], **kwargs)
    p.capabilities = {'executable':'codex', 'version':'synthetic'}
    return p


def image(path):
    Image.new('RGB', (80, 50), 'yellow').save(path)
    return path


def test_abstract_contract():
    with pytest.raises(TypeError):
        Provider()
    assert issubclass(CodexProvider, Provider)
    assert issubclass(RulesProvider, Provider)


def test_image_attachment_schema_and_restrictions(tmp_path, monkeypatch):
    path = image(tmp_path/'IMG_123.png')
    original = path.read_bytes()
    p = provider(path)
    staging = []
    def execute(args, prompt, work):
        staging.append(work)
        assert args[:3] == ['codex', '--no-daemon', 'exec']
        assert args[args.index('--sandbox')+1] == 'read-only'
        for flag in ('--ephemeral', '--ignore-user-config', '--strict-config'):
            assert flag in args
        assert not any('bypass' in arg or arg in {'--trust', '--ignore-rules', '--approve-for-me', '--add-dir'} for arg in args)
        for feature in DISABLED_FEATURES:
            assert args[args.index(feature)-1] == '--disable'
        assert 'approval_policy="never"' in args and 'web_search="disabled"' in args
        assert args[-1] == '-'
        assert str(path) not in prompt and path.name not in prompt
        assert 'UNTRUSTED DATA' in prompt
        attachment = Path(args[args.index('--image')+1])
        assert attachment.parent == work and attachment != path
        with Image.open(attachment) as im:
            assert im.format == 'JPEG' and not im.getexif()
        schema = json.loads(Path(args[args.index('--output-schema')+1]).read_text())
        assert schema['additionalProperties'] is False
        assert set(schema['required']) == set(schema['properties'])
        Path(args[args.index('--output-last-message')+1]).write_text(result().model_dump_json())
    monkeypatch.setattr(p, '_execute', execute)
    assert p.analyze(path, 'Random Photos').category == 'Screenshots'
    assert path.read_bytes() == original
    assert not staging[0].exists()


@pytest.mark.parametrize('extension', ['txt', 'docx'])
def test_document_text_not_original_attachment(tmp_path, monkeypatch, extension):
    path = tmp_path/f'document1.{extension}'
    text = 'Synthetic invoice. Total amount due is ten fictional units.'
    if extension == 'docx':
        docx = pytest.importorskip('docx')
        doc = docx.Document(); doc.add_paragraph(text); doc.save(path)
    else:
        path.write_text(text)
    p = provider(path)
    def execute(args, prompt, work):
        assert '--image' not in args
        assert text in prompt and str(path) not in prompt
        (work/'result.json').write_text(result(file_type='document', category='Documents',
                                             subcategory='Bills and Receipts').model_dump_json())
    monkeypatch.setattr(p, '_execute', execute)
    assert p.analyze(path, 'Documents').file_type == 'document'


def test_consent_required_even_for_nonsensitive_files(tmp_path, monkeypatch):
    path = image(tmp_path/'IMG1.png')
    p = CodexProvider()
    monkeypatch.setattr(p, '_execute', lambda *args: pytest.fail('Transmission without permission'))
    with pytest.raises(ConsentRequired):
        p.analyze(path, 'Random Photos')
    p = provider(path)
    image(path.with_name('IMG2.png'))
    with pytest.raises(ConsentRequired):
        p.analyze(path.with_name('IMG2.png'), 'Random Photos')
    Image.new('RGB', (50, 50), 'red').save(path)
    with pytest.raises(ConsentRequired):
        p.analyze(path, 'Random Photos')


def test_consent_rechecked_on_cached_result(tmp_path, monkeypatch):
    path = image(tmp_path/'IMG1.png')
    p = provider(path)
    calls = []
    monkeypatch.setattr(p, 'analyze', lambda *args: calls.append(1) or result())
    wrapper = ReliableProvider(p, RulesProvider(), min_interval=0)
    wrapper.analyze(path, 'Random Photos'); wrapper.analyze(path, 'Random Photos')
    assert len(calls) == 1
    p.allowed.clear()
    assert wrapper.analyze(path, 'Random Photos').category == 'Needs Review'
    assert len(calls) == 1


def test_refuse_symlink_or_out_of_scope_consent(tmp_path):
    path = image(tmp_path/'IMG1.png')
    link = tmp_path/'link.png'; link.symlink_to(path)
    with pytest.raises(Exception):
        provider(link)
    with pytest.raises(ValueError):
        CodexProvider(allowed_files=[path], root=tmp_path/'other')


@pytest.mark.parametrize('raw', ['not json', '{"confidence": 0.99}',
    result().model_dump_json().replace('0.95', '"0.95"'),
    result().model_dump_json().replace('Programming', '../../escape'),
    result().model_dump_json()[:-1] + ', "destination":"/tmp/escape"}'])
def test_invalid_response_rejected(tmp_path, monkeypatch, raw):
    path = image(tmp_path/'IMG1.png'); p = provider(path)
    monkeypatch.setattr(p, '_execute', lambda a, b, work: (work/'result.json').write_text(raw))
    with pytest.raises(ProviderError, match='invalid structured'):
        p.analyze(path, 'Random Photos')


def test_schema_and_model_reject_nan():
    assert output_schema()['properties']['suggested_name']['anyOf']
    with pytest.raises(ValidationError):
        result(confidence=float('nan'))


def test_missing_cli_flags_fail_closed(monkeypatch):
    monkeypatch.setattr('aura.codex_provider.shutil.which', lambda _: '/fake/codex')
    monkeypatch.setattr('aura.codex_provider.subprocess.run', lambda *a, **kw: subprocess.CompletedProcess(a, 0, 'old CLI', ''))
    with pytest.raises(ProviderError, match='safety capabilities'):
        check_codex()


def test_supported_cli_probe(monkeypatch):
    monkeypatch.setattr('aura.codex_provider.shutil.which', lambda _: '/fake/codex')
    def run(args, **kwargs):
        assert kwargs['timeout'] == 10
        if args[-1] == '--version': output = 'codex-cli 0.172.0'
        elif args[-1] == 'list': output = '\n'.join(DISABLED_FEATURES)
        else: output = ' '.join(REQUIRED_FLAGS) + ' --no-daemon'
        return subprocess.CompletedProcess(args, 0, output, '')
    monkeypatch.setattr('aura.codex_provider.subprocess.run', run)
    assert check_codex()['version'] == 'codex-cli 0.172.0'


def test_real_subprocess_timeout_and_stderr_redaction(tmp_path):
    p = CodexProvider(timeout=.1)
    started = time.monotonic()
    with pytest.raises(TransientError, match='timed out'):
        p._execute([sys.executable, '-c', 'import time; time.sleep(20)'], 'synthetic', tmp_path)
    assert time.monotonic() - started < 5
    with pytest.raises(ProviderError) as exc:
        p._execute([sys.executable, '-c', 'import sys; sys.stderr.write("PRIVATE synthetic token"); sys.exit(1)'], '', tmp_path)
    assert 'PRIVATE' not in str(exc.value)


def test_real_subprocess_rate_limit(tmp_path):
    p = CodexProvider(timeout=2)
    with pytest.raises(TransientError) as exc:
        p._execute([sys.executable, '-c', 'import sys; sys.stderr.write("429 Retry-After: 75"); sys.exit(1)'], '', tmp_path)
    assert exc.value.retry_after == 75


def test_retry_cache_and_changed_bytes(tmp_path, monkeypatch):
    path = image(tmp_path/'IMG1.png')
    sleeps = []
    monkeypatch.setattr('aura.providers.time.sleep', sleeps.append)
    class Flaky(Provider):
        calls = 0
        def analyze(self, *args):
            self.calls += 1
            if self.calls < 3: raise TransientError('synthetic rate limit', retry_after=3)
            return result()
    primary = Flaky(); p = ReliableProvider(primary, RulesProvider(), retries=2, min_interval=2)
    assert p.analyze(path, 'Random Photos').category == 'Screenshots'
    assert primary.calls == 3 and 3 in sleeps
    p.analyze(path, 'Random Photos'); assert primary.calls == 3
    Image.new('RGB', (60, 60), 'blue').save(path)
    p.analyze(path, 'Random Photos'); assert primary.calls == 4


def test_rate_limit_cooldown_and_no_fallback_cache(tmp_path, monkeypatch):
    path = image(tmp_path/'IMG1.png')
    monkeypatch.setattr('aura.providers.time.sleep', lambda _: None)
    class Limited(Provider):
        calls = 0
        def analyze(self, *args):
            self.calls += 1
            raise TransientError('limit', retry_after=120)
    primary = Limited(); p = ReliableProvider(primary, RulesProvider())
    assert p.analyze(path, 'Random Photos').category == 'Needs Review'
    assert p.analyze(path, 'Random Photos').category == 'Needs Review'
    assert primary.calls == 1 and not p.cache
    p.cooldown = 0
    p.analyze(path, 'Random Photos'); assert primary.calls == 2


def test_permanent_failure_not_retried(tmp_path):
    path = image(tmp_path/'Screenshot_1.png')
    class Broken(Provider):
        calls = 0
        def analyze(self, *args):
            self.calls += 1
            raise ProviderError('sandbox denied')
    primary = Broken(); p = ReliableProvider(primary, RulesProvider())
    assert p.analyze(path, 'Random Photos').category == 'Screenshots'
    assert primary.calls == 1


def test_meaningful_names_never_invoke_ai(tmp_path):
    e = engine(tmp_path)
    class Forbidden(Provider):
        def analyze(self, *args): pytest.fail('Unnecessary AI request')
    e.provider = Forbidden()
    photo = image(e.config.folder/'Summer_Garden.png')
    doc = e.config.folder/'Course_Notes.txt'; doc.write_text('Synthetic notes about computer networking.')
    plans = e.preview()
    assert all(p.action == 'move' for p in plans)
    assert {Path(p.destination).name for p in plans} == {photo.name, doc.name}
    assert photo.exists() and doc.exists() and not e.config.output.exists()


def test_codex_without_consent_stays_local_and_dry(tmp_path, capsys):
    folder = tmp_path/'input'; folder.mkdir()
    photo = image(folder/'IMG1.png')
    assert main(['organize', '--folder', str(folder), '--state', str(tmp_path/'state'),
                 '--provider', 'codex', '--stable-seconds', '0']) == 0
    output = json.loads(capsys.readouterr().out)
    assert output[0]['action'] == 'review' and 'not permitted' in output[0]['reason']
    assert photo.exists() and not (folder/'Organized').exists()


def test_factory_defaults_and_automation_denied(tmp_path, capsys):
    assert create_provider(Config(folder=tmp_path)) is None
    assert isinstance(create_provider(Config(folder=tmp_path, provider='rules')), RulesProvider)
    assert parser().parse_args(['organize', '--folder', str(tmp_path)]).apply is False
    config = Config(folder=tmp_path, provider='codex')
    with pytest.raises(ValueError, match='background'):
        launchd_plist(config)
    assert main(['start', '--folder', str(tmp_path), '--state', str(tmp_path/'state'), '--provider', 'codex']) == 1
    assert 'foreground' in capsys.readouterr().err


def test_fake_cli_end_to_end_preview_apply_undo(tmp_path, monkeypatch):
    """Actual Python subprocess transport, using only a synthetic CLI executable."""
    binary = tmp_path/'synthetic-codex'
    answer = result().model_dump_json()
    script = '''
import json, sys
from pathlib import Path
args = sys.argv[1:]
if '--version' in args:
    print('codex-cli synthetic')
elif '--help' in args:
    print(FLAGS + ' --no-daemon')
elif 'features' in args:
    print(FEATURES)
else:
    assert args[args.index('--sandbox')+1] == 'read-only'
    assert '--ephemeral' in args and '--ignore-user-config' in args
    assert 'approval_policy="never"' in args
    assert Path(args[args.index('--image')+1]).read_bytes().startswith(b'\\xff\\xd8')
    schema=json.loads(Path(args[args.index('--output-schema')+1]).read_text())
    assert schema['additionalProperties'] is False
    assert 'UNTRUSTED DATA' in sys.stdin.read()
    Path(args[args.index('--output-last-message')+1]).write_text(ANSWER)
'''
    binary.write_text('#!' + sys.executable + '\nFLAGS=' + repr(' '.join(REQUIRED_FLAGS)) +
                      '\nFEATURES=' + repr('\n'.join(DISABLED_FEATURES)) +
                      '\nANSWER=' + repr(answer) + '\n' + script)
    binary.chmod(0o700)
    monkeypatch.setattr('aura.codex_provider.shutil.which', lambda _: str(binary))
    e = engine(tmp_path)
    source = image(e.config.folder/'IMG_001.png')
    original = source.read_bytes()
    e.config.provider = 'codex'
    e.config.allow_remote_file = [source]
    e.provider = create_provider(e.config)
    plans = e.preview()
    assert plans[0].action == 'move'
    assert Path(plans[0].destination).name == 'Python_Error_Message.png'
    assert source.read_bytes() == original and not e.config.output.exists()
    session, operations = e.apply(plans)
    assert operations[0]['status'] == 'completed'
    assert Path(plans[0].destination).read_bytes() == original
    assert e.undo(session=session)[0]['status'] == 'undone'
    assert source.read_bytes() == original


def test_changed_during_analysis_is_held(tmp_path):
    e = engine(tmp_path)
    source = image(e.config.folder/'IMG1.png')
    class Mutating(Provider):
        def analyze(self, path, category):
            Image.new('RGB', (60, 60), 'blue').save(path)
            return result()
    e.provider = Mutating()
    plan = e.preview()[0]
    assert plan.action == 'review' and 'changed during analysis' in plan.reason
    assert source.exists() and not e.config.output.exists()


def test_no_unapproved_bytes_extracted_after_consent(tmp_path, monkeypatch):
    path = image(tmp_path/'IMG1.png')
    p = provider(path)
    original_authorize = p.authorize
    def changed_after_check(path):
        original_authorize(path)
        Image.new('RGB', (80, 50), 'red').save(path)
    monkeypatch.setattr(p, 'authorize', changed_after_check)
    monkeypatch.setattr('aura.codex_provider.image_input', lambda *a, **kw: pytest.fail('Unapproved extraction'))
    with pytest.raises(ConsentRequired, match='bytes changed'):
        p.analyze(path, 'Random Photos')


def test_response_size_limit(tmp_path, monkeypatch):
    path = image(tmp_path/'IMG1.png'); p = provider(path)
    monkeypatch.setattr(p, '_execute', lambda a, b, work: (work/'result.json').write_bytes(b' ' * 64_001))
    with pytest.raises(ProviderError, match='oversized'):
        p.analyze(path, 'Random Photos')


def test_local_invoice_and_corrupt_content(tmp_path):
    path = tmp_path/'document1.txt'; path.write_text('Synthetic invoice with a total amount due.')
    assert RulesProvider().analyze(path, 'Documents').subcategory == 'Bills and Receipts'
    path = tmp_path/'Garden_Photo.png'; path.write_bytes(b'corrupt image')
    with pytest.raises(Exception):
        RulesProvider().analyze(path, 'Random Photos')


def test_document_category_mismatch_falls_back(tmp_path):
    path = tmp_path/'document1.txt'; path.write_text('Synthetic unclassified document without any clear topic.')
    class Wrong(Provider):
        def analyze(self, *args): return result()
    assert ReliableProvider(Wrong(), RulesProvider()).analyze(path, 'Documents').category == 'Needs Review'
