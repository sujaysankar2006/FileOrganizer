"""Dependency diagnostics usable even before third-party packages are installed."""
from __future__ import annotations
import argparse
import importlib
import importlib.metadata
import json
import shutil
import sys
import urllib.request

PACKAGES = {
    'pydantic': ('pydantic', True), 'Pillow': ('PIL', True),
    'python-docx': ('docx', True), 'pypdf': ('pypdf', True),
    'watchdog': ('watchdog', True), 'pillow-heif': ('pillow_heif', False),
    'PyMuPDF': ('pymupdf', False), 'pytest': ('pytest', False),
}


def diagnose(check_ollama=False, model='gemma3:4b', check_codex=False):
    packages = {}
    for distribution, (module, required) in PACKAGES.items():
        try:
            importlib.import_module(module)
            packages[distribution] = {'status':'ok', 'version':importlib.metadata.version(distribution), 'required':required}
        except Exception as exc:
            packages[distribution] = {'status':'unavailable', 'error':str(exc), 'required':required}
    report = {'python':sys.executable, 'python_version':sys.version.split()[0],
              'packages':packages, 'tesseract':shutil.which('tesseract'),
              'ollama_executable':shutil.which('ollama'),
              'codex_executable':shutil.which('codex'),
              'install_command':'UV_CACHE_DIR="$PWD/.uv-cache" uv sync --extra test --extra heic',
              'core_ready':all(packages[p]['status']=='ok' for p in ('pydantic','Pillow'))}
    if check_ollama:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                raise ValueError('Local endpoint redirect refused')
        try:
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
            with opener.open('http://127.0.0.1:11434/api/tags',timeout=3) as response:
                payload=response.read(1_000_001)
            if len(payload)>1_000_000: raise ValueError('Response too large')
            models=[entry['name'] for entry in json.loads(payload).get('models',[])]
            report['ollama']={'status':'ok' if model in models else 'model_missing', 'requested_model':model, 'installed_models':models}
        except Exception as exc:
            report['ollama']={'status':'unavailable','error':str(exc)}
    if check_codex:
        try:
            from .codex_provider import check_codex as inspect_codex
            report['codex'] = inspect_codex()
        except Exception as exc:
            report['codex'] = {'status':'unavailable', 'error':str(exc)}
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description='Check Aura dependencies without scanning any files')
    parser.add_argument('--check-ollama',action='store_true')
    parser.add_argument('--check-codex',action='store_true')
    parser.add_argument('--model',default='gemma3:4b')
    args=parser.parse_args(argv)
    report=diagnose(args.check_ollama,args.model,args.check_codex)
    print(json.dumps(report,indent=2))
    return int(any(v['required'] and v['status']!='ok' for v in report['packages'].values()) or (args.check_ollama and report['ollama']['status']!='ok') or (args.check_codex and report['codex']['status']!='ok'))
