"""First-run helper. Create a project-only virtual environment and launch the lab."""

import os
import subprocess
import sys
import venv
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    if sys.version_info < (3, 11):
        raise SystemExit("Install Python 3.11 or 3.12 first.")
    folder = root / ".venv"
    exe = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    marker = folder / "installed-requirements.txt"
    requirements = (root / "requirements.txt").read_bytes()
    if not exe.exists():
        print("Creating a virtual environment in the project folder...", flush=True)
        venv.create(folder, with_pip=True)
    if not marker.exists() or marker.read_bytes() != requirements:
        print(
            "Installing Python packages. Internet is needed for this first run.",
            flush=True,
        )
        subprocess.run(
            [str(exe), "-m", "pip", "install", "-r", "requirements.txt"],
            cwd=root,
            check=True,
        )
        marker.write_bytes(requirements)
    try:
        return subprocess.call([str(exe), "run.py", *sys.argv[1:]], cwd=root)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
