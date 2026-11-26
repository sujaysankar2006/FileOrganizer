"""CLI entry point with dependency diagnostics available before installation."""
import sys

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'doctor':
        from aura.doctor import main
        raise SystemExit(main(sys.argv[2:]))
    try:
        from aura.cli import main
    except ImportError as exc:
        print(f'Aura startup dependency error: {exc}\nRun: python3 main.py doctor\nInstall: UV_CACHE_DIR="$PWD/.uv-cache" uv sync --extra test --extra heic',file=sys.stderr)
        raise SystemExit(1)
    raise SystemExit(main())
