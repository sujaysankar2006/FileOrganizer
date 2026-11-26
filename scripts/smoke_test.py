"""Run the real CLI end to end against a fresh, disposable synthetic folder."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import tempfile
import wave

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix='aura-smoke-') as temporary:
        directory = Path(temporary).resolve()
        folder = directory / 'input'
        folder.mkdir()
        state = directory / 'state'
        source = folder / 'Synthetic_Tone.wav'
        with wave.open(str(source), 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(8000)
            wav.writeframes(b'\x00\x00' * 800)
        original = hashlib.sha256(source.read_bytes()).hexdigest()
        commands = []

        def run(command, *flags, folder_arg=True):
            args = [sys.executable, str(ROOT / 'main.py'), command, '--state', str(state)]
            if folder_arg:
                args.extend(['--folder', str(folder), '--stable-seconds', '0'])
            result = subprocess.run(args + list(flags), capture_output=True, text=True, timeout=30)
            if result.returncode:
                raise RuntimeError(f'{command} failed: {result.stderr}\n{result.stdout}')
            commands.append(command)
            return result.stdout

        plans = json.loads(run('preview'))
        assert source.exists() and plans[0]['action'] == 'move'
        assert not (folder / 'Organized').exists()
        run('organize', '--apply')
        destination = folder / 'Organized' / 'Audio' / source.name
        assert destination.exists() and not source.exists()
        assert hashlib.sha256(destination.read_bytes()).hexdigest() == original
        duplicate = folder / 'Duplicate.wav'
        duplicate.write_bytes(destination.read_bytes())
        assert json.loads(run('duplicates'))[0]['action'] == 'duplicate'
        history = json.loads(run('history', folder_arg=False))
        assert history[0]['status'] == 'completed'
        run('undo', '--last', '--apply')
        assert source.exists() and not destination.exists()
        assert hashlib.sha256(source.read_bytes()).hexdigest() == original
        run('status', folder_arg=False)
        print(json.dumps({'status': 'passed', 'commands': commands,
                          'integrity_verified': True, 'undo_verified': True,
                          'personal_files_accessed': False, 'fixtures': 'temporary synthetic WAV only'}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
