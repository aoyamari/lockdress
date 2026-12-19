"""Verify an overnight run from its files: python scripts/verify-run.py runs/<name> [--strict]  -> runs/<name>/verify.json
Logic lives in lockdress_py/verify_run.py (unit tested)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lockdress_py.verify_run import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
