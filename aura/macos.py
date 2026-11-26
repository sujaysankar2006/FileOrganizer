from __future__ import annotations
import os
import plistlib
import subprocess
import sys
from pathlib import Path

LABEL = 'local.aura.smart-organizer'

def notify(count):
    if sys.platform == 'darwin' and count:
        subprocess.run(['/usr/bin/osascript','-e',f'display notification "Organized {int(count)} files" with title "Aura Smart Organizer"'], capture_output=True, timeout=5)

def launchd_plist(config, apply=False, interval=None, login=False):
    if config.provider == 'codex' or config.allow_remote_file:
        raise ValueError('Remote file consent cannot be persisted in background automation')
    args = [sys.executable, str(Path(__file__).resolve().parents[1]/'main.py'),
            'organize' if interval else 'watch','--folder',str(config.folder),'--state',str(config.state),
            '--provider',config.provider,'--mode',config.mode,'--stable-seconds',str(config.stable_seconds),
            '--threshold',str(config.threshold),'--max-bytes',str(config.max_bytes)]
    if config.model: args.extend(['--model',config.model])
    args.extend(['--ai-timeout',str(config.ai_timeout),'--ai-retries',str(config.ai_retries),
                 '--ai-min-interval',str(config.ai_min_interval)])
    for enabled, flag in [(apply,'--apply'),(config.recursive,'--recursive'),(config.allow_icloud,'--allow-icloud'),(config.ocr,'--ocr'),(config.notify,'--notify')]:
        if enabled: args.append(flag)
    spec = {'Label':LABEL,'ProgramArguments':args,'WorkingDirectory':str(config.state),
            'RunAtLoad':bool(login), 'ProcessType':'Background', 'LowPriorityIO':True,
            'StandardOutPath':str(config.state/'service.log'),'StandardErrorPath':str(config.state/'service-error.log')}
    if interval: spec['StartInterval'] = interval
    return plistlib.dumps(spec)

def service(action, config, approve=False, apply=False, interval=None, login=False):
    if sys.platform != 'darwin': raise ValueError('launchd is macOS-only')
    target = f'gui/{os.getuid()}/{LABEL}'
    if action == 'status':
        return subprocess.run(['/bin/launchctl','print',target], capture_output=True,text=True).stdout or 'Service not loaded'
    if action == 'stop':
        r = subprocess.run(['/bin/launchctl','bootout',target],capture_output=True,text=True)
        if r.returncode: raise ValueError(r.stderr.strip())
        return 'Stopped. Login plist remains; remove it manually to disable login startup.'
    content = launchd_plist(config,apply,interval,login)
    if not approve:
        return content.decode() + '\nPreview only. --approve-service is required to install and start.'
    from .safety import no_symlinks
    path = (Path.home()/'Library'/'LaunchAgents'/f'{LABEL}.plist') if login else config.state/f'{LABEL}.plist'
    no_symlinks(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream: stream.write(content)
    r = subprocess.run(['/bin/launchctl','bootstrap',f'gui/{os.getuid()}',str(path)], capture_output=True,text=True)
    if r.returncode: raise ValueError('Plist saved but bootstrap failed: '+r.stderr.strip())
    if not interval and not login:
        subprocess.run(['/bin/launchctl','kickstart',target],check=True,capture_output=True,text=True)
    return f'Service installed: {path}'
