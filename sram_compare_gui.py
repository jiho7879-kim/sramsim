#!/usr/bin/env python3
"""Launch the optional PySide6 desktop UI; CLI works without PySide6 installed."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
try:
    from gui.main_window import main
except ImportError as exc:
    if exc.name and exc.name.startswith("PySide6"):
        raise SystemExit("PySide6 is required for the GUI: python -m pip install PySide6") from exc
    raise
if __name__ == "__main__":
    raise SystemExit(main())
