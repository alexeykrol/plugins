"""Progress of the current long step (UX U7): `<job>/progress.json`, written atomically.

Shape (stable, read by `vp progress` and the plugin):
  {"step": str, "item": str|null, "done": number, "total": number, "unit": str,
   "percent": number, "elapsed_s": number, "eta_s": number|null, "updated_at": ISO}

Writers:
  * the runner opens a tracker per step instance (`tracking`) and writes the coarse position
    (instances of this step done / total, unit "items");
  * ffmpeg calls (vp.adapters.media.run_ffmpeg) report seconds of media processed from
    `-progress pipe:1` (unit "s");
  * the YouTube upload reports bytes sent (unit "bytes").
A tracker writes at most every MIN_INTERVAL_S (first and forced updates always); the file is
removed when the instance ends. The same record, with the job folder added, is mirrored to
`<VP_HOME>/progress-live.json` (LIVE_NAME) for the plugin's progress band, which cannot know
which job folder is running; it is removed with the instance too. Finer reporters find the tracker through a context variable, so
nothing has to be passed down the call chain; without an active tracker `report()` is a no-op.

Own work (`<VP_HOME>/progress-own.json`, OWN_NAME): the progress of work Elsa runs herself outside
an engine step (her own loop cutting pieces, searching frames, batch renders). It belongs to no job
folder; her loop calls `vp progress set --stage "…" --done N --total M [--eta S]` each iteration
and `vp progress clear` at the end. Shape (stable, read by the plugin's band and `vp busy`):
  {"stage": str, "done": number, "total": number, "percent": number, "eta_s": number|null,
   "started_at": ISO, "started_done": number, "updated_at": ISO}
`started_at`/`started_done` stay while the stage keeps its name and `done` does not go back;
without `--eta` the time left is extrapolated from them (eta_s null until a second position). A reader ignores the file when it is older than STALE_S (a loop
that died) or finished (done >= total): stale data never lingers on the band.
"""
from __future__ import annotations

import contextlib
import contextvars
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from .io import now_iso, parse_iso, read_json, write_json

FILE_NAME = "progress.json"
LIVE_NAME = "progress-live.json"
MIN_INTERVAL_S = 2.0
STALE_S = 120.0     # a file not updated for this long while the job is not locked = idle

STEP_NAMES = {"S0": "intake", "S1": "proofread", "S2": "retime", "S3a": "select", "S3b": "review",
              "S4": "cut", "S5": "render", "S5v": "picture check", "S6a": "design texts", "S6b": "metadata",
              "S7": "thumbnail", "S8": "upload", "S10": "crosslinks", "S9": "package",
              "PUB": "publish", "S11": "report", "preview": "preview"}

_current: contextvars.ContextVar["Tracker | None"] = contextvars.ContextVar("vp_progress",
                                                                            default=None)


def eta(done: float, total: float, elapsed_s: float) -> float | None:
    """Remaining seconds by linear extrapolation; None when nothing is done yet."""
    if total <= 0 or done <= 0 or elapsed_s <= 0:
        return None
    if done >= total:
        return 0.0
    return round(elapsed_s * (total - done) / done, 1)


