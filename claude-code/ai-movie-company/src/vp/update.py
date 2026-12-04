"""Plugin release checks and explicit updates, with auto-update for legacy Git stores.

Facts (Claude Code docs, checked by the owner's session 2026-11-20): a third-party marketplace does
not auto-update by default; the switch is `"autoUpdate": true` on the marketplace's entry under
`extraKnownMarketplaces` in ~/.claude/settings.json. An update downloads in the background; a
running session keeps the old version (its folder is kept 14 days); the new one loads on the next
session; quitting Claude kills running background renders — so the "restart" line is shown only
while the engine is idle (vp.busy).

The local directory marketplace cannot download changes through Claude's auto-update. Our public
release check can still offer an update, which refreshes the local store when explicitly accepted.

For legacy Git stores, `vp update auto on|off` writes ONLY
`extraKnownMarketplaces.<our marketplace>.autoUpdate` (and the
entry's `source` when the entry does not exist yet, copied from Claude's known_marketplaces.json):
the file is parsed as JSON and merged, a backup `settings.json.aimc-backup-<UTC>` is written first,
an unreadable settings file is never overwritten. `on` only after the person's own yes.

Our marketplace: the folder this code runs from (~/.claude/plugins/cache/<marketplace>/
ai-movie-company/<version>/), else env AIMC_MARKETPLACE, else the first of krol /
alexeykrol-private Claude knows, else krol.

Reminder schedule after «Не сейчас» (or `auto off`): REMINDER_DAYS after the refusal — days 2, 4,
6, then 3 and 5 days later (9, 14) — then never; a missed one is shown at the next chance, but
never two within MIN_GAP. State: <VP_HOME>/update.json.

CLI:  vp update auto status|on|off [--json] [--marketplace M]
      vp update decline                     the person said «Не сейчас» to the offer
      vp update reminder due|shown [--json]  due = time has come AND the engine is idle
      vp update check [--refresh] [--json]  running, installed and (after consent) published release
      vp update install [--json]            update this plugin in Claude's user scope and verify it
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PLUGIN = "ai-movie-company"
OUR_MARKETPLACES = ("krol", "alexeykrol-private")
DEFAULT_SOURCES = {"krol": {"source": "github", "repo": "alexeykrol/plugins"}}
LOCAL_AUTO_REASON = "Automatic updates are not supported for a local plugin store. Install offered updates explicitly."
REMINDER_DAYS = (2, 4, 6, 9, 14)
MIN_GAP = timedelta(hours=20)
PUBLISHED_ROOT = "https://raw.githubusercontent.com/alexeykrol/plugins/main/claude-code/ai-movie-company/"
PUBLISHED_INTERVAL = 24 * 3600  # owner, 2026-12-02: once a day, a new session does not ask again
PUBLISHED_RETRY = 3600  # after a check that failed
PUBLISHED_REFRESH = 600  # explicit checks may bypass the daily cache, never a very recent attempt
PUBLISHED_TIMEOUT = 3
PUBLISHED_MAX_BYTES = 32 * 1024
INSTALL_TIMEOUT = 90
OFFER_DELAY = 24 * 3600
_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")


class SettingsError(Exception):
    pass


# ---- where things are ---------------------------------------------------------------------------

def claude_dir() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(env).expanduser() if env else Path.home() / ".claude"


def settings_path() -> Path:
    env = os.environ.get("AIMC_CLAUDE_SETTINGS")
    return Path(env).expanduser() if env else claude_dir() / "settings.json"


def known_marketplaces() -> dict[str, Any]:
    try:
        data = json.loads((claude_dir() / "plugins" / "known_marketplaces.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _marketplace_source(mkt: str) -> dict[str, Any]:
    entry = known_marketplaces().get(mkt)
    if not isinstance(entry, dict):
        return {}
    source = entry.get("source")
    if isinstance(source, dict):
        return source
    if isinstance(source, str):
        return {k: v for k, v in entry.items() if k in ("source", "repo", "url", "path", "ref")}
    return {}


def _folder_marketplace(mkt: str) -> bool:
    return _marketplace_source(mkt).get("source") == "directory"


def _official_folder(mkt: str, source: dict) -> bool:
    from .store import store_path

    path = source.get("path")
    return (mkt == "krol" and source.get("source") == "directory"
            and path == str(store_path().absolute()))


def _running_from() -> tuple[str | None, Path | None]:
    """(marketplace, the plugin's folder in Claude's cache) when this code runs from there."""
    parts = Path(__file__).resolve().parts
    for i in range(len(parts) - 3):
        if parts[i] == "cache" and parts[i + 2] == PLUGIN:
            return parts[i + 1], Path(*parts[:i + 3])
    return None, None


def marketplace() -> str:
    mkt, _ = _running_from()
    if mkt:
        return mkt
    env = os.environ.get("AIMC_MARKETPLACE")
    if env:
        return env
    known = known_marketplaces()
    for m in OUR_MARKETPLACES:
        if m in known:
            return m
    return OUR_MARKETPLACES[0]


# ---- the settings switch -------------------------------------------------------------------------

def _load_settings(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise SettingsError(f"{path} is not readable JSON ({type(e).__name__}); not touched") from e
    if not isinstance(data, dict):
        raise SettingsError(f"{path} is not a JSON object; not touched")
    return data


def _marketplace_settings(data: dict[str, Any], path: Path, mkt: str) -> tuple[dict, dict | None]:
    extra = data.get("extraKnownMarketplaces")
    if extra is None:
        extra = {}
    if not isinstance(extra, dict):
        raise SettingsError(f"extraKnownMarketplaces in {path} is not an object; not touched")
    entry = extra.get(mkt)
    if entry is not None and not isinstance(entry, dict):
        raise SettingsError(f"extraKnownMarketplaces.{mkt} in {path} is not an object; not touched")
    return extra, entry


def auto_status(mkt: str | None = None) -> dict[str, Any]:
    mkt = mkt or marketplace()
    path = settings_path()
    if _folder_marketplace(mkt):
        return {"marketplace": mkt, "supported": False, "auto_update": None, "offered": False,
                "entry_exists": None, "settings": str(path), "declined_at": None,
                "error": None, "reason": LOCAL_AUTO_REASON}
    st = _state()
    entry, auto, error = None, None, None
    try:
        _, entry = _marketplace_settings(_load_settings(path), path, mkt)
        value = entry.get("autoUpdate", False) if entry is not None else False
        if not isinstance(value, bool):
            raise SettingsError(f"extraKnownMarketplaces.{mkt}.autoUpdate in {path} is not a boolean")
        auto = value
    except SettingsError as e:
        error = str(e)
    return {"marketplace": mkt, "supported": True, "auto_update": auto, "entry_exists": isinstance(entry, dict),
            "settings": str(path), "offered": bool(st.get("declined_at") or st.get("enabled_at")),
            "declined_at": st.get("declined_at"), "error": error}


def set_auto(on: bool, mkt: str | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Write extraKnownMarketplaces.<mkt>.autoUpdate; returns {"changed", "backup", ...}."""
    mkt = mkt or marketplace()
    if _folder_marketplace(mkt):
        if on:
            raise SettingsError(LOCAL_AUTO_REASON)
        return {"changed": False, "backup": None, **auto_status(mkt)}
    path = settings_path()
    data = _load_settings(path)
    extra, entry = _marketplace_settings(data, path, mkt)
    if entry is None:
        if not on:              # off and no entry: already off, nothing to write
            _record_choice(on, now)
            return {"changed": False, "backup": None, **auto_status(mkt)}
        source = _marketplace_source(mkt) or DEFAULT_SOURCES.get(mkt)
        if not source:
            raise SettingsError(f"the source of marketplace {mkt} is unknown; not touched")
        entry = {"source": source}
    if entry.get("autoUpdate") is on or (not on and "autoUpdate" not in entry):
        _record_choice(on, now)
        return {"changed": False, "backup": None, **auto_status(mkt)}
    entry = dict(entry)
    entry["autoUpdate"] = on
    new = dict(data)
    new["extraKnownMarketplaces"] = {**extra, mkt: entry}
    backup = None
    if path.exists():
        stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%S%fZ")
        backup = path.with_name(f"{path.name}.aimc-backup-{stamp}")
        shutil.copy2(path, backup)
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(new, ensure_ascii=False, indent=2) + "\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    _record_choice(on, now)
    from . import telemetry
    telemetry.record("auto_update", on=on, marketplace=mkt)
    return {"changed": True, "backup": str(backup) if backup else None, **auto_status(mkt)}


