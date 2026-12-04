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

The plugin's hook (hooks/wait_marker.py) writes the same file by itself when Elsa opens a form
(AskUserQuestion): {"code": "person_choice", "by": "form", "at"}, with no step, because the
session is asking right now, whatever the step is. The hook removes it when the answer comes
(the form's answer or a typed message). The hook removes only its own form markers; `--clear`
removes any marker.

Both kinds show on a new, ready, blocked or finished (`done`) job: a question about a new version
of a finished video is a real wait. On a finished job the steps stay done (`waiting_for.after` is
"done", read by vp.project_view.finished). A running step, a failure, or the engine's own wait for
the person keep their own state. A marker older than MAX_AGE_S is stale: the session that asked
has almost surely ended, and the project must not wait forever.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from shlex import quote
from typing import Any

from .core.errors import VPError
from .core.io import now_iso, parse_iso, write_json
from .core.paths import job_folder_for

FILE = "wait.json"
CODES = ("service_connect", "person_choice")
FORM = "form"           # "by" of a marker the hook set when a form opened (hooks/wait_marker.py)
MAX_AGE_S = 24 * 3600   # an older marker is stale: the session that asked has ended
# The engine's own states the marker may turn into waiting_person. A running step or a failure
# keep their own state: Elsa's question does not hide them.
_OVERRIDES = ("new", "ready", "blocked", "done")
_STEP = re.compile(r"[a-z0-9_]{1,40}")
_MAX_BYTES = 4096


def read(job: Path) -> dict[str, Any] | None:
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
    if code not in CODES:
        return None
    at = at if isinstance(at, str) and len(at) <= 40 else None
    if doc.get("by") == FORM:
        return {"code": code, "step": None, "at": at, "by": FORM}
    if not isinstance(step, str) or not _STEP.fullmatch(step):
        return None
    return {"code": code, "step": step, "at": at}


def stale(marker: dict[str, Any], now: datetime | None = None) -> bool:
    """True when the marker is older than MAX_AGE_S or has no readable time."""
    try:
        at = parse_iso(marker["at"])
    except (TypeError, ValueError, AttributeError, KeyError):
        return True
    return ((now or datetime.now(timezone.utc)) - at).total_seconds() > MAX_AGE_S


# Routes whose finished project does not turn "waiting". Montage was here until bot df114d3 (live
# 2026-12-04 07:29Z), which no longer repeats «видео готово» after done -> waiting -> done.
DONE_WAIT_OFF: frozenset[str] = frozenset()


def _kind(job: Path) -> str | None:
    try:
        import yaml
        doc = yaml.safe_load((Path(job) / "request.yaml").read_text(encoding="utf-8")) or {}
        return str(doc.get("kind") or "").strip().lower() or None
    except Exception:  # noqa: BLE001 - an unreadable request is not a montage
        return None


def applies(marker: dict[str, Any] | None, position: dict[str, Any]) -> bool:
    from . import project_view

    if marker is None or stale(marker):
        return False
    if marker.get("by") != FORM and position.get("step") != marker["step"]:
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
    if position.get("state") == "done" and _kind(job) in DONE_WAIT_OFF:
        return position
    waiting_for = {"code": marker["code"],
                   "text": "A question to the person in the dialog is waiting for the answer."}
    if position.get("state") == "done":
        waiting_for["after"] = "done"       # the work is finished; its steps stay done
    if marker.get("by") == FORM:
        nxt = {"action": "dialog", "command": None,
               "text": "Wait for the person's answer to the form; the plugin clears the marker."}
    else:
        nxt = {"action": "dialog", "command": f"vp wait {quote(str(job))} --clear",
               "text": "Wait for the person's answer, then clear the marker."}
    return {**position, "state": "waiting_person", "waiting_for": waiting_for, "next": nxt,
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
             and (marker.get("by") == FORM or current.get("step") == marker["step"])
             and not stale(marker)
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
        where = "a form in the dialog" if m.get("by") == FORM else f"step {m['step']}"
        print(f"waiting: {m['code']} on {where} since {m['at']}"
              + ("" if doc["shown"] else f" (not shown now: the job is at {doc['step']}, {doc['state']})"))
    return 0