class Tracker:
    """Progress of one step instance in one job folder."""

    def __init__(self, path: Path, step: str, item: str | None, *,
                 clock: Callable[[], float] = time.monotonic,
                 min_interval_s: float = MIN_INTERVAL_S, live: Path | None = None):
        self.path = Path(path)
        self.live = Path(live) if live is not None else None
        self.step = step
        self.item = item
        self.clock = clock
        self.min_interval_s = min_interval_s
        self.started = clock()
        self._last_write: float | None = None

    def update(self, done: float, total: float, unit: str, *, since: float | None = None,
               force: bool = False) -> bool:
        """Record a position. `since` = clock value when this measured quantity started (an
        ffmpeg pass, an upload); default = the tracker start. Returns True if written."""
        now = self.clock()
        if not force and self._last_write is not None \
                and now - self._last_write < self.min_interval_s:
            return False
        total = max(float(total), 0.0)
        done = min(max(float(done), 0.0), total) if total else max(float(done), 0.0)
        elapsed = max(now - (self.started if since is None else since), 0.0)
        rec = {"step": self.step, "item": self.item, "done": _num(done), "total": _num(total),
               "unit": unit, "percent": round(100.0 * done / total, 1) if total else 0.0,
               "elapsed_s": round(elapsed, 1), "eta_s": eta(done, total, elapsed),
               "updated_at": now_iso()}
        try:
            write_json(self.path, rec)
        except OSError:
            return False   # progress is best effort: never break the step
        if self.live is not None:
            try:
                write_json(self.live, {**rec, "job": str(self.path.parent)})
            except OSError:
                pass
        self._last_write = now
        return True

    def finish(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass
        if self.live is not None:
            held = read_json(self.live, default=None)
            if isinstance(held, dict) and held.get("job") == str(self.path.parent):
                try:
                    self.live.unlink()
                except OSError:
                    pass


def _num(x: float) -> float | int:
    return int(x) if float(x).is_integer() else round(float(x), 3)


def current() -> Tracker | None:
    return _current.get()


def report(done: float, total: float, unit: str, *, since: float | None = None,
           force: bool = False) -> None:
    """Report a finer position to the active tracker (no-op without one)."""
    t = _current.get()
    if t is not None:
        t.update(done, total, unit, since=since, force=force)


def clock() -> float:
    """The clock of the active tracker (for `since=`), else time.monotonic()."""
    t = _current.get()
    return t.clock() if t is not None else time.monotonic()


def _live_path() -> Path | None:
    """The mirror for the plugin's band, only where the pipeline home already exists."""
    from .paths import vp_home
    home = vp_home()
    return home / LIVE_NAME if home.is_dir() else None


@contextlib.contextmanager
def tracking(job_root: Path, step: str, item: str | None, *, done: float = 0, total: float = 1,
             unit: str = "items", clock: Callable[[], float] = time.monotonic) -> Iterator[Tracker]:
    """Open a tracker for one step instance; the file is removed at the end (any outcome)."""
    t = Tracker(Path(job_root) / FILE_NAME, step, item, clock=clock, live=_live_path())
    t.update(done, total, unit, force=True)
    token = _current.set(t)
    try:
        yield t
    finally:
        _current.reset(token)
        t.finish()


# ---- reading (CLI `vp progress`) -----------------------------------------------------------

def read_json_raw(job_root: Path) -> dict[str, Any] | None:
    rec = read_json(Path(job_root) / FILE_NAME, default=None)
    return rec if isinstance(rec, dict) and rec.get("step") else None


def read(job_root: Path, locked: bool | None = None, now: float | None = None) -> dict[str, Any] | None:
    """The current progress record, or None when idle (no file, or a stale file of a run that
    is no longer active: job not locked and not updated for STALE_S)."""
    rec = read_json(Path(job_root) / FILE_NAME, default=None)
    if not isinstance(rec, dict) or not rec.get("step"):
        return None
    if locked:
        return rec
    try:
        age = (now if now is not None else time.time()) - parse_iso(str(rec["updated_at"])).timestamp()
    except (KeyError, ValueError):
        return None
    return rec if age <= STALE_S else None


def fmt_eta(seconds: float | None) -> str:
    if seconds is None:
        return "estimating"
    if seconds < 60:
        return f"~{max(int(round(seconds)), 1)} s left"
    if seconds < 3600:
        return f"~{int(round(seconds / 60))} min left"
    return f"~{seconds / 3600:.1f} h left"


def describe(rec: dict[str, Any] | None) -> str:
    """One line, e.g. "S5 render l01: 62% (~1 min left)"; "idle" without a record."""
    if not rec:
        return "idle"
    step = str(rec.get("step"))
    name = STEP_NAMES.get(step)
    head = f"{step} {name}" if name and name != step else step
    if rec.get("item"):
        head += f" {rec['item']}"
    pct = float(rec.get("percent") or 0)
    pct_s = f"{int(pct)}%" if pct == int(pct) else f"{pct:.0f}%"
    if rec.get("unit") == "items":
        detail = f"{_num(float(rec.get('done') or 0))}/{_num(float(rec.get('total') or 0))} items"
        return f"{head}: {detail}, {pct_s} ({fmt_eta(rec.get('eta_s'))})"
    return f"{head}: {pct_s} ({fmt_eta(rec.get('eta_s'))})"


# ---- own work: Elsa's own loops (`vp progress set|clear`) ------------------------------------

OWN_NAME = "progress-own.json"
MAX_STAGE = 80


def own_path() -> Path:
    from .paths import vp_home
    return vp_home() / OWN_NAME


def _age_s(rec: dict[str, Any], key: str, now: float) -> float | None:
    try:
        return now - parse_iso(str(rec[key])).timestamp()
    except (KeyError, ValueError, TypeError):
        return None


def set_own(stage: str, done: float, total: float, eta_s: float | None = None, *,
            path: Path | None = None, now: float | None = None) -> dict[str, Any]:
    """Record the position of Elsa's own long work; returns the record written."""
    stage = " ".join(str(stage).split())[:MAX_STAGE]
    if not stage:
        raise ValueError("stage must not be empty")
    total = float(total)
    if total <= 0:
        raise ValueError("total must be positive")
    done = min(max(float(done), 0.0), total)
    if eta_s is not None and float(eta_s) < 0:
        raise ValueError("eta must not be negative")
    p = Path(path) if path is not None else own_path()
    t = time.time() if now is None else now
    stamp = _iso(t)
    held = _read_quiet(p)
    started, from_done = stamp, done
    try:
        if isinstance(held, dict) and held.get("stage") == stage \
                and float(held.get("done") or 0) <= done and isinstance(held.get("started_at"), str) \
                and (_age_s(held, "updated_at", t) or 1e9) <= STALE_S:
            started, from_done = held["started_at"], float(held.get("started_done") or 0)
    except (TypeError, ValueError):
        pass
    elapsed = max(_age_s({"started_at": started}, "started_at", t) or 0.0, 0.0)
    if eta_s is None:
        left = eta(done - from_done, total - from_done, elapsed) if done < total else 0.0
    else:
        left = round(float(eta_s), 1)
    rec = {"stage": stage, "done": _num(done), "total": _num(total),
           "percent": round(100.0 * done / total, 1), "eta_s": left,
           "started_at": started, "started_done": _num(from_done), "updated_at": stamp}
    write_json(p, rec)
    return rec


def clear_own(path: Path | None = None) -> bool:
    """The work ended: remove the file. True if there was one."""
    p = Path(path) if path is not None else own_path()
    try:
        p.unlink()
        return True
    except FileNotFoundError:
        return False


def read_own(path: Path | None = None, now: float | None = None) -> dict[str, Any] | None:
    """The running own work, or None: no file, unreadable, stale (> STALE_S) or finished."""
    p = Path(path) if path is not None else own_path()
    rec = _read_quiet(p)
    if not isinstance(rec, dict) or not isinstance(rec.get("stage"), str):
        return None
    age = _age_s(rec, "updated_at", time.time() if now is None else now)
    if age is None or age > STALE_S:
        return None
    try:
        if float(rec.get("done") or 0) >= float(rec.get("total") or 0):
            return None
    except (TypeError, ValueError):
        return None
    return rec


def describe_own(rec: dict[str, Any] | None) -> str:
    """One line, e.g. "cutting pieces: 4/10, 40% (~2 min left)"; "idle" without a record."""
    if not rec:
        return "idle"
    pct = float(rec.get("percent") or 0)
    return (f"{rec.get('stage')}: {_num(float(rec.get('done') or 0))}/{_num(float(rec.get('total') or 0))}, "
            f"{pct:.0f}% ({fmt_eta(rec.get('eta_s'))})")


def _read_quiet(p: Path) -> Any:
    try:
        return read_json(p, default=None)
    except (OSError, ValueError):
        return None   # a half-written or foreign file: no progress, never an error


def _iso(t: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")
