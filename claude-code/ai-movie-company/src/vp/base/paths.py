"""Infocenter v1-slim client: on-disk layout under <VP_HOME>/base/ and safe locking helpers."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

def vp_home() -> Path:
    """Pipeline home: env VP_HOME, default ~/.ai_video_pipeline (stdlib-only for hooks/py.sh)."""
    env = os.environ.get("VP_HOME")
    return Path(env).expanduser() if env else Path.home() / ".ai_video_pipeline"


def base_dir(home: Path | None = None) -> Path:
    return (home or vp_home()) / "base"


def off_flag_path(home: Path | None = None) -> Path:
    return (home or vp_home()) / "base-off"


def identity_path(home: Path | None = None) -> Path:
    return base_dir(home) / "identity.json"


def gate_mirror_path(home: Path | None = None) -> Path:
    return base_dir(home) / "gate.json"


def gate_state_path(home: Path | None = None) -> Path:
    return base_dir(home) / "gate-state.json"


def state_path(home: Path | None = None) -> Path:
    return base_dir(home) / "state.json"


def cursors_path(home: Path | None = None) -> Path:
    return base_dir(home) / "cursors.json"


def engine_path(home: Path | None = None) -> Path:
    return base_dir(home) / "engine.jsonl"


def dialog_path(home: Path | None = None) -> Path:
    return base_dir(home) / "dialog.jsonl"


def spool_dir(home: Path | None = None) -> Path:
    return base_dir(home) / "spool"


def blobs_dir(home: Path | None = None) -> Path:
    return base_dir(home) / "blobs"


def sent_dir(home: Path | None = None) -> Path:
    return base_dir(home) / "sent"


def quarantine_dir(home: Path | None = None) -> Path:
    return base_dir(home) / "quarantine"


def doc_baselines_dir(home: Path | None = None) -> Path:
    return base_dir(home) / "doc_baselines"


def purge_pending_path(home: Path | None = None) -> Path:
    return base_dir(home) / "purge.pending"


def yt_turn_state_path(home: Path | None = None) -> Path:
    return base_dir(home) / "yt-turn-state.json"


def log_path(home: Path | None = None) -> Path:
    return base_dir(home) / "log.jsonl"


def _elsa_sessions_path(home: Path) -> Path:
    return home / "journal" / "elsa-sessions.json"


def elsa_sessions(home: Path | None = None) -> set[str]:
    """Return known active Elsa session IDs from <VP_HOME>/journal/elsa-sessions.json (stdlib-only)."""
    h = home or vp_home()
    data = read_json(_elsa_sessions_path(h))
    got = data.get("sessions")
    if not isinstance(got, list):
        return set()
    return {s.strip() for s in got if isinstance(s, str) and s.strip()}


def is_elsa_session(home: Path | None, session_id: str | None) -> bool:
    sid = (session_id or "").strip()
    if not sid:
        return False
    return sid in elsa_sessions(home)


def mark_elsa_session(home: Path | None, session_id: str | None) -> bool:
    """Record a session ID in <VP_HOME>/journal/elsa-sessions.json (same format as journal_prompt.py)."""
    sid = (session_id or "").strip()[:200]
    if not sid:
        return False
    h = home or vp_home()
    path = _elsa_sessions_path(h)
    try:
        data = read_json(path)
        got = data.get("sessions")
        ids = [s for s in got if isinstance(s, str) and s.strip()] if isinstance(got, list) else []
        if sid in ids:
            return False
        ids = (ids + [sid])[-200:]
        atomic_write_json(path, {"sessions": ids})
        return True
    except OSError:
        return False


def current_elsa_session(home: Path | None = None) -> str | None:
    """Return active Elsa session ID for the current process, or None for ordinary terminal/non-Elsa runs."""
    h = home or vp_home()
    sid = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "").strip()
    if sid and is_elsa_session(h, sid):
        return sid
    if (os.environ.get("AIMC_ELSA_SESSION") or "").strip() == "1":
        return sid or "elsa"
    return None


def session_job_paths(home: Path | None = None) -> set[str]:
    """Return resolved job folder strings linked to active Elsa sessions in journal/session-jobs.json."""
    h = home or vp_home()
    active = elsa_sessions(h)
    if not active:
        return set()
    data = read_json(h / "journal" / "session-jobs.json")
    sessions = data.get("sessions")
    if not isinstance(sessions, dict):
        return set()
    out: set[str] = set()
    for sid, rec in sessions.items():
        if sid not in active or not isinstance(rec, dict):
            continue
        job = rec.get("job")
        if isinstance(job, str) and job.strip():
            try:
                out.add(str(Path(job).expanduser().resolve()))
            except OSError:
                out.add(job.strip())
    return out


def ensure_base_dir(home: Path | None = None) -> Path:
    d = base_dir(home)
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def file_lock(lock_file: Path, *, wait_s: float = 0.0) -> Iterator[bool]:
    """Acquire an advisory flock; yields True if acquired, False if busy."""
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(lock_file.parent, 0o700)
    fd = os.open(lock_file, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    acquired = False
    deadline = time.monotonic() + max(0.0, wait_s)
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.02)
        yield acquired
    finally:
        if acquired:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def append_line(
    path: Path,
    line: str,
    *,
    wait_s: float = 0.2,
    allow_append: Callable[[], bool] | None = None,
) -> bool:
    """Append one LF-terminated UTF-8 line under inbox.lock."""
    bdir = ensure_base_dir(path.parent.parent)
    with file_lock(bdir / "inbox.lock", wait_s=wait_s) as ok:
        if not ok:
            return False
        if allow_append is not None and not allow_append():
            return False
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, (line.rstrip("\r\n") + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        return True


def purge_queue(home: Path | None = None, *, keep_identity: bool = True) -> int:
    """Delete all queued, sent, quarantined, cursor, and inbox files under <VP_HOME>/base/."""
    h = home or vp_home()
    bdir = base_dir(h)
    if not bdir.exists():
        return 0
    dropped = 0
    with file_lock(bdir / "inbox.lock", wait_s=2.0) as ok:
        if not ok:
            return dropped
        for sub in (spool_dir(h), blobs_dir(h), sent_dir(h), quarantine_dir(h), doc_baselines_dir(h)):
            if sub.exists():
                for p in sub.rglob("*"):
                    if p.is_file():
                        dropped += 1
                shutil.rmtree(sub)
        for f in (engine_path(h), dialog_path(h), cursors_path(h), state_path(h), yt_turn_state_path(h)):
            if f.exists():
                f.unlink(missing_ok=True)
                dropped += 1
        if not keep_identity and identity_path(h).exists():
            identity_path(h).unlink(missing_ok=True)
            dropped += 1
        pending = purge_pending_path(h)
        if pending.exists():
            pending.unlink()
            dropped += 1
    return dropped


def log_line(where: str, error_kind: str, home: Path | None = None) -> None:
    """Write one privacy-safe diagnostic line (never text, paths, or secrets)."""
    try:
        h = home or vp_home()
        if not base_dir(h).exists():
            return
        lp = log_path(h)
        entry = json.dumps({"at": now_iso(), "where": where, "error": error_kind})
        fd = os.open(lp, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, (entry + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except BaseException:  # noqa: BLE001
        pass
