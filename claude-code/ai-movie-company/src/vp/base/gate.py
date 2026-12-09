"""Infocenter v1-slim client: fail-closed consent, Telegram link binding & toggle gate."""
from __future__ import annotations

import hashlib
import hmac
import os
import posixpath
import re
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ..safety import TERMS_DISCLOSURE_VERSION
from . import paths

# Allowed terms versions for Bucket B collection (owner-approved 2026-12-07).
TERMS_ALLOWING_BASE: frozenset[str] = frozenset({"2026-12-08-alpha4"})
CENTER_URL: str | None = "https://api.alexeykrol.com/elsa/base"
CLOSED_QUEUE_EXPIRY_DAYS = 7

# Same link_key format as vp.link.KEY_RE (32 urlsafe base64 bytes -> 43 chars).
_LINK_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]$")
_YAML_ANCHOR_OR_ALIAS_RE = re.compile(r"(?:^|[\s,{}\[\]:])[&*][A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class GateState:
    open: bool
    why: str
    terms: str | None = None
    url: str | None = None
    since: datetime | None = None
    epoch: int = 0
    generation: str | None = None
    is_dev: bool = False
    dev_install_id: str | None = None
    dev_install_key: str | None = None
    enabled: bool = True  # switch preference, distinct from whether collection is allowed

    @property
    def floor(self) -> datetime | None:
        return self.since


def _strip_yaml_scalar(raw: str) -> str:
    s = raw.strip()
    if not s:
        return ""
    if s[0] in ("'", '"') and len(s) >= 2 and s[-1] == s[0]:
        return s[1:-1]
    if "#" in s:
        s = s.split("#", 1)[0].strip()
    return s


def _parse_yaml_bool_or_str(raw: str) -> Any:
    s = _strip_yaml_scalar(raw)
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~", ""):
        return None
    return s


def _strip_quoted_segments(line: str) -> str:
    """Remove single/double quoted string contents so anchor/alias checks ignore string literals."""
    out: list[str] = []
    i = 0
    n = len(line)
    in_q: str | None = None
    while i < n:
        ch = line[i]
        if in_q is not None:
            if ch == "\\" and in_q == '"' and i + 1 < n:
                i += 2
                continue
            if ch == in_q:
                in_q = None
            i += 1
            continue
        if ch in ("'", '"'):
            in_q = ch
            out.append(" ")
            i += 1
            continue
        if ch == "#":
            break
        out.append(ch)
        i += 1
    return "".join(out)


def _read_yaml_stdlib_fallback(text: str) -> tuple[bool, dict[str, Any]]:
    """Minimal fail-closed stdlib YAML reader for gate-relevant keys (base.*, dev.base.*)."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        # Fail closed on YAML anchors (&), aliases (*), or merge keys (<<:) that we cannot expand safely.
        unquoted = _strip_quoted_segments(raw_line)
        if _YAML_ANCHOR_OR_ALIAS_RE.search(unquoted):
            return False, {}
        if stripped.startswith("- ") or stripped == "-":
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if "\t" in raw_line[:indent]:
            return False, {}
        if ":" not in stripped:
            continue
        key_raw, val_raw = stripped.split(":", 1)
        key = _strip_yaml_scalar(key_raw)
        if not key:
            continue
        if key == "<<":
            return False, {}
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        val_clean = val_raw.strip()
        if not val_clean or val_clean.startswith("#"):
            child: dict[str, Any] = {}
            parent[key] = child
            stack.append((indent, child))
        elif val_clean.startswith("{"):
            if not val_clean.endswith("}"):
                return False, {}
            inner = val_clean[1:-1].strip()
            child = {}
            if inner:
                for part in inner.split(","):
                    if ":" not in part:
                        return False, {}
                    ik, iv = part.split(":", 1)
                    ik_clean = _strip_yaml_scalar(ik)
                    if ik_clean == "<<":
                        return False, {}
                    if ik_clean:
                        child[ik_clean] = _parse_yaml_bool_or_str(iv)
            parent[key] = child
        else:
            parent[key] = _parse_yaml_bool_or_str(val_clean)
    return True, root


def _read_yaml_safe(path: Path) -> tuple[bool, dict[str, Any]]:
    if not path.exists():
        return True, {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False, {}
    try:
        import yaml  # type: ignore[import-untyped]
    except ModuleNotFoundError:
        return _read_yaml_stdlib_fallback(text)
    try:
        data = yaml.safe_load(text)
        if data is None:
            return True, {}
        if not isinstance(data, dict):
            return False, {}
        return True, data
    except Exception:  # noqa: BLE001
        return False, {}


def _read_consent(home: Path) -> tuple[bool, str | None, datetime | None]:
    """Read consent.json, failing closed on invalid timestamps or an outdated disclosure."""
    cpath = home / "consent.json"
    if not cpath.exists():
        return True, None, None
    data = paths.read_json(cpath)
    if not data:
        return False, None, None
    if data.get("withdrawn_at"):
        return True, None, None
    ver_raw = data.get("version")
    if ver_raw is None:
        return True, None, None
    if not isinstance(ver_raw, str) or not ver_raw.strip():
        return False, None, None
    ver = ver_raw.strip()
    at = paths.parse_time(data.get("accepted_at"))
    if at is None:
        return False, None, None
    if ver == "2026-12-08-alpha4":
        if data.get("disclosure") != TERMS_DISCLOSURE_VERSION:
            return True, None, None
    return True, ver, at


def _read_active_link(home: Path) -> tuple[str, datetime] | None:
    """Return (sha256(link_key), linked_at) if Telegram link.json is active and valid, else None."""
    lpath = home / "link.json"
    if not lpath.is_file():
        return None
    doc = paths.read_json(lpath)
    if not doc:
        return None
    key = doc.get("link_key")
    if not isinstance(key, str) or not _LINK_KEY_RE.fullmatch(key):
        return None
    revoking = doc.get("revoking")
    if isinstance(revoking, list) and key in revoking:
        return None
    linked_at = paths.parse_time(doc.get("linked_at"))
    if linked_at is None:
        return None
    key_hash = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return key_hash, linked_at


def _resolve_url(home: Path, cfg: dict[str, Any], is_dev: bool) -> str | None:
    env_url = os.environ.get("AIMC_BASE_URL", "").strip()
    if env_url:
        return env_url.rstrip("/")
    if is_dev:
        dev = cfg.get("dev") if isinstance(cfg.get("dev"), dict) else {}
        dbase = dev.get("base") if isinstance(dev.get("base"), dict) else {}
        if isinstance(dbase.get("url"), str) and dbase["url"].strip():
            return dbase["url"].strip().rstrip("/")
        return None
    ident = paths.read_json(paths.identity_path(home))
    if isinstance(ident.get("url"), str) and ident["url"].strip():
        return ident["url"].strip().rstrip("/")
    return CENTER_URL.rstrip("/") if CENTER_URL else None


def _canonical_url(raw: str) -> tuple[str, str, int | None, str] | None:
    """Parse and canonicalize a URL to (scheme, host, port, norm_path) for safe destination comparison."""
    s = raw.strip()
    if not s:
        return None
    try:
        parts = urllib.parse.urlsplit(s)
        port = parts.port
    except ValueError:
        return None
    scheme = (parts.scheme or "").lower()
    host = (parts.hostname or "").lower().rstrip(".")
    if not scheme or not host:
        return None
    if port is None:
        if scheme == "https":
            port = 443
        elif scheme == "http":
            port = 80
    raw_path = urllib.parse.unquote(parts.path or "")
    collapsed = re.sub(r"/+", "/", raw_path)
    norm_path = posixpath.normpath(collapsed) if collapsed else ""
    if norm_path in (".", "/"):
        norm_path = ""
    else:
        norm_path = norm_path.rstrip("/")
    return scheme, host, port, norm_path


def _targets_production(url: str) -> bool:
    """True when `url` resolves to the production Infocenter endpoint (case/port/slash-insensitive)."""
    if not CENTER_URL:
        return False
    target = _canonical_url(url)
    prod = _canonical_url(CENTER_URL)
    if target is None or prod is None:
        return True  # fail closed on unparseable URL
    t_scheme, t_host, t_port, t_path = target
    p_scheme, p_host, p_port, p_path = prod
    if (t_scheme, t_host, t_port) != (p_scheme, p_host, p_port):
        return False
    return t_path == p_path or (bool(p_path) and t_path.startswith(p_path + "/"))


def _read_auth_epoch(home: Path) -> int:
    gs = paths.read_json(paths.gate_state_path(home))
    try:
        return max(0, int(gs.get("auth_epoch", 0) or 0))
    except (TypeError, ValueError):
        return 0


def bump_auth_epoch(home: Path | None = None) -> int:
    """Monotonically advance persisted authorization epoch so pre-off workers cannot resume after re-enable."""
    h = home or paths.vp_home()
    paths.ensure_base_dir(h)
    gs = paths.read_json(paths.gate_state_path(h))
    try:
        cur = max(0, int(gs.get("auth_epoch", 0) or 0))
    except (TypeError, ValueError):
        cur = 0
    nxt = cur + 1
    gs["auth_epoch"] = nxt
    paths.atomic_write_json(paths.gate_state_path(h), gs)
    return nxt


def _evaluate_dev(h: Path, cfg: dict[str, Any], dev_base: dict[str, Any]) -> GateState:
    """Strictly isolated dev fixture gate: requires explicit install_id + install_key + url."""
    dev_id = dev_base.get("install_id") if isinstance(dev_base.get("install_id"), str) else ""
    dev_key = dev_base.get("install_key") if isinstance(dev_base.get("install_key"), str) else ""
    dev_id = dev_id.strip()
    dev_key = dev_key.strip()
    url = _resolve_url(h, cfg, is_dev=True)
    if len(dev_id) < 16 or len(dev_key) < 24 or not url:
        return GateState(False, "dev.base incomplete (requires install_id, install_key, url)")
    if _canonical_url(url) is None:
        return GateState(False, "dev.base invalid url")
    if _targets_production(url) and os.environ.get("AIMC_BASE_ALLOW_DEV", "").strip() != "1":
        return GateState(False, "dev.base cannot target production without AIMC_BASE_ALLOW_DEV=1")
    since: datetime | None = None
    if "since" in dev_base and dev_base.get("since") is not None:
        since = paths.parse_time(dev_base.get("since"))
        if since is None:
            return GateState(False, "invalid dev.base.since")
    else:
        gs = paths.read_json(paths.gate_state_path(h))
        since = paths.parse_time(gs.get("since"))
    key_fp = hashlib.sha256(dev_key.encode("utf-8")).hexdigest()[:16]
    auth_epoch = _read_auth_epoch(h)
    gen = f"dev:{dev_id}:{key_fp}:ae{auth_epoch}"
    return GateState(
        True,
        "dev.base.enabled",
        terms="dev",
        url=url,
        since=since,
        generation=gen,
        is_dev=True,
        dev_install_id=dev_id,
        dev_install_key=dev_key,
    )


def evaluate(home: Path | None = None) -> GateState:
    """Pure read-only evaluation of whether collection is allowed right now."""
    h = home or paths.vp_home()
    if os.environ.get("AIMC_BASE", "").strip().lower() in ("0", "off", "false", "no"):
        return GateState(False, "env AIMC_BASE=off", enabled=False)
    if paths.off_flag_path(h).exists():
        return GateState(False, "disabled by vp base off", enabled=False)
    if paths.purge_pending_path(h).exists():
        return GateState(False, "purge pending")

    ok_cfg, cfg = _read_yaml_safe(h / "config.yaml")
    if not ok_cfg:
        return GateState(False, "invalid config.yaml")

    base_cfg = cfg.get("base") if isinstance(cfg.get("base"), dict) else {}
    if base_cfg.get("enabled") is False:
        return GateState(False, "base.enabled is false", enabled=False)

    dev_cfg = cfg.get("dev") if isinstance(cfg.get("dev"), dict) else {}
    dev_base = dev_cfg.get("base") if isinstance(dev_cfg.get("base"), dict) else {}
    if dev_base.get("enabled") is True:
        return _evaluate_dev(h, cfg, dev_base)

    ok_c, ver, accepted_at = _read_consent(h)
    if not ok_c:
        return GateState(False, "invalid consent.json")
    if not ver or ver not in TERMS_ALLOWING_BASE or accepted_at is None:
        return GateState(False, f"terms '{ver or 'none'}' do not allow base collection")

    link_info = _read_active_link(h)
    if link_info is None:
        return GateState(False, "Telegram link inactive or invalid")
    link_key_hash, linked_at = link_info

    ident = paths.read_json(paths.identity_path(h))
    iid = ident.get("install_id")
    ikey = ident.get("key")
    if not (isinstance(iid, str) and len(iid) >= 16 and isinstance(ikey, str) and len(ikey) >= 24):
        return GateState(False, "not linked with Telegram (no base credentials)")

    saved_at = paths.parse_time(ident.get("saved_at"))
    if saved_at is None:
        return GateState(False, "not linked with Telegram (missing credentials saved_at)")

    ident_lkh = ident.get("link_key_hash")
    if not isinstance(ident_lkh, str) or not ident_lkh or not hmac.compare_digest(ident_lkh, link_key_hash):
        return GateState(False, "not linked with Telegram (credentials unbound to current link)")

    since = max(accepted_at, saved_at, linked_at)
    accepted_iso = accepted_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    auth_epoch = _read_auth_epoch(h)
    generation = f"{ver}:{accepted_iso}:{link_key_hash[:16]}:{iid}:ae{auth_epoch}"
    url = _resolve_url(h, cfg, is_dev=False)
    return GateState(
        True,
        f"terms {ver}",
        terms=ver,
        url=url,
        since=since,
        generation=generation,
        is_dev=False,
    )


def sync(home: Path | None = None) -> GateState:
    """Evaluate gate, persist forward-only gate-state.json & gate.json mirror when active."""
    h = home or paths.vp_home()
    ev = evaluate(h)
    now = paths.now_utc().replace(microsecond=0)
    bdir = paths.base_dir(h)

    if not ev.open:
        if bdir.exists():
            gs = paths.read_json(paths.gate_state_path(h))
            closed_at = paths.parse_time(gs.get("closed_at"))
            if closed_at is None or gs.get("was_open") is True:
                gs["was_open"] = False
                gs["generation"] = None
                if closed_at is None:
                    gs["closed_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
                paths.atomic_write_json(paths.gate_state_path(h), gs)
            elif now - closed_at >= timedelta(days=CLOSED_QUEUE_EXPIRY_DAYS) and not paths.purge_pending_path(h).exists():
                paths.purge_queue(h, keep_identity=True)
            paths.atomic_write_json(
                paths.gate_mirror_path(h),
                {"open": False, "why": ev.why, "generation": None},
            )
        return ev

    paths.ensure_base_dir(h)
    gs = paths.read_json(paths.gate_state_path(h))
    epoch = int(gs.get("epoch", 0))
    since = paths.parse_time(gs.get("since"))
    prev_gen = gs.get("generation")
    if not gs.get("was_open") or since is None or prev_gen != ev.generation:
        epoch += 1
        since = max(now, ev.since) if ev.since is not None else now
    elif ev.since is not None and ev.since > since:
        since = ev.since

    new_gs = {
        "was_open": True,
        "epoch": epoch,
        "auth_epoch": _read_auth_epoch(h),
        "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "closed_at": None,
        "terms": ev.terms,
        "generation": ev.generation,
        "is_dev": ev.is_dev,
    }
    paths.atomic_write_json(paths.gate_state_path(h), new_gs)
    paths.atomic_write_json(
        paths.gate_mirror_path(h),
        {
            "open": True,
            "why": ev.why,
            "terms": ev.terms,
            "url": ev.url,
            "since": new_gs["since"],
            "epoch": epoch,
            "generation": ev.generation,
            "is_dev": ev.is_dev,
        },
    )
    return GateState(
        open=True,
        why=ev.why,
        terms=ev.terms,
        url=ev.url,
        since=since,
        epoch=epoch,
        generation=ev.generation,
        is_dev=ev.is_dev,
        dev_install_id=ev.dev_install_id,
        dev_install_key=ev.dev_install_key,
    )


def observe(home: Path | None = None) -> GateState:
    """Fast hook-side read of gate.json mirror, cross-checked against live consent/link/identity."""
    h = home or paths.vp_home()
    if paths.off_flag_path(h).exists():
        return GateState(False, "disabled by vp base off")
    if os.environ.get("AIMC_BASE", "").strip().lower() in ("0", "off", "false", "no"):
        return GateState(False, "env AIMC_BASE=off")
    if paths.purge_pending_path(h).exists():
        return GateState(False, "purge pending")
    mirror = paths.read_json(paths.gate_mirror_path(h))
    if mirror.get("open") is not True:
        return GateState(False, str(mirror.get("why") or "gate closed"))
    mirror_gen = mirror.get("generation")
    mirror_since = paths.parse_time(mirror.get("since"))
    if not isinstance(mirror_gen, str) or not mirror_gen or mirror_since is None:
        return GateState(False, "stale or incomplete gate mirror")

    # Cross-check live authoritative state (pure stdlib JSON/YAML reads, <1ms) so a stale
    # open mirror NEVER permits writes after withdraw, unlink, off, or config change.
    ev = evaluate(h)
    if not ev.open or ev.generation != mirror_gen:
        return GateState(False, ev.why if not ev.open else "gate generation mismatch")
    since = max(mirror_since, ev.since) if ev.since is not None else mirror_since
    return GateState(
        open=True,
        why=ev.why,
        terms=ev.terms,
        url=ev.url,
        since=since,
        epoch=int(mirror.get("epoch", 0)),
        generation=ev.generation,
        is_dev=ev.is_dev,
        dev_install_id=ev.dev_install_id,
        dev_install_key=ev.dev_install_key,
    )