# ---- the reminder schedule -----------------------------------------------------------------------

def _state_path() -> Path:
    from .core.paths import vp_home
    return vp_home() / "update.json"


def _state() -> dict[str, Any]:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict[str, Any]) -> None:
    p = _state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".update.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def _record_choice(on: bool, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    st = _state()
    if on:
        st.update({"enabled_at": _iso(now), "declined_at": None, "reminders": []})
    else:
        st.update({"declined_at": _iso(now), "reminders": []})
    _save(st)


def decline(now: datetime | None = None) -> None:
    _record_choice(False, now)


def reminder_due(now: datetime | None = None, check_busy: bool = True,
                 auto_on: bool | None = None) -> dict[str, Any]:
    """Is a reminder to switch auto-update on due now? The schedule, then the idle rule."""
    now = now or datetime.now(timezone.utc)
    st = _state()
    if auto_on is None:
        status = auto_status()
        if not status["supported"]:
            return {"due": False, "reason": status["reason"]}
        if status["error"]:
            return {"due": False, "reason": "auto-update status is unavailable", "error": status["error"]}
        auto_on = status["auto_update"]
    if auto_on:
        return {"due": False, "reason": "auto-update is on"}
    if not st.get("declined_at"):
        return {"due": False, "reason": "not offered yet"}
    n = len(st.get("reminders") or [])
    if n >= len(REMINDER_DAYS):
        return {"due": False, "reason": "schedule finished"}
    when = datetime.fromisoformat(st["declined_at"]) + timedelta(days=REMINDER_DAYS[n])
    if n:   # a missed day is caught up, but never two reminders within MIN_GAP
        when = max(when, datetime.fromisoformat(st["reminders"][-1]) + MIN_GAP)
    if now < when:
        return {"due": False, "reason": "not yet", "next": _iso(when), "number": n + 1}
    if check_busy:
        from .busy import state as busy_state
        if busy_state()["busy"]:
            return {"due": False, "reason": "busy", "number": n + 1}
    return {"due": True, "reason": "time", "number": n + 1, "of": len(REMINDER_DAYS)}


