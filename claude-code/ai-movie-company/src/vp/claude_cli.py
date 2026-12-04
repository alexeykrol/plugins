"""Use the same Claude CLI lookup as the standalone installer."""
from __future__ import annotations

from pathlib import Path
import subprocess


def find_claude() -> str | None:
    installer = Path(__file__).resolve().parents[2] / "install.sh"
    try:
        result = subprocess.run(["/bin/bash", str(installer), "--find-claude"],
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.rstrip("\n") if result.returncode == 0 and result.stdout else None
