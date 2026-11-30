"""Run the local chat with credentials scoped to this project."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
from collections.abc import Mapping

from dotenv import dotenv_values


PROJECT = Path(__file__).resolve().parents[1]
KEYS = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "KIE_API_KEY")
PROVIDER_SETTINGS = (*KEYS, "GEMINI_MODEL", "KIE_GEMINI_MODEL")


def chat_environment(inherited: Mapping[str, str], local: Mapping[str, str | None]) -> dict[str, str]:
    environment = dict(inherited)
    if any((local.get(key) or "").strip() for key in KEYS):
        for name in PROVIDER_SETTINGS:
            # Empty sentinels also keep dotenv from reloading unchecked aliases.
            environment[name] = (local.get(name) or "").strip()
    return environment


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8501)
    args = parser.parse_args()
    return subprocess.call(
        [
            sys.executable, "-m", "streamlit", "run", str(PROJECT / "app.py"),
            "--server.address=127.0.0.1", f"--server.port={args.port}", "--server.headless=true",
        ],
        cwd=PROJECT,
        env=chat_environment(os.environ, dotenv_values(PROJECT / ".env")),
    )


if __name__ == "__main__":
    raise SystemExit(main())
