"""PyInstaller entry point for Bungee.exe with crash logging."""
import os
from pathlib import Path
import traceback


def _log_crash(tb: str) -> None:
    try:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".bungee") / "Bungee"
        base.mkdir(parents=True, exist_ok=True)
        (base / "crash.log").write_text(tb, encoding="utf-8")
    except Exception:
        pass


if __name__ == "__main__":
    try:
        from bungee.ui import main

        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        _log_crash(traceback.format_exc())
        raise