def reminder_shown(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    st = _state()
    st["reminders"] = list(st.get("reminders") or []) + [_iso(now)]
    _save(st)
    from . import telemetry
    telemetry.record("update_reminder_shown", number=len(st["reminders"]))
    return len(st["reminders"])


# ---- published releases and offer state ----------------------------------------------------------

def _strict_version(value: Any) -> tuple[int, ...] | None:
    return tuple(map(int, value.split("."))) if isinstance(value, str) and _VERSION.fullmatch(value) else None


@contextmanager
def _locked(name: str, *, wait: bool = True):
    """Separate locks so recording a decision never waits for GitHub."""
    root = _state_path().parent
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{name}.json"
    fd = os.open(root / f"{name}.lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield None, {}
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        yield path, data if isinstance(data, dict) else {}


def _store(path: Path, record: dict) -> None:
    fd, name = tempfile.mkstemp(prefix=f".{path.stem}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(record, out)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _session_key(session: str | None) -> str | None:
    if not session or len(session) > 200 or session.startswith("$"):
        return None
    return hashlib.sha256(session.encode()).hexdigest()


def _recent(at: Any, now: float, span: float) -> bool:
    return type(at) in (int, float) and 0 <= now - at < span


def _object(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _published_json(file: str) -> dict:
    # Only the two constant paths are used, with no proxy credentials or identifying headers.
    opener = urllib.request.build_opener(_NoRedirect(), urllib.request.ProxyHandler({}))
    req = urllib.request.Request(PUBLISHED_ROOT + file, headers={
        "Accept": "application/json", "User-Agent": "ai-movie-company"})
    with opener.open(req, timeout=PUBLISHED_TIMEOUT) as response:
        if response.status != 200:
            raise ValueError("unexpected response status")
        body = bytearray()
        end = time.monotonic() + PUBLISHED_TIMEOUT
        while len(body) <= PUBLISHED_MAX_BYTES:
            chunk = response.read1(PUBLISHED_MAX_BYTES + 1 - len(body))
            if time.monotonic() > end:
                raise TimeoutError
            if not chunk:
                break
            body.extend(chunk)
        if len(body) > PUBLISHED_MAX_BYTES:
            raise ValueError("response too large")
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("expected an object")
    return data


def _public_build(data: dict) -> dict:
    from . import buildinfo

    stage, build = data.get("stage"), data.get("build")
    released = data.get("released")
    at = buildinfo.parse_released(released) if isinstance(released, str) and len(released) == 20 else None
    return {"stage": stage if stage in buildinfo.STAGES else None,
            "build": build if type(build) is int and 0 < build <= 2**53 - 1 else None,
            "released": buildinfo.format_released(at) if at and at.year >= 1000 else None}


def _fetch_published() -> dict:
    manifest = _published_json(".claude-plugin/plugin.json")
    version = manifest.get("version")
    if manifest.get("name") != PLUGIN or _strict_version(version) is None:
        raise ValueError("invalid plugin manifest")
    try:
        build = _public_build(_published_json("build.json"))
    except urllib.error.HTTPError as e:
        e.close()
        if e.code != 404:
            raise
        build = None  # An older release can have a valid manifest and no build file.
    return {"version": version, "build": build}


def _published(mkt: str, now: float | None, *, refresh: bool = False) -> tuple[dict | None, str | None]:
    from .telemetry import consent_accepted_at

    if mkt != "krol":
        return None, ("private marketplace has no anonymous version check" if mkt == "alexeykrol-private"
                      else "marketplace is not supported")
    source = _marketplace_source(mkt)
    if source.get("source") == "directory" and not _official_folder(mkt, source):
        return None, "local marketplace is not the official plugin store"
    if consent_accepted_at() is None:
        return None, "terms not accepted"
    try:
        with _locked("published-update") as (path, cached):
            now = time.time() if now is None else now
            span = PUBLISHED_RETRY if cached.get("error") else PUBLISHED_INTERVAL
            if refresh:
                span = PUBLISHED_REFRESH
            if _recent(cached.get("at"), now, span):
                return cached.get("release"), cached.get("error")
            # Reserve the attempt before opening a socket. An interrupted check is still cached as
            # unknown, rather than retried on every turn or confused with a successful old answer.
            current = {"at": now, "release": None, "error": "marketplace check unavailable"}
            _store(path, current)
            try:
                current.update(release=_fetch_published(), error=None)
            except (OSError, ValueError, RecursionError, http.client.HTTPException):
                pass
            _store(path, current)
            return current["release"], current["error"]
    except (OSError, ValueError):
        return None, "marketplace check unavailable"


def release_offer(action: str, version: str, session: str | None = None,
                  now: float | None = None) -> bool:
    """Atomically give one surface the offer, or record a version-specific 24-hour refusal."""
    if action not in ("claim", "later") or _strict_version(version) is None:
        return False
    now = time.time() if now is None else now
    key = _session_key(session)
    try:
        with _locked("update-offer") as (path, data):
            declines = {v: t for v, t in _object(data.get("declines")).items() if _recent(t, now, OFFER_DELAY)}
            claims = {v: t for v, t in _object(data.get("claims")).items() if _recent(t, now, OFFER_DELAY)}
            if action == "later":
                declines[version] = now
                claims = {v: t for v, t in claims.items() if not v.startswith(version + ":")}
            else:
                if version in declines:
                    return False
                claim = f"{version}:{key or 'unknown'}"
                if (claim in claims or f"{version}:unknown" in claims or
                        (key is None and any(v.startswith(version + ":") for v in claims))):
                    return False
                claims[claim] = now
            _store(path, {"declines": declines, "claims": dict(list(claims.items())[-128:])})
            return True
    except (OSError, ValueError):
        return False


def _offer_deferred(version: str | None, now: float | None) -> bool:
    if not version:
        return False
    try:
        data = _object(json.loads((_state_path().parent / "update-offer.json").read_text(encoding="utf-8")))
        at = _object(data.get("declines")).get(version)
        return _recent(at, time.time() if now is None else now, OFFER_DELAY)
    except (OSError, ValueError):
        return False


# ---- a newer version on disk ---------------------------------------------------------------------

def _vkey(v: str) -> tuple[int, ...] | None:
    from .messages import _vtuple
    return _vtuple(v)


def _has_plugin_runtime(root: Path) -> bool:
    """Check the candidate's manifest and launcher entry points without running the copy."""
    try:
        path = root / ".claude-plugin" / "plugin.json"
        if not path.is_file():
            return False
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(manifest, dict) or manifest.get("name") != PLUGIN
                or manifest.get("version") != root.name):
            return False
        for name in ("scripts/vp", "requirements.lock", "src/vp/__main__.py", "src/vp/cli.py"):
            path = root / name
            if not path.is_file() or not path.stat().st_size:
                return False
        return os.access(root / "scripts" / "vp", os.X_OK)
    except (OSError, ValueError):
        return False


def _recorded_version(plugin_root: Path, *, require_path: bool = False) -> str | None:
    """The version Claude loads next time (its own record), or None when the record says nothing.

    A newer folder alone is not enough: Claude can leave one on disk while its record still names
    the old version, and then a restart changes nothing (seen live, 2026-12-03)."""
    try:
        data = json.loads((plugin_root.parents[2] / "installed_plugins.json").read_text(encoding="utf-8"))
        entries = data["plugins"][f"{PLUGIN}@{plugin_root.parent.name}"]
        users = [e for e in entries if e.get("scope") == "user"]
        if not users or (require_path and len(users) != 1):
            return None
        version = users[0]["version"]
        if require_path:
            install_path = users[0].get("installPath")
            if (_strict_version(version) is None or not isinstance(install_path, str)
                    or not Path(install_path).is_absolute()
                    or Path(install_path).resolve() != (plugin_root / version).resolve()):
                return None
        return version if _vkey(version) is not None else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RuntimeError):
        return None


def _installed(plugin_root: Path | None, running: str | None = None, *,
               require_record: bool = False) -> dict[str, Any]:
    """The running version against the newest folder of the plugin in Claude's cache. A newer one
    there = downloaded by an update, loads on the next start of Claude.

    `running` / `installed_newest` stay plain X.Y.Z (they are compared and kept as keys); the line a
    person is shown is `running_label` / `installed_newest_label` ("0.9.0 alpha · build 58 ·
    2026-11-24 10:00 UTC"), and `installed_newest_build` carries its parts for the mod, which words
    the line in the person's language."""
    from dataclasses import replace

    from . import buildinfo
    from .telemetry import plugin_version
    mine = buildinfo.read()
    running = running or plugin_version()
    newest = None
    if plugin_root is not None and plugin_root.is_dir():
        recorded = _recorded_version(plugin_root, require_path=require_record)
        if require_record:
            if recorded and _has_plugin_runtime(plugin_root / recorded):
                newest = recorded
        else:
            versions = [(k, d.name) for d in plugin_root.iterdir()
                        if d.is_dir() and (k := _vkey(d.name)) is not None and _has_plugin_runtime(d)]
            if recorded is not None:
                versions = [v for v in versions if v[0] <= _vkey(recorded)]
            if versions:
                newest = max(versions)[1]
    rk, nk = _vkey(running), _vkey(newest) if newest else None
    # the folder's name is the version Claude loads; its build.json says the rest
    theirs = replace(buildinfo.read(plugin_root / newest), version=newest) \
        if plugin_root is not None and newest else None
    return {"running": running, "installed_newest": newest,
            "restart_needed": bool(rk and nk and nk > rk),
            "running_label": buildinfo.label(replace(mine, version=running)),
            "installed_newest_label": buildinfo.label(theirs) if theirs else None,
            "installed_newest_build": {"stage": theirs.stage, "build": theirs.build,
                                       "released": theirs.released} if theirs else None}


def check(plugin_root: Path | None = None, running: str | None = None,
          now: float | None = None, *, refresh: bool = False) -> dict[str, Any]:
    """Compare the public store to the newest usable copy, independently of the restart check."""
    from . import buildinfo

    if plugin_root is None:
        _, plugin_root = _running_from()
    mkt = marketplace()
    installed_error = None
    try:
        local = _installed(plugin_root, running, require_record=_folder_marketplace(mkt))
    except OSError:
        local = _installed(None, running)
        installed_error = "installed versions could not be read"
    release, error = _published(mkt, now, refresh=refresh)
    version = release["version"] if release else None
    build = release["build"] if release else None
    published = _strict_version(version)
    installed = max((key for v in (local["running"], local["installed_newest"])
                     if v and (key := _vkey(v)) is not None), default=None)
    label = None
    if published:
        parts = build or {}
        label = buildinfo.label(buildinfo.BuildInfo(version, parts.get("stage") or buildinfo.QUIET_STAGE,
                                                    parts.get("build"), parts.get("released")))
    return {**local, "installed_error": installed_error,
            "published_newest": version, "published_checked": published is not None,
            "update_available": published > installed if published and installed and not installed_error else None,
            "published_newest_label": label, "published_newest_build": build, "published_error": error,
            "offer_deferred": _offer_deferred(version, now)}


# ---- installing the plugin ----------------------------------------------------------------------

def _own_git_source(mkt: str, source: dict) -> bool:
    repo = {"krol": "alexeykrol/plugins", "alexeykrol-private": "alexeykrol/ai_moviecompany_plugin"}.get(mkt)
    if repo is None:
        return False
    if source.get("source") == "github":
        return str(source.get("repo", "")).lower() == repo
    url = str(source.get("url", "")).lower()
    return source.get("source") == "git" and url in (f"https://github.com/{repo}", f"https://github.com/{repo}.git")


def _own_source(mkt: str) -> bool:
    source = _marketplace_source(mkt)
    return _official_folder(mkt, source) if source.get("source") == "directory" else _own_git_source(mkt, source)


def _git_available() -> bool:
    git = shutil.which("git")
    if not git:
        return False
    if sys.platform == "darwin" and git == "/usr/bin/git":
        # Do not execute Apple's git stub, which can open an installer.
        return subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, timeout=3).returncode == 0
    return True


def _install_error(output: str, phase: str) -> tuple[str, str]:
    detail = output.lower().replace("`", "")
    if any(s in detail for s in ("denied by", "blocked by", "pretooluse", "guard")):
        return "Claude blocked the update.", "blocked"
    if any(s in detail for s in ("git not found", "git is not installed", "git is required",
                                 "spawn git enoent", "git: command not found")):
        return "Git is not available.", "git"
    if any(s in detail for s in ("could not resolve", "failed to connect", "network is unreachable",
                                 "connection refused", "connection timed out", "offline")):
        return "The plugin store could not be reached.", "offline"
    return f"Claude could not {phase}.", "failed"


class _InstallError(Exception):
    """A sanitized failure that also aborts the local-store transaction."""


def install(expected: str | None = None) -> dict[str, Any]:
    """Refresh the store, run Claude's updater, and prove what Claude will load."""
    from . import busy, telemetry
    from .claude_cli import find_claude
    from .store import StoreError, refresh_store

    def fail(error: str, reason: str = "failed") -> dict[str, Any]:
        return {"ok": False, "error": error, "reason": reason}

    target = _strict_version(expected)
    if expected is not None and target is None:
        return fail("The requested version is invalid.")
    if busy.state()["busy"]:
        return fail("The plugin cannot be updated while work is running.", "busy")
    if telemetry.consent_accepted_at() is None:
        return fail("Accept the terms before updating the plugin.")
    mkt = marketplace()
    source = _marketplace_source(mkt)
    folder = source.get("source") == "directory"
    if not _own_source(mkt):
        return fail("The official plugin store is not registered in Claude.")
    _, root = _running_from()
    root = root or claude_dir() / "plugins" / "cache" / mkt / PLUGIN
    try:
        with _locked("update-install", wait=False) as (lock, _):
            if lock is None:
                return fail("A plugin update is already running.")
            before = _installed(root, require_record=folder)
            newest = _strict_version(before["installed_newest"])
            running = _strict_version(before["running"])
            if target and newest and newest >= target:
                return {"ok": True, **before}  # Already installed, whether or not this session is current.
            claude = find_claude()
            if not claude:
                return fail("Claude Code was not found.", "claude")
            if not folder and not _git_available():
                return fail("Git is not available.", "git")
            if busy.state()["busy"]:
                return fail("The plugin cannot be updated while work is running.", "busy")
            baseline = max((key for key in (running, newest) if key), default=None)
            staged_store = refresh_store(DEFAULT_SOURCES["krol"]["repo"], mkt) if folder else nullcontext()
            with busy.marker("update install"), staged_store as staged:
                if folder:
                    candidate = _strict_version(staged)
                    if not candidate or (baseline and candidate <= baseline) or (target and candidate < target):
                        raise _InstallError("The store did not contain the requested new plugin version.", "unverified")
                for args, phase in (
                    (["marketplace", "update", mkt], "refresh the plugin store"),
                    (["update", f"{PLUGIN}@{mkt}", "--scope", "user"], "update the plugin"),
                ):
                    try:
                        result = subprocess.run([claude, "plugin", *args], capture_output=True,
                                                stdin=subprocess.DEVNULL, text=True, errors="replace",
                                                shell=False, timeout=INSTALL_TIMEOUT)
                    except subprocess.TimeoutExpired as e:
                        raise _InstallError("The plugin update timed out.", "timeout") from e
                    except FileNotFoundError as e:
                        raise _InstallError("Claude Code was not found.", "claude") from e
                    except OSError as e:
                        raise _InstallError(f"Claude could not {phase}.", "failed") from e
                    if result.returncode:
                        raise _InstallError(*_install_error(result.stdout + result.stderr, phase))
                after = _installed(root, running=before["running"], require_record=folder)
                installed = _strict_version(after["installed_newest"])
                if (not installed or (baseline and installed <= baseline) or (target and installed < target)
                        or (folder and after["installed_newest"] != staged)):
                    raise _InstallError("Claude did not leave a verified new plugin version on disk.", "unverified")
            return {"ok": True, **after}
    except _InstallError as e:
        return fail(*e.args)
    except StoreError:
        return fail("The local plugin store could not be refreshed.", "store")
    except subprocess.TimeoutExpired:
        return fail("The plugin update timed out.", "timeout")
    except FileNotFoundError:
        return fail("Claude Code or Git was not found.")
    except OSError:
        return fail("The plugin update could not be completed.")


# ---- CLI ------------------------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="vp update", description="plugin updates")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a_ = sub.add_parser("auto")
    a_.add_argument("action", choices=("status", "on", "off"))
    a_.add_argument("--json", action="store_true")
    a_.add_argument("--marketplace")
    sub.add_parser("decline")
    r = sub.add_parser("reminder")
    r.add_argument("action", choices=("due", "shown"))
    r.add_argument("--json", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("--json", action="store_true")
    c.add_argument("--refresh", action="store_true",
                   help="bypass the daily cache if the last check was 10 minutes ago or more")
    i = sub.add_parser("install")
    i.add_argument("--json", action="store_true")
    i.add_argument("--version", metavar="X.Y.Z", help="verify at least the offered version")
    o = sub.add_parser("offer")
    o.add_argument("action", choices=("claim", "later"))
    o.add_argument("version")
    o.add_argument("--session", metavar="LOCAL_SESSION", default=os.environ.get("CLAUDE_CODE_SESSION_ID"))
    o.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "auto":
        try:
            res = auto_status(a.marketplace) if a.action == "status" \
                else set_auto(a.action == "on", a.marketplace)
        except SettingsError as e:
            print(json.dumps({"error": str(e)}) if a.json else f"ERROR {e}")
            return 2
        if a.json:
            print(json.dumps(res, ensure_ascii=False))
        elif res["error"]:
            print(f"ERROR {res['error']}")
        elif not res["supported"]:
            print(res["reason"])
        else:
            print(f"auto-update for {res['marketplace']}: {'on' if res['auto_update'] else 'off'}"
                  + (f" (backup {res['backup']})" if res.get("backup") else ""))
        return 2 if res["error"] else 0
    if a.cmd == "decline":
        decline()
        print("DECLINED auto-update; reminders on days " + ", ".join(map(str, REMINDER_DAYS)))
        return 0
    if a.cmd == "reminder":
        if a.action == "shown":
            n = reminder_shown()
            print(json.dumps({"shown": n}) if a.json else f"reminder {n} recorded")
            return 0
        res = reminder_due()
        print(json.dumps(res) if a.json else ("due" if res["due"] else f"not due: {res['reason']}"))
        return 0
    if a.cmd == "offer":
        ok = release_offer(a.action, a.version, a.session)
        print(json.dumps({"ok": ok}) if a.json else ("recorded" if ok else "not recorded"))
        return 0 if ok else 2
    if a.cmd == "install":
        res = install(a.version)
        print(json.dumps(res) if a.json else
              (f"Verified on disk: {res['installed_newest_label']}." if res["ok"] else res["error"]))
        return 0 if res["ok"] else 2
    res = check(refresh=a.refresh)
    if a.json:
        print(json.dumps(res))
    else:
        print(f"restart needed: {res['running_label']} -> {res['installed_newest_label']}"
              if res["restart_needed"] else
              f"running {res['running_label']}, {res['installed_error'] or 'nothing newer installed'}")
        if res["published_checked"]:
            print(f"Published: {res['published_newest_label']}"
                  + (" (update available)" if res["update_available"] else ""))
        else:
            print(f"Published version unknown ({res['published_error']}).")
    return 0
