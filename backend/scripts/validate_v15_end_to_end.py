"""Compatibility command: execute current isolated regression tests, with no live database writes."""

import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    root = Path(__file__).resolve()
    while not (root / "pytest.ini").exists():
        root = root.parent
    raise SystemExit(
        subprocess.call([sys.executable, "-m", "pytest", "backend/tests", "-q"], cwd=root)
    )
