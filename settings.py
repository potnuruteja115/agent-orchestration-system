"""All writable data stays in one directory. Use a separate folder in tests."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = Path(os.getenv("LAB_DATA", ROOT / "runtime")).resolve()
DOCS = STATE / "documents"
DOCS.mkdir(parents=True, exist_ok=True)
