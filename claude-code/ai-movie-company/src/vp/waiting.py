"""Elsa's marker "I asked the person and I am waiting for the answer", for questions the engine
cannot see by itself (connecting a service, some other choice in the dialog).

  vp wait <job> --for CODE [--json]   set the marker on the job's current step (CODE from CODES)
  vp wait <job> --clear [--json]      remove it after the answer
  vp wait <job> [--json]              show it and whether the position shows it now

Stored in `<job>/wait.json` as {"code", "step", "at"}: a code from a fixed list, the position's
step when it was set, and the time. Never any text from the person. The position (vp.position,
both the recording and the text path) shows it as `waiting_person` with that code only while its
step is still the step the marker was set on; a later step makes it stale and it is ignored.
Reading never changes the job; `--for` and `--clear` replace or remove the file.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from shlex import quote
from typing import Any

from .core.errors import VPError
from .core.io import now_iso, write_json
from .core.paths import job_folder_for

FILE = "wait.json"
CODES = ("service_connect", "person_choice")
# The engine's own states the marker may turn into waiting_person. A running step, a failure or
# a finished job keep their own state: Elsa's question does not hide them.
_OVERRIDES = ("new", "ready", "blocked")
_STEP = re.compile(r"[a-z0-9_]{1,40}")
_MAX_BYTES = 4096


def read(job: Path) -> dict[str, str] | None:
    """The valid marker of a job folder, or None (missing, broken, a symlink, an unknown code)."""
    path = Path(job) / FILE
    try:
        if path.is_symlink():
            return None
        with open(path, "rb") as f:
            data = f.read(_MAX_BYTES + 1)
        doc = json.loads(data) if len(data) <= _MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(doc, dict):
        return None
    code, step, at = doc.get("code"), doc.get("step"), doc.get("at")
    if code not in CODES or not isinstance(step, str) or not _STEP.fullmatch(step):
        return None
    return {"code": code, "step": step, "at": at if isinstance(at, str) and len(at) <= 40 else None}


def applies(marker: dict[str, str] | None, position: dict[str, Any]) -> bool:
    from . import project_view

    if marker is None or position.get("step") != marker["step"]:
        return False
    if position.get("state") not in _OVERRIDES:
        return False
    code = (position.get("waiting_for") or {}).get("code")
    return code not in project_view._PERSON     # the engine's own person-wait is more exact


def apply(job: Path, position: dict[str, Any]) -> dict[str, Any]:
    """The position with Elsa's marker on it, when the marker is current; read only."""
    marker = read(job)
    if not applies(marker, position):
        return position
    return {**position, "state": "waiting_person",
            "waiting_for": {"code": marker["code"],
                            "text": "A question to the person in the dialog is waiting for the answer."},
            "next": {"action": "dialog", "command": f"vp wait {quote(str(job))} --clear",
                     "text": "Wait for the person's answer, then clear the marker."},
            "since": marker["at"] or position.get("since")}


def job_of(path: str) -> Path:
    folder = job_folder_for(path)
    if not (folder / "request.yaml").is_file():
        raise VPError("data", f"not a job folder (no request.yaml): {folder}")
    return folder


def set_wait(job: Path, code: str) -> dict[str, Any]:
    if code not in CODES:
        raise VPError("data", f"--for must be one of: {', '.join(CODES)}")
    from . import position

    step = position.of(job).get("step")     # the marker never changes the step
    if not isinstance(step, str) or not _STEP.fullmatch(step):
        raise VPError("data", "the job has no current step to wait on")
    path = job / FILE
    if path.is_symlink():
        raise VPError("data", f"{FILE} must not be a symlink")
    marker = {"code": code, "step": step, "at": now_iso()}
    write_json(path, marker)
    return marker


def clear(job: Path) -> bool:
    path = job / FILE
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False


def show(job: Path) -> dict[str, Any]:
    from . import position

    marker = read(job)
    current = position.of(job)
    shown = (marker is not None and current.get("state") == "waiting_person"
             and current.get("step") == marker["step"]
             and (current.get("waiting_for") or {}).get("code") == marker["code"])
    return {"marker": marker, "shown": shown, "step": current.get("step"), "state": current.get("state")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vp wait")
    ap.add_argument("job")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--for", dest="code", choices=CODES,
                       help="the person was asked in the dialog; the answer is pending")
    group.add_argument("--clear", action="store_true", help="the person answered")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    job = job_of(a.job)
    if a.code:
        set_wait(job, a.code)
    elif a.clear:
        clear(job)
    doc = show(job)
    if a.json:
        print(json.dumps(doc, ensure_ascii=False))
    elif doc["marker"] is None:
        print("no wait marker")
    else:
        m = doc["marker"]
        print(f"waiting: {m['code']} on step {m['step']} since {m['at']}"
              + ("" if doc["shown"] else f" (not shown now: the job is at {doc['step']}, {doc['state']})"))
    return 0
