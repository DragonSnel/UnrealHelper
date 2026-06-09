#!/usr/bin/env python3
"""
UnrealHelper — launcher
========================
    python run.py

Checks dependencies, then starts the desktop app.
"""

import sys
import subprocess
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent

REQUIRED: dict[str, str] = {
    "customtkinter": "customtkinter>=5.2.0",
    "fastmcp":       "fastmcp>=2.0.0",
}

OPTIONAL: dict[str, str] = {
    "anthropic": "anthropic>=0.30.0",
}

HEADER = """
╔══════════════════════════════════════╗
║   UnrealHelper  ·  MCP Client v2.0  ║
╚══════════════════════════════════════╝
"""


def _check_python() -> None:
    major, minor = sys.version_info[:2]
    if (major, minor) < (3, 11):
        print(f"[ERROR] Python 3.11+ required (found {major}.{minor})")
        sys.exit(1)


def _install_missing(packages: dict[str, str], label: str = "required") -> None:
    missing = [pkg for mod, pkg in packages.items() if not _can_import(mod)]
    if not missing:
        return
    print(f"Installing {label} packages: {', '.join(missing)}")
    try:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--quiet"] + missing
        )
        print("Done.\n")
    except subprocess.CalledProcessError as exc:
        print(f"[ERROR] pip install failed: {exc}")
        if label == "required":
            sys.exit(1)


def _can_import(module: str) -> bool:
    try:
        __import__(module)
        return True
    except ImportError:
        return False


def main() -> None:
    print(HEADER)
    _check_python()
    _install_missing(REQUIRED, "required")
    _install_missing(OPTIONAL, "optional")

    app_path = ROOT_DIR / "app.py"
    if not app_path.exists():
        print(f"[ERROR] app.py not found at: {app_path}")
        sys.exit(1)

    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))

    print(f"Starting {app_path.name} ...\n")

    context = {
        "__name__": "__main__",
        "__file__": str(app_path),
    }
    exec(compile(app_path.read_text(encoding="utf-8"), str(app_path), "exec"), context)


if __name__ == "__main__":
    main()


#Created by DragonSnel