"""Elsa's registry of connections: which services she has used and how.

`<vp_home>/connections.json` (mode 0600) remembers, per service and per way of connecting
(`key`, `connector`, `oauth`, `link`), when it first worked and when it last worked. It lives
outside the plugin, so it survives updates. It never holds a key, token, account name, e-mail
or URL: every value is a fixed word from this module or a time the code writes itself.

Why: a connection made through a Claude connector (the ElevenLabs `creative_*` tools) leaves no
local trace. Without this file Elsa forgets that a service worked before and asks for a key.

Commands:
  vp connections status [--json]      registry merged with what the engine sees on this Mac now
  vp connections note <service> --via key|connector|oauth|link [--ok] [--note WORD]
                                      record a connection Elsa used (idempotent)

Hooks write the registry by themselves: `vp keys set` / `forget`, a YouTube login,
a Telegram link redeem / unlink. A hook never fails the command it sits in.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping

from .core.io import atomic_write, now_iso
from .core.paths import vp_home

FILE = "connections.json"
LOCK = ".connections.lock"
VERSION = 1

SERVICES = ("elevenlabs", "youtube", "pexels", "pixabay", "gemini", "openai", "kling", "telegram")
VIAS = ("key", "connector", "oauth", "link")
# what a connection was used for; the only free-standing word a record may carry
NOTES = ("voice", "music", "speech_to_text", "stock", "images", "video", "upload", "bot")
KEY_SERVICES = ("elevenlabs", "pexels", "pixabay", "gemini", "openai", "kling")

_TS = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|\+00:00)")
_FIELDS = ("first_at", "last_ok_at", "removed_at")


class RegistryUnreadable(Exception):
    pass


def _home(home: str | os.PathLike | None) -> Path:
    return Path(home).expanduser() if home else vp_home()


def registry_path(home: str | os.PathLike | None = None) -> Path:
    return _home(home) / FILE


@contextlib.contextmanager
def _lock(home: str | os.PathLike | None) -> Iterator[None]:
    h = _home(home)
    h.mkdir(parents=True, exist_ok=True)
    fd = os.open(h / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _clean(doc: Any) -> dict[str, dict[str, dict[str, str]]]:
    """Only known services, ways, fields and well-formed times survive a read."""
    if not isinstance(doc, dict) or not isinstance(doc.get("services"), dict):
        raise RegistryUnreadable()
    out: dict[str, dict[str, dict[str, str]]] = {}
    for svc, vias in doc["services"].items():
        if svc not in SERVICES or not isinstance(vias, dict):
            continue
        for via, rec in vias.items():
            if via not in VIAS or not isinstance(rec, dict):
                continue
            row = {k: rec[k] for k in _FIELDS if isinstance(rec.get(k), str) and _TS.fullmatch(rec[k])}
            if rec.get("note") in NOTES:
                row["note"] = rec["note"]
            if row.get("first_at"):
                out.setdefault(svc, {})[via] = row
    return out


def load(home: str | os.PathLike | None = None) -> dict[str, dict[str, dict[str, str]]]:
    """{service: {via: record}}; {} when there is no file. RegistryUnreadable when it is broken."""
    p = registry_path(home)
    if not p.exists():
        return {}
    try:
        return _clean(json.loads(p.read_text(encoding="utf-8")))
    except (OSError, ValueError, UnicodeDecodeError):
        raise RegistryUnreadable() from None


def _save(services: dict[str, Any], home: str | os.PathLike | None) -> None:
    p = registry_path(home)
    atomic_write(p, json.dumps({"version": VERSION, "services": services},
                               ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    os.chmod(p, 0o600)


def _set_aside(home: str | os.PathLike | None) -> Path:
    """A broken registry is never overwritten: it is kept next to the new one as .bad."""
    p = registry_path(home)
    bad = p.with_name(p.name + ".bad")
    if bad.exists():
        bad = p.with_name(f"{p.name}.bad-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}")
    os.replace(p, bad)
    return bad


def _update(home: str | os.PathLike | None, change) -> tuple[dict[str, Any], Path | None]:
    with _lock(home):
        set_aside = None
        try:
            services = load(home)
        except RegistryUnreadable:
            set_aside = _set_aside(home)
            services = {}
        result = change(services)
        _save(services, home)
    return result, set_aside


def _check(service: str, via: str, note: str | None = None) -> None:
    if service not in SERVICES:
        raise ValueError(f"unknown service {service!r}; known: {', '.join(SERVICES)}")
    if via not in VIAS:
        raise ValueError(f"unknown way {via!r}; known: {', '.join(VIAS)}")
    if note is not None and note not in NOTES:
        raise ValueError(f"unknown note {note!r}; known: {', '.join(NOTES)}")


def record(service: str, via: str, *, ok: bool = True, note: str | None = None,
           home: str | os.PathLike | None = None) -> tuple[dict[str, str], Path | None]:
    """Remember that `service` is connected `via`. Idempotent: first_at is kept; `ok` moves
    last_ok_at to now; a record that was removed comes back. Returns (record, .bad path or None)."""
    _check(service, via, note)

    def change(services: dict[str, Any]) -> dict[str, str]:
        now = now_iso()
        rec = services.setdefault(service, {}).setdefault(via, {"first_at": now})
        rec.pop("removed_at", None)
        if ok:
            rec["last_ok_at"] = now
        if note:
            rec["note"] = note
        return dict(rec)

    return _update(home, change)


def mark_removed(service: str, via: str, home: str | os.PathLike | None = None) -> dict[str, str] | None:
    """The connection is gone (key forgotten, login revoked, link off). History is kept."""
    _check(service, via)

    def change(services: dict[str, Any]) -> dict[str, str] | None:
        rec = services.get(service, {}).get(via)
        if rec is None:
            return None
        rec["removed_at"] = now_iso()
        return dict(rec)

    return _update(home, change)[0]


# ---- hooks: a few lines at the places where the engine itself knows -----------------------------

def remember(service: str, via: str, home: str | os.PathLike | None = None) -> None:
    """Hook for a connection that just worked. Never raises."""
    try:
        record(service, via, ok=True, home=home)
    except Exception:  # noqa: BLE001 - the registry must never fail the original command
        pass
    if service != "telegram":
        from .link import emit_service
        emit_service(service)   # once per link; never raises


def forget(service: str, via: str, home: str | os.PathLike | None = None) -> None:
    """Hook for a connection that was just removed. Never raises."""
    try:
        mark_removed(service, via, home)
    except Exception:  # noqa: BLE001
        pass
    if service != "telegram":
        from .link import forget_service
        forget_service(service)


# ---- live facts: cheap, offline, never a secret ------------------------------------------------

def _live_key(service: str, home: str | os.PathLike | None,
              environ: Mapping[str, str] | None) -> dict[str, Any] | None:
    from . import keys
    try:
        key, src = keys.lookup(service, home, environ)
    except Exception:  # noqa: BLE001
        return None
    if not key:
        return None
    return {"source": "env" if str(src).startswith("env:") else "file", "fingerprint": keys.fingerprint(key)}


def _youtube_token(home: str | os.PathLike | None) -> bool:
    """The same file `vp youtube status` checks first (youtube.token_path), without the network."""
    from .core.config import YOUTUBE_TOKEN_FILE, config_path, load_config
    h = _home(home)
    try:
        token = None
        if config_path(h).exists():
            token = (load_config(h).get("youtube") or {}).get("token_path")
        token = token or str(h / YOUTUBE_TOKEN_FILE)
        return Path(str(token)).expanduser().is_file()
    except Exception:  # noqa: BLE001
        return False


def _telegram_linked() -> bool:
    try:
        from . import link
        return bool(link.status().get("linked"))
    except Exception:  # noqa: BLE001
        return False


def live_facts(home: str | os.PathLike | None = None,
               environ: Mapping[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """{service: {via: detail}} for what this Mac proves right now."""
    facts: dict[str, dict[str, Any]] = {}
    for s in KEY_SERVICES:
        k = _live_key(s, home, environ)
        if k:
            facts.setdefault(s, {})["key"] = k
    if _youtube_token(home):
        facts.setdefault("youtube", {})["oauth"] = {}
    if _telegram_linked():
        facts.setdefault("telegram", {})["link"] = {}
    return facts


def _day(ts: str | None) -> str | None:
    return ts[:10] if ts else None


def status(home: str | os.PathLike | None = None,
           environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Registry merged with live facts, one row per service. Never contains a secret."""
    try:
        reg, registry = load(home), ("ok" if registry_path(home).exists() else "empty")
    except RegistryUnreadable:
        reg, registry = {}, "unreadable"
    live = live_facts(home, environ)
    rows = []
    for s in SERVICES:
        recs, now = reg.get(s, {}), live.get(s, {})
        vias: dict[str, Any] = {}
        for v in VIAS:
            r = recs.get(v)
            if r is None and v not in now:
                continue
            row = {"live": v in now, "since": (r or {}).get("first_at"),
                   "last_ok": (r or {}).get("last_ok_at"), "removed_at": (r or {}).get("removed_at")}
            if r and r.get("note"):
                row["note"] = r["note"]
            if v == "key" and v in now:
                row.update(now[v])
            vias[v] = row
        live_vias = [v for v in VIAS if vias.get(v, {}).get("live")]
        kept = [v for v in VIAS if v in vias and not vias[v]["live"] and not vias[v]["removed_at"]]
        kept.sort(key=lambda v: vias[v]["last_ok"] or vias[v]["since"] or "", reverse=True)
        via = (live_vias or kept or [None])[0]
        chosen = vias.get(via, {}) if via else {}
        rows.append({"service": s, "connected": bool(live_vias or kept), "via": via,
                     "since": chosen.get("since"), "last_ok": chosen.get("last_ok"),
                     "remembered_only": not live_vias and bool(kept), "vias": vias})
    return {"registry": registry, "services": rows}


