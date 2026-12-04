#!/usr/bin/env python3
"""ai-movie-company hook: "Elsa waits for you" is set by code, not by Elsa's memory.

Wired in hooks/hooks.json:
  PreToolUse,  AskUserQuestion -> wait_marker.py ask      (a form opens: the person is asked)
  PostToolUse, AskUserQuestion -> wait_marker.py answer   (the person pressed a button)
  UserPromptSubmit             -> wait_marker.py prompt   (the person typed instead)

On `ask` it writes <job>/wait.json = {"code": "person_choice", "by": "form", "at": UTC ISO} on the
job this session works on; on `answer` and `prompt` it removes a marker it wrote (a marker Elsa set
herself with `vp wait --for` is kept under "before" while the form is open and put back after).
The engine shows the marker as "waiting for the person" (vp.waiting), the panel says «ждёт вас»,
and the Telegram bot reminds the person after 10 minutes without an answer.

The job of the session, most reliable first:
  1. <home>/journal/session-jobs.json — the job folder the last pipeline command of this session
     named (written by vp.cli through vp.journal.note_session_job);
  2. only for Elsa's sessions (<home>/journal/elsa-sessions.json): the session's folder holds the
     job — <cwd>/Elsa/request.yaml (all of a job's files live in <project>/Elsa/), or
     <cwd>/request.yaml.
No job found: nothing is done. <home> = $VP_HOME, else ~/.ai_video_pipeline.

After a change, if Telegram is linked (<home>/link.json), the engine's background report starts
(`python -m vp.link report`, the same one the engine runs after its commands), so the bot sees the
new state within seconds.

Contract: standard library only, fast (a few small file reads), prints nothing (the form must
open as Elsa asked it), exit code 0 on every path, never any text from the person.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

FILE = "wait.json"                       # keep in sync with vp.waiting.FILE
FORM = "form"                            # vp.waiting.FORM
CODE = "person_choice"
SESSION_JOBS_FILE = "session-jobs.json"  # vp.journal.SESSION_JOBS_FILE
SESSIONS_FILE = "elsa-sessions.json"     # vp.journal.SESSIONS_FILE
ELSA_DIR = "Elsa"                        # vp.core.paths.ELSA_DIR
MACHINE_PREFIXES = ("<task-notification", "<scheduled-task", "<cross-session-message",
                    "<background-agent")
MAX_BYTES = 1 << 20
ROOT = Path(__file__).resolve().parent.parent


def home_dir() -> Path:
    v = (os.environ.get("VP_HOME") or "").strip()
    return Path(v).expanduser() if v else Path.home() / ".ai_video_pipeline"


def _read(path: Path) -> dict:
    try:
        if path.is_symlink() or path.stat().st_size > MAX_BYTES:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return {}


def _is_job(folder: Path) -> bool:
    try:
        return folder.is_dir() and not folder.is_symlink() and (folder / "request.yaml").is_file()
    except OSError:
        return False


def job_of(event: dict, home: Path) -> Path | None:
    """The job folder this session works on, or None."""
    sid = str(event.get("session_id") or "").strip()[:200]
    if not sid:
        return None
    journal = home / "journal"
    rec = (_read(journal / SESSION_JOBS_FILE).get("sessions") or {})
    rec = rec.get(sid) if isinstance(rec, dict) else None
    job = rec.get("job") if isinstance(rec, dict) else None
    if isinstance(job, str) and job.startswith("/") and _is_job(Path(job)):
        return Path(job)
    ids = _read(journal / SESSIONS_FILE).get("sessions")
    if not isinstance(ids, list) or sid not in ids:
        return None                       # not Elsa's session: never touch a folder
    cwd = str(event.get("cwd") or "")
    if not cwd.startswith("/"):
        return None
    for folder in (Path(cwd) / ELSA_DIR, Path(cwd)):
        if _is_job(folder):
            return folder
    return None


def _write(path: Path, data: dict) -> None:
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def set_marker(job: Path, now: str | None = None) -> bool:
    path = job / FILE
    if path.is_symlink():
        return False
    old = _read(path)
    marker = {"code": CODE, "by": FORM,
              "at": now or datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if old.get("by") == FORM:
        if isinstance(old.get("before"), dict):
            marker["before"] = old["before"]
    elif old:
        marker["before"] = old            # Elsa's own marker comes back after the answer
    _write(path, marker)
    return True


def clear_marker(job: Path) -> bool:
    path = job / FILE
    if path.is_symlink():
        return False
    old = _read(path)
    if old.get("by") != FORM:
        return False                      # no marker, or Elsa's own: hers to clear
    before = old.get("before")
    if isinstance(before, dict) and before.get("by") != FORM:
        _write(path, before)
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            return False
    return True


def engine_python() -> str | None:
    """The engine's own interpreter, found the way the mod finds it (statusPython)."""
    explicit = (os.environ.get("VP_PYTHON") or "").strip()
    if explicit:
        return explicit
    venv = (os.environ.get("VP_VENV") or "").strip()
    if venv:
        return f"{venv}/bin/python"
    runtime = ""
    for key in ("VP_RUNTIME_DIR", "CLAUDE_PLUGIN_DATA"):
        runtime = (os.environ.get(key) or "").strip()
        if runtime:
            break
    base = Path(runtime).expanduser() if runtime else Path.home() / ".ai_video_pipeline" / "runtime"
    try:
        found = [int(p.name[len("venv-3."):]) for p in base.iterdir()
                 if p.is_dir() and p.name.startswith("venv-3.") and p.name[len("venv-3."):].isdigit()]
    except OSError:
        return None
    return str(base / f"venv-3.{max(found)}" / "bin" / "python") if found else None


def report(home: Path) -> bool:
    """Start the engine's background Telegram report when a link exists; never waits for it."""
    if not _read(home / "link.json").get("link_key"):
        return False
    python = engine_python()
    if not python:
        return False
    env = dict(os.environ)
    src = str(ROOT / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    subprocess.Popen([python, "-B", "-m", "vp.link", "report"], env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                     close_fds=True)
    return True


def handle(which: str, event: dict, home: Path | None = None) -> bool:
    """Set or clear the marker; True when the job's file changed."""
    if not isinstance(event, dict):
        return False
    if which in ("ask", "answer") and event.get("tool_name") not in (None, "AskUserQuestion"):
        return False
    if which == "prompt":
        text = event.get("prompt")
        if isinstance(text, str) and text.lstrip().startswith(MACHINE_PREFIXES):
            return False
    elif which not in ("ask", "answer"):
        return False
    home = home or home_dir()
    job = job_of(event, home)
    if job is None:
        return False
    changed = set_marker(job) if which == "ask" else clear_marker(job)
    if changed:
        try:
            report(home)
        except Exception:  # noqa: BLE001 - the report is optional; the next engine command sends it
            pass
    return changed


def main(argv: list[str]) -> int:
    try:
        which = argv[1] if len(argv) > 1 else ""
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        event = json.loads(raw) if raw.strip() else {}
        handle(which, event if isinstance(event, dict) else {})
    except BaseException:  # noqa: BLE001 - a hook must never break the form or talk into the session
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
