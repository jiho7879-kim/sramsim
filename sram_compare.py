#!/usr/bin/env python3
"""PrimeSim comparison CLI — uses the same YAML and TR settings as the GUI."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from sram_comparison.cli import main

if __name__ == "__main__":
    main()