def _line(r: dict[str, Any]) -> str:
    if not r["connected"]:
        gone = [v for v, d in r["vias"].items() if d.get("removed_at")]
        return f"{r['service']}: not connected" + (f" (was via {', '.join(gone)})" if gone else "")
    bits = []
    if r["remembered_only"]:
        bits.append("remembered only, nothing on this Mac proves it now")
    if r["since"]:
        bits.append(f"since {_day(r['since'])}")
    if r["last_ok"]:
        bits.append(f"last ok {_day(r['last_ok'])}")
    other = [v for v, d in r["vias"].items() if v != r["via"] and (d["live"] or not d["removed_at"])]
    if other:
        bits.append("also via " + ", ".join(other))
    return f"{r['service']}: connected via {r['via']}" + (f" ({'; '.join(bits)})" if bits else "")


# ---- CLI ---------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vp connections")
    sub = ap.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("status", help="which services Elsa is connected to and how (never a key)")
    st.add_argument("--json", action="store_true")
    no = sub.add_parser("note", help="record a connection Elsa used")
    no.add_argument("service", choices=SERVICES)
    no.add_argument("--via", required=True, choices=VIAS)
    no.add_argument("--ok", action="store_true", help="it worked just now (updates last ok)")
    no.add_argument("--note", choices=NOTES, help="what it was used for")
    a = ap.parse_args(argv)

    if a.cmd == "status":
        doc = status()
        if a.json:
            print(json.dumps(doc, ensure_ascii=False, indent=1))
        else:
            if doc["registry"] == "unreadable":
                print(f"WARNING: {FILE} could not be read; showing only what this Mac proves now")
            for r in doc["services"]:
                print(_line(r))
        return 0
    try:
        rec, bad = record(a.service, a.via, ok=a.ok, note=a.note)
    except OSError:
        print(f"NOT RECORDED: {FILE} could not be written")
        return 2
    if bad is not None:
        print(f"note: the old registry could not be read; kept as {bad.name}, a new one started")
    print(f"recorded: {a.service} via {a.via}"
          + (f" (last ok {rec['last_ok_at']})" if rec.get("last_ok_at") else f" (since {rec['first_at']})"))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
