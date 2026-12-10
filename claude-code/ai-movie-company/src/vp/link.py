"""Telegram pairing, closed milestones and project states, without telemetry identity or project content."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import timezone
from pathlib import Path
from typing import Any, Iterator

from .core.io import atomic_write, now_iso, parse_iso
from .core.paths import vp_home

DEFAULT_URL = "https://aikrol.questtales.com/elsa-bot/api/v1"
REDEEM_LOCK = ".link-redeem.lock"
DEFERRED_LOCK = ".link-deferred.lock"
REPORT_LOCK = ".link-report.lock"
REPORT_WANTED = ".link-report.wanted"
CODE_RE = re.compile(r"[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{8}")
# The last base64url character of exactly 32 bytes has two zero padding bits.
KEY_RE = re.compile(r"[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]")
KINDS = frozenset({"project_started", "video_ready"})
# A service connected to Elsa: only its name from this list (terms 2026-12-04-alpha3 and later).
SERVICE_KIND = "service_connected"
SERVICE_NAMES = frozenset({"elevenlabs", "youtube", "pexels", "pixabay", "gemini", "openai"})
# The bot accepts service_connected since 0b570b1 (live 2026-12-04 05:55Z).
SEND_SERVICES = True
ROUTES = frozenset({"recording", "text"})
# The state of one project, sent whole every time: the latest one replaces the earlier ones.
STATE_KIND = "project_state"
STATES = frozenset({"work", "waiting", "failed", "done"})
STEP_STATES = frozenset({"todo", "current", "waiting", "failed", "done"})
MAX_PROJECTS = 200      # local numbers kept per link
REPORT_LIMIT = 10       # the most recent projects looked at per report
RETRY_S = 120           # an unconfirmed state is not sent again sooner
QUIET_HOURS = (22, 9)   # local time: the bot delivers without sound
# Projects last worked on before the link go to the bot as "known": shown in /plan, never announced.
# The bot accepts "known" since b278b9e (live 2026-12-04 04:45Z); an older bot answers 422.
SEND_KNOWN = True
TIMEOUT = 5.0  # callers are detached workers, or the person is waiting for this answer
QUIET_REVOKE_TIMEOUT = 1.0
# Accepted terms are told to the bot once per link and version, so it does not ask for consent again
# (owner, 2026-12-09). A failed report is tried again at most once an hour.
TERMS_RETRY_S = 3600
# The current position of the "send conversations" switch is told to the bot after every new link and
# every change; off also stops the bot's own texts going to the center (owner, 2026-12-09).
COLLECT_RETRY_S = 300
BACKOFF = (0.15, 0.35)
# Private one-turn handoff from hooks/journal_prompt.py, not an expiry on the invite itself.
DIALOG_MAX_AGE = 600
REDEEM_REASONS = {
    "used": "This code has already been used.",
    "unknown": "The bot does not recognise this code.",
    "locked": "Please try again later because there have been too many attempts.",
    "revoked": "The bot no longer accepts this Telegram link.",
}
LINKED_LINE = ("Я связалась с Эльзой в Telegram. Там можно спросить меня и оставить отзыв. "
               "Отключить — в моей панели: «Настройки» → «Telegram».")


def _path() -> Path:
    return vp_home() / "link.json"


@contextlib.contextmanager
def _lock(name: str = ".link.lock", *, blocking: bool = True) -> Iterator[None]:
    # Lock stable inodes, not link.json (which is replaced atomically). The state lock
    # never spans HTTP, so status and milestone callers do not wait for the network.
    home = vp_home()
    home.mkdir(parents=True, exist_ok=True)
    fd = os.open(home / name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield
    finally:
        os.close(fd)


def _read() -> dict[str, Any]:
    try:
        doc = json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(doc, dict):
        raise ValueError("Invalid Telegram link state")
    return doc


def _save(doc: dict[str, Any]) -> None:
    # atomic_write uses a private 0600 mkstemp in this same directory.
    atomic_write(_path(), json.dumps(doc) + "\n")


def _is_key(key: Any) -> bool:
    return isinstance(key, str) and KEY_RE.fullmatch(key) is not None


def _generation(key: str) -> str:
    return hashlib.sha256(key.encode("ascii")).hexdigest()


def _accepted() -> bool:
    from .safety import consent_state
    return consent_state()["accepted"]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _post(path: str, body: dict[str, Any], key: str | None = None, *,
          timeout: float = TIMEOUT) -> tuple[int, dict[str, Any]]:
    try:
        req = urllib.request.Request(DEFAULT_URL + path, json.dumps(body).encode("utf-8"),
                                     {"Content-Type": "application/json"}, method="POST")
        if key is not None:
            req.add_unredirected_header("Authorization", "Bearer " + key)
        # Use neither an environment proxy nor an HTTP redirect for the bearer or invite code.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        try:
            response = opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            response = e
        with response:
            status = response.code
            # Milestones and unlink have no response data that we need to process.
            if path not in ("/link/redeem", "/infocenter/credentials") or not (status == 200 or 400 <= status < 500):
                return status, {}
            try:
                result = json.loads(response.read(4096))
            except (OSError, ValueError):
                result = {}
            return status, result if isinstance(result, dict) else {}
    except Exception:
        # A URL error or a bad server response can carry secrets. Do not expose either.
        return 0, {}


def _invite_path() -> Path:
    return vp_home() / "invite-code"


def _install_code() -> str | None:
    try:
        with os.fdopen(os.open(_invite_path(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK),
                       "rb") as source:
            mode = os.fstat(source.fileno()).st_mode
            if stat.S_ISREG(mode) and stat.S_IMODE(mode) == 0o600:
                code = source.read(10).removesuffix(b"\n").decode("ascii")
                return code if CODE_RE.fullmatch(code) else None
    except (OSError, UnicodeError):
        pass
    return None


def _redeem(code: str, *, notify: bool = False) -> tuple[int, str]:
    """Redeem under the redeem lock, persisting the same key across lost responses."""
    if not _accepted():
        return 5, "Accept the current terms before using an invite code."
    from .telemetry import plugin_version  # release metadata only, not telemetry state
    version = plugin_version()
    digest = hashlib.sha256(code.encode("ascii")).hexdigest()
    with _lock():
        doc = _read()
        # An installer retry and a fresh code typed in the dialog must not overwrite
        # one another's key. Store neither plaintext code, and use null for revocation.
        pending = doc.get("pending", {})
        key = pending.get(digest)
        if digest in pending and key is None:
            return 2, REDEEM_REASONS["revoked"]
        if not _is_key(key):
            key = secrets.token_urlsafe(32)
        if key in doc.get("revoking", []):
            return 2, REDEEM_REASONS["revoked"]
        if key != pending.get(digest):
            pending[digest] = key
            doc["pending"] = pending
            _save(doc)
    if not _accepted():
        return 5, "Accept the current terms before using an invite code."
    status, result = _post("/link/redeem", {"code": code, "plugin_version": version, "link_key": key})
    confirmed = status == 200 and result.get("activated") is True
    reason = result.get("reason") if 400 <= status < 500 else None
    if status == 429:
        reason = "locked"
    linked_at_saved: str | None = None
    if confirmed or reason in ("used", "unknown") or (status == 401 and reason == "revoked"):
        with _lock():
            doc = _read()  # A milestone on the previous confirmed link may have updated it.
            pending = doc.pop("pending")
            if confirmed:
                at = now_iso()
                linked_at_saved = at
                # The accepted terms go to the bot by /link/terms (report_terms) for a new link too:
                # the bot must not have to infer them from the plugin version of the redeem.
                doc = {**_off_state(doc), "activated_at": at, "linked_at": at, "link_key": key, "seq": 0}
                if notify:
                    doc["link_on_notice"] = True
            if reason == "revoked":
                # Keep the installer file, but never retry a revoked key on session start.
                pending[digest] = None
            else:
                pending.pop(digest, None)
            if pending:
                doc["pending"] = pending
            _save(doc)
        if (confirmed or reason in ("used", "unknown")) and _install_code() == code:
            _invite_path().unlink(missing_ok=True)
    if confirmed:
        ic = result.get("infocenter")
        try:
            from .base import client as base_client
            from .base import gate as base_gate
            with _lock():
                cur = _read()
                still_same = cur.get("link_key") == key and key not in (cur.get("revoking") or [])
                cur_linked_at = cur.get("linked_at") or linked_at_saved
            if still_same:
                if isinstance(ic, dict) and ic.get("install_id") and ic.get("install_key"):
                    base_client.save_credentials(
                        ic.get("install_id"),
                        ic.get("install_key"),
                        ic.get("url"),
                        link_key_hash=_generation(key),
                        linked_at=cur_linked_at if isinstance(cur_linked_at, str) else None,
                    )
                else:
                    base_client.clear_credentials()
                base_gate.sync()
        except Exception:
            pass
        from .connections import remember
        remember("telegram", "link")   # Elsa's registry of connections; never fails this
        return 0, LINKED_LINE
    if isinstance(reason, str) and reason in REDEEM_REASONS:
        return 2, REDEEM_REASONS[reason]
    return 2, "The bot did not confirm activation."


def _needs_base_credentials(doc: dict[str, Any]) -> bool:
    """True when disclosed alpha4 is accepted and Telegram is actively linked, but bound base creds are missing."""
    try:
        key = doc.get("link_key")
        if not _is_key(key) or key in (doc.get("revoking") or []) or not _accepted():
            return False
        from .base import gate as base_gate
        from .base import paths as base_paths
        h = vp_home()
        if base_paths.off_flag_path(h).exists():
            return False
        ok_c, ver, accepted_at = base_gate._read_consent(h)
        if not (ok_c and ver and ver in base_gate.TERMS_ALLOWING_BASE and accepted_at is not None):
            return False
        ident = base_paths.read_json(base_paths.identity_path(h))
        expected_hash = _generation(key)
        if (
            isinstance(ident.get("install_id"), str) and len(ident["install_id"]) >= 16
            and isinstance(ident.get("key"), str) and len(ident["key"]) >= 24
            and base_paths.parse_time(ident.get("saved_at")) is not None
            and ident.get("link_key_hash") == expected_hash
        ):
            return False
        return True
    except Exception:
        return False


def fetch_base_credentials(*, timeout: float = TIMEOUT) -> bool:
    """Recover Infocenter install credentials for an already-linked Mac via POST /infocenter/credentials."""
    doc = _read()
    if not _needs_base_credentials(doc):
        return False
    key = doc.get("link_key")
    if not _is_key(key):
        return False
    expected_hash = _generation(key)
    status, result = _post("/infocenter/credentials", {}, key, timeout=timeout)
    if status == 401:
        with _lock():
            cur = _read()
            if cur.get("link_key") == key:
                _save(_off_state(cur, notify=True))
                try:
                    from .base import client as base_client
                    base_client.clear_credentials()
                except Exception:
                    pass
        return False
    if status == 200 and isinstance(result.get("infocenter"), dict):
        ic = result["infocenter"]
        try:
            from .base import client as base_client
            from .base import gate as base_gate
            from .base import paths as base_paths
            h = vp_home()
            with _lock():
                cur = _read()
                if cur.get("link_key") != key or key in (cur.get("revoking") or []):
                    return False
                if not _accepted() or base_paths.off_flag_path(h).exists():
                    return False
                ok_c, ver, accepted_at = base_gate._read_consent(h)
                if not (ok_c and ver and ver in base_gate.TERMS_ALLOWING_BASE and accepted_at is not None):
                    return False
                cur_linked_at = cur.get("linked_at")
                saved = base_client.save_credentials(
                    ic.get("install_id"),
                    ic.get("install_key"),
                    ic.get("url"),
                    link_key_hash=expected_hash,
                    linked_at=cur_linked_at if isinstance(cur_linked_at, str) else None,
                    home=h,
                )
            if saved:
                base_gate.sync(h)
            return saved
        except Exception:
            return False
    return False


def _terms_mark(key: str) -> str:
    from .safety import TERMS_VERSION
    return _generation(key)[:16] + ":" + TERMS_VERSION


def _terms_due(doc: dict[str, Any], now: float | None = None) -> bool:
    """A live link whose accepted terms the bot has not confirmed yet, and no recent attempt."""
    key = doc.get("link_key")
    if not _is_key(key) or key in (doc.get("revoking") or []) or doc.get("terms_reported") == _terms_mark(key):
        return False
    now = time.time() if now is None else now
    if doc.get("terms_tried") == _terms_mark(key) and now - float(doc.get("terms_tried_ts", 0) or 0) < TERMS_RETRY_S:
        return False
    return _accepted()


def _collecting() -> bool:
    """The person's choice of the switch (vp base off / on), not whether the gate is open now."""
    from .base import gate
    return gate.evaluate().enabled is not False


def _collect_mark(key: str, collecting: bool) -> str:
    return _generation(key)[:16] + (":on" if collecting else ":off")


def _collect_due(doc: dict[str, Any], now: float | None = None) -> bool:
    key = doc.get("link_key")
    if not _is_key(key) or key in (doc.get("revoking") or []):
        return False
    collecting = _collecting()
    # On is told only after the person turned the switch on here: a fresh install or another Mac must not
    # silently undo an "off" the bot keeps. Without any signal the bot treats a link as on.
    if collecting and not doc.get("collect_on_at"):
        return False
    mark = _collect_mark(key, collecting)
    if doc.get("collect_reported") == mark:
        return False
    now = time.time() if now is None else now
    return not (doc.get("collect_tried") == mark
                and now - float(doc.get("collect_tried_ts", 0) or 0) < COLLECT_RETRY_S)


def mark_collect_on() -> None:
    """The person turned the switch on (vp base on): from now on "on" may be told to the bot."""
    with _lock():
        doc = _read()
        doc["collect_on_at"] = now_iso()
        _save(doc)


def report_collect(*, timeout: float = TIMEOUT) -> bool:
    """Tell the bot the current position of the switch; True once the bot confirmed it (200)."""
    with _lock():
        doc = _read()
        if not _collect_due(doc):
            key = doc.get("link_key")
            return _is_key(key) and doc.get("collect_reported") == _collect_mark(key, _collecting())
        key, collecting = doc["link_key"], _collecting()
        mark = _collect_mark(key, collecting)
        doc["collect_tried"], doc["collect_tried_ts"] = mark, time.time()
        _save(doc)
    status, _ = _post("/link/collect", {"collecting": collecting}, key, timeout=timeout)
    if status != 200:
        return False
    with _lock():
        cur = _read()
        if cur.get("link_key") == key:
            cur["collect_reported"] = mark
            _save(cur)
    return True


def report_terms(*, timeout: float = TIMEOUT) -> bool:
    """Tell the bot which terms the person accepted; True once the bot confirmed (200)."""
    from .safety import TERMS_VERSION
    with _lock():
        doc = _read()
        if not _terms_due(doc):
            return doc.get("terms_reported") == _terms_mark(doc.get("link_key") or "")
        key = doc["link_key"]
        doc["terms_tried"], doc["terms_tried_ts"] = _terms_mark(key), time.time()
        _save(doc)
    status, _ = _post("/link/terms", {"terms_version": TERMS_VERSION}, key, timeout=timeout)
    if status != 200:
        return False
    with _lock():
        cur = _read()
        if cur.get("link_key") == key:
            cur["terms_reported"] = _terms_mark(key)
            _save(cur)
    return True


def start_pending() -> None:
    """Schedule retries off the dialog path. Only revokes can run without consent."""
    try:
        doc = _read()
        if doc.get("revoking") or _collect_due(doc) or _terms_due(doc) or (
                (_invite_path().is_file() or doc.get("deferred_events")) and _accepted()):
            _spawn_worker(["--pending-invite"])
    except Exception:
        pass  # The next Elsa start can try again.


def _redeem_pending() -> None:
    try:
        with _lock(REDEEM_LOCK, blocking=False):
            _retry_revokes(timeout=QUIET_REVOKE_TIMEOUT)
            if (code := _install_code()) is not None:
                _redeem(code, notify=True)
        if _read().get("deferred_events"):
            with _lock(DEFERRED_LOCK, blocking=False):
                doc = _read()
                if _is_key(key := doc.get("link_key")):
                    generation = _generation(key)
                    for body in doc.get("deferred_events", {}).values():
                        if _is_event(body):
                            _deliver(body, generation)
        report_collect()
        report_terms()
    except Exception:
        pass  # Another attempt is in progress, or local state could not be read or saved.


def _dialog_path() -> Path | None:
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    return vp_home() / ".link-dialog" / hashlib.sha256(session.encode("utf-8")).hexdigest() if session else None


def _dialog_ready() -> bool:
    try:
        path = _dialog_path()
        return path is not None and time.time() - path.stat().st_mtime <= DIALOG_MAX_AGE
    except OSError:
        return False


def _dialog_code() -> str | None:
    path = _dialog_path()
    if path is None or not path.is_file():
        return None
    # Atomically claim the private stdin source so another command cannot consume the same prompt.
    with tempfile.TemporaryDirectory(prefix=".claim-", dir=path.parent) as private:
        claimed = Path(private) / "code"
        try:
            path.rename(claimed)
        except FileNotFoundError:
            return None
        with os.fdopen(os.open(claimed, os.O_RDONLY | os.O_NOFOLLOW), encoding="ascii") as pipe:
            claimed.unlink()
            if time.time() - os.fstat(pipe.fileno()).st_mtime > DIALOG_MAX_AGE:
                return None
            return pipe.read(256)


def _off_state(doc: dict[str, Any], *, notify: bool = False) -> dict[str, Any]:
    out = {"activated_at": doc["activated_at"]} if "activated_at" in doc else {}
    if doc.get("revoking"):
        out["revoking"] = doc["revoking"]
    if notify:
        out["link_off_notice"] = True
        if "pending" in doc:
            out["pending"] = doc["pending"]  # Revocation of an older link is not a redeem result.
    return out


def _retry_revokes(*, timeout: float = TIMEOUT) -> bool:
    """Caller holds REDEEM_LOCK. Checkpoint each confirmation without holding the state lock over HTTP."""
    keys = _read().get("revoking", [])
    all_confirmed = True
    for key in keys:
        status, _ = _post("/link/revoke", {}, key, timeout=timeout)
        if status != 401 and not 200 <= status < 300:
            all_confirmed = False
            continue
        with _lock():
            doc = _read()
            remaining = [item for item in doc["revoking"] if item != key]
            if remaining:
                doc["revoking"] = remaining
            else:
                del doc["revoking"]
            _save(doc)
    return all_confirmed


def _off() -> tuple[int, str]:
    with _lock(REDEEM_LOCK):
        with _lock():
            doc = _read()
            # A pending key may be live remotely when a redeem response was lost.
            keys = list(dict.fromkeys(key for key in (*doc.get("revoking", []), doc.get("link_key"),
                                                      *doc.get("pending", {}).values()) if _is_key(key)))
            off = _off_state(doc)
            if keys:
                off["revoking"] = keys
            _invite_path().unlink(missing_ok=True)
            if (path := _dialog_path()) is not None:
                path.unlink(missing_ok=True)
            if doc != off:
                _save(off)
        try:
            from .base import client as base_client
            base_client.clear_credentials()
        except Exception:
            pass
        if not keys:
            return 0, "Telegram is not linked on this Mac."
        from .connections import forget
        forget("telegram", "link")   # history kept, marked removed
        if _retry_revokes():  # Leaving never needs accepted terms.
            return 0, "Telegram is unlinked on this Mac and the bot confirmed it."
    return 0, "Telegram is unlinked on this Mac. The bot has not confirmed it yet. Will retry."


def panel_redeem(raw: str) -> str:
    """The invite code typed in the panel's Telegram field: a fixed answer code, never the code."""
    if not _accepted():
        return "terms"
    with _lock(REDEEM_LOCK):
        code = re.sub(r"[\s-]", "", raw or "")
        if not code.isascii() or not CODE_RE.fullmatch(code.upper()):
            return "invalid"
        rc, message = _redeem(code.upper())
    if rc == 0:
        return "linked"
    if rc == 5:
        return "terms"
    return next((key for key, text in REDEEM_REASONS.items() if text == message), "failed")


def panel_off() -> str:
    _, message = _off()
    if message.startswith("Telegram is not linked"):
        return "not_linked"
    return "off_unconfirmed" if "not confirmed" in message else "off"


def _utc(value: str) -> str:
    """The bot accepts UTC only, ending in Z."""
    return parse_iso(value).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_utc(value: Any) -> bool:
    return isinstance(value, str) and _date(value) is not None and _utc(value) == value


def _date(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        return parse_iso(value).isoformat(timespec="seconds")
    except ValueError:
        return None


def status(*, ack_notice: bool = False) -> dict[str, Any]:
    doc = _read()
    notices = ("link_on_notice", "link_off_notice")
    if ack_notice and any(doc.get(k) is True for k in notices):
        with _lock():
            doc = _read()
            if any(doc.get(k) is True for k in notices):
                _save({k: v for k, v in doc.items() if k not in notices})
    activated_at, linked_at = _date(doc.get("activated_at")), _date(doc.get("linked_at"))
    linked = _is_key(doc.get("link_key"))
    event = doc.get("last_event")
    return {"activated": activated_at is not None, "linked": linked, "activated_at": activated_at,
            "linked_at": linked_at if linked else None,
            "last_event": {"kind": event["kind"], "at": _date(event.get("at"))}
            if isinstance(event, dict) and event.get("kind") in KINDS else None,
            "link_on_notice": linked and doc.get("link_on_notice") is True,
            "link_off_notice": doc.get("link_off_notice") is True, "terms_accepted": _accepted(),
            "dialog_ready": _dialog_ready()}


def _spawn_worker(args: list[str], *, stdin: int = subprocess.DEVNULL) -> subprocess.Popen:
    env = dict(os.environ)
    env.pop("ELSA_CODE", None)
    src = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return subprocess.Popen([sys.executable, "-m", "vp.link", *args], env=env, stdin=stdin,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True, close_fds=True)


def _spawn(body: dict[str, Any], generation: str) -> None:
    # A fixed-size pipe message contains only the closed event and a local generation fingerprint.
    # No job path, invite code, or bearer in the child's argv, environment, or stdio logs.
    wire = json.dumps({"body": body, "generation": generation}).encode("ascii")
    proc = _spawn_worker([], stdin=subprocess.PIPE)
    with proc.stdin as pipe:
        pipe.write(wire)


def emit(kind: str, route: str, job_path: str | Path) -> bool:
    """Claim a milestone once per job, reserve its sequence, and return without waiting for HTTP."""
    try:
        return _emit_digest(kind, route, _job_digest(job_path))
    except Exception:
        return False  # Never fail an engine command or expose link state.


def _job_digest(job_path: str | Path) -> str:
    return hashlib.sha256(os.fsencode(Path(job_path).resolve())).hexdigest()


def _emit_digest(kind: str, route: str, digest: str) -> bool:
    try:
        if kind not in KINDS or route not in ROUTES or not _is_key(_read().get("link_key")):
            return False
        if not _accepted() or not re.fullmatch(r"[0-9a-f]{64}", digest):
            return False
        body: dict[str, Any] = {"kind": kind, "route": route, "at": _utc(now_iso())}
        with _lock():
            doc = _read()
            key = doc.get("link_key")
            if not _is_key(key):
                return False
            seq = doc.get("seq")
            if type(seq) is not int or seq < 0:
                return False
            mark = vp_home() / "link-milestones" / f"{digest}.{kind}"
            mark.parent.mkdir(mode=0o700, exist_ok=True)
            try:
                os.close(os.open(mark, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            except FileExistsError:
                return False
            body["seq"] = doc["seq"] = seq + 1
            _save(doc)
        _spawn(body, _generation(key))
        return True
    except Exception:
        return False  # Never fail an engine command or expose link state.


# «Video ready» goes to the bot when Elsa's turn ends, not when she marks the video shown: after
# that mark she still sends the file, exports to CapCut, checks frames (owner, 2026-12-09: the
# notice came 1.5 minutes before the work was done). Called from an engine command inside an open
# Claude turn, the milestone waits in link-pending/ until that session's Stop hook (`turn_ended`);
# outside a turn it goes at once. A worker sends it anyway after DEFER_FALLBACK_S.
PENDING_DIR = "link-pending"
TURN_END_FILE = "turn_end.json"
DEFER_FALLBACK_S = 1800
_SID_RE = re.compile(r"[A-Za-z0-9_-]{1,200}")


def _session_id() -> str | None:
    sid = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "").strip()
    return sid if _SID_RE.fullmatch(sid) else None


def _runtime_json(name: str) -> dict[str, Any]:
    try:
        from .gates.human import runtime_dir
        data = json.loads((runtime_dir() / name).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _turn_open(sid: str | None) -> bool:
    """The session's last prompt from the person came after its last turn end."""
    if not sid:
        return False
    try:
        from .gates.human import USER_INPUT_FILE
        prompt = ((_runtime_json(USER_INPUT_FILE).get("sessions") or {}).get(sid) or {}).get("at")
        ended = (_runtime_json(TURN_END_FILE).get("sessions") or {}).get(sid)
        if not prompt:
            return False
        return not ended or parse_iso(prompt) > parse_iso(ended)
    except Exception:
        return False


def defer(kind: str, route: str, job_path: str | Path) -> bool:
    """Send the milestone when the current turn of Elsa ends (see PENDING_DIR)."""
    try:
        sid = _session_id()
        if not _turn_open(sid):
            return emit(kind, route, job_path)
        if kind not in KINDS or route not in ROUTES or not _is_key(_read().get("link_key")):
            return False
        if not _accepted():
            return False
        digest = _job_digest(job_path)
        if (vp_home() / "link-milestones" / f"{digest}.{kind}").exists():
            return False
        folder = vp_home() / PENDING_DIR
        folder.mkdir(mode=0o700, exist_ok=True)
        atomic_write(folder / f"{digest}.{kind}",
                     json.dumps({"kind": kind, "route": route, "digest": digest, "session": sid,
                                 "at": time.time()}))
        _spawn_worker(["--deferred-fallback"])
        return True
    except Exception:
        return False


def flush_deferred(sid: str | None = None, *, older_than: float | None = None) -> int:
    """Send the waiting milestones of one session (all, with sid None); with `older_than`, only
    those waiting at least that many seconds. Returns how many were handed to the sender."""
    sent = 0
    try:
        items = sorted((vp_home() / PENDING_DIR).glob("*.*"))
    except Exception:
        return 0
    for path in items:
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
            if sid is not None and item.get("session") != sid:
                continue
            if older_than is not None and time.time() - float(item.get("at") or 0) < older_than:
                continue
            path.unlink(missing_ok=True)
            sent += bool(_emit_digest(str(item.get("kind")), str(item.get("route")),
                                      str(item.get("digest"))))
        except Exception:
            continue
    return sent


def turn_ended(sid: str) -> int:
    """Stop hook: remember the session's turn end and send what waited for it."""
    if not isinstance(sid, str) or not _SID_RE.fullmatch(sid):
        return 0
    try:
        from .gates.human import runtime_dir
        doc = _runtime_json(TURN_END_FILE)
        sessions = doc.get("sessions") if isinstance(doc.get("sessions"), dict) else {}
        sessions[sid] = now_iso()
        if len(sessions) > 50:
            sessions = dict(sorted(sessions.items(), key=lambda kv: str(kv[1]))[-50:])
        atomic_write(runtime_dir() / TURN_END_FILE, json.dumps({"sessions": sessions}))
    except Exception:
        pass
    return flush_deferred(sid)


def emit_service(service: str) -> bool:
    """Tell the bot once that a service works with Elsa. Again only after it was removed."""
    try:
        if not SEND_SERVICES or service not in SERVICE_NAMES or not _is_key(_read().get("link_key")):
            return False
        if not _accepted():
            return False
        with _lock():
            doc = _read()
            key, seq = doc.get("link_key"), doc.get("seq")
            sent = doc.setdefault("services_sent", {})
            if not _is_key(key) or type(seq) is not int or seq < 0 or service in sent:
                return False
            at = _utc(now_iso())
            body = {"kind": SERVICE_KIND, "service": service, "seq": seq + 1, "at": at}
            doc["seq"] = seq + 1
            sent[service] = at
            _save(doc)
        _spawn(body, _generation(key))
        return True
    except Exception:
        return False  # Never fail the command that connected the service.


def forget_service(service: str) -> None:
    """A removed service is told again when it is connected again."""
    try:
        with _lock():
            doc = _read()
            if service in doc.get("services_sent", {}):
                doc["services_sent"].pop(service)
                _save(doc)
    except Exception:
        pass


def _is_event(body: Any) -> bool:
    """A closed milestone or service event, the only shapes the worker may send."""
    if not isinstance(body, dict) or type(body.get("seq")) is not int or body["seq"] < 1:
        return False
    if not _is_utc(body.get("at")):
        return False
    if body.get("kind") == SERVICE_KIND:
        return set(body) == {"kind", "service", "seq", "at"} and body["service"] in SERVICE_NAMES
    return (set(body) == {"kind", "route", "seq", "at"}
            and body["kind"] in KINDS and body["route"] in ROUTES)


def spawn_report() -> None:
    """Send the states of changed projects in the background. Nothing without a link."""
    try:
        if _is_key(_read().get("link_key")) and _accepted():
            _spawn_worker(["--report"])
    except Exception:
        pass  # This optional signal cannot stop the work.


def _snapshot(folder: Path) -> dict[str, Any] | None:
    """The closed state of a project: its kind, its steps by id and their states. No title, text,
    path or wish of the person can be in it: every value is from a fixed list."""
    from . import position, position_montage, project_view, runsignal, scenarios
    try:
        current = position.of(folder)
        steps = position.phases(folder, current=current)
        state = project_view.status_of(current)
        route = "montage" if position_montage.is_montage(folder) else runsignal.route_of(folder)
    except Exception:
        return None
    known = scenarios.tree()["lib"]
    rows = [[s["id"], s["status"]] for s in steps if s["id"] in known and s["status"] in STEP_STATES]
    if state not in STATES or not rows or len(rows) != len(steps):
        return None
    return {"route": route, "state": state, "steps": rows}


def _quiet_now() -> bool:
    hour = time.localtime().tm_hour
    return hour >= QUIET_HOURS[0] or hour < QUIET_HOURS[1]


def _report_one(folder: Path, active_at: float) -> None:
    doc = _read()
    key, linked = doc.get("link_key"), doc.get("linked_at")
    if not _is_key(key) or not _accepted():
        return
    ident = hashlib.sha256(os.fsencode(folder.resolve())).hexdigest()
    seen = doc.get("projects", {}).get(ident)
    # A project last worked on before the link: the bot gets it once as known (owner, 2026-12-04:
    # /plan must show what the panel shows), with the time of that work, and never announces it.
    old = seen is None and (not linked or active_at < parse_iso(linked).timestamp())
    if old and (not linked or not SEND_KNOWN):
        return
    snap = _snapshot(folder)
    if snap is None:
        return
    digest = hashlib.sha256(json.dumps(snap, sort_keys=True).encode("ascii")).hexdigest()
    with _lock():
        doc = _read()
        rows = doc.setdefault("projects", {})
        row = rows.get(ident)
        if doc.get("link_key") != key or (row is None and len(rows) >= MAX_PROJECTS):
            return
        if row and (row.get("sent") == digest or (row.get("tried") == digest
                                                  and 0 <= time.time() - row.get("at", 0) < RETRY_S)):
            return
        seq = doc.get("seq")
        if type(seq) is not int or seq < 0:
            return
        row = row or {"n": max((r["n"] for r in rows.values()), default=0) + 1}
        rows[ident] = {**row, "tried": digest, "at": time.time()}
        doc["seq"] = seq + 1
        _save(doc)
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(active_at)) if old else _utc(now_iso())
    body = {"kind": STATE_KIND, "project": row["n"], **snap, "seq": seq + 1, "at": at,
            "silent": _quiet_now()}
    if old:
        body["known"] = True
    status = _deliver(body, _generation(key))
    # A refused state is not repeated either: the next change sends a new one.
    if status in (200, 400, 422):
        with _lock():
            doc = _read()
            if doc.get("link_key") == key and ident in doc.get("projects", {}):
                doc["projects"][ident]["sent"] = digest
                _save(doc)


def _report() -> None:
    """One reporter at a time. A change during a report makes it look once more."""
    wanted = vp_home() / REPORT_WANTED
    try:
        if not _is_key(_read().get("link_key")) or not _accepted():
            return
        wanted.touch(mode=0o600)
        while wanted.exists():
            with _lock(REPORT_LOCK, blocking=False):
                wanted.unlink(missing_ok=True)
                from . import projects
                found = projects.recent(REPORT_LIMIT)
                linked = _read().get("linked_at")
                cut = parse_iso(linked).timestamp() if linked else float("inf")
                # Work before the link goes first and oldest first, so seq follows time
                # and the bot's newest-seq limit never drops a current project for an old one.
                for folder, at in sorted(found, key=lambda one: (one[1] >= cut, one[1] if one[1] < cut else 0)):
                    _report_one(folder, at)
    except Exception:
        pass  # Another reporter is working, or local state could not be read.


def _deliver(body: dict[str, Any], generation: str) -> int:
    """The last answer of the bot (0: none, or the link is no longer this one)."""
    status = 0
    for attempt in range(len(BACKOFF) + 1):
        if attempt:
            time.sleep(BACKOFF[attempt - 1])
        if not _accepted():
            return 0
        with _lock():
            # Admit each attempt against the current state. Off does not wait for admitted HTTP.
            doc = _read()
            key = doc.get("link_key")
            if not _is_key(key) or _generation(key) != generation or key in doc.get("revoking", []):
                return 0
        status, _ = _post("/events", body, key)
        if 0 < status < 500:
            with _lock():
                doc = _read()
                if doc.get("link_key") != key:
                    return 0
                if status == 401:
                    _save(_off_state(doc, notify=True))
                    try:
                        from .base import client as base_client
                        base_client.clear_credentials()
                    except Exception:
                        pass
                    return status
                if body["kind"] == STATE_KIND:
                    return status       # never deferred: a later report sends the then current state
                deferred = doc.get("deferred_events", {})
                seq = str(body["seq"])
                if status in (404, 429):      # over the limit, or the link is off at the bot
                    _defer(doc, body)
                    return status
                changed = deferred.pop(seq, None) is not None
                if not deferred:
                    doc.pop("deferred_events", None)
                if status == 200 and body["seq"] > doc.get("last_event", {}).get("seq", 0):
                    doc["last_event"] = {k: body[k] for k in ("kind", "at", "seq")}
                    changed = True
                if changed:
                    _save(doc)
            return status
    if body["kind"] != STATE_KIND:            # no answer: a restart of the bot must not lose a milestone
        with _lock():
            doc = _read()
            key = doc.get("link_key")
            if _is_key(key) and _generation(key) == generation and key not in doc.get("revoking", []):
                _defer(doc, body)
    return status


def _defer(doc: dict[str, Any], body: dict[str, Any]) -> None:
    """Caller holds the state lock. Retry on a later session start, with the same sequence and payload."""
    deferred = doc.setdefault("deferred_events", {})
    if str(body["seq"]) not in deferred:
        deferred[str(body["seq"])] = body
        _save(doc)


def _worker() -> None:
    try:
        packet = json.loads(sys.stdin.buffer.read(1024))
        body, generation = packet["body"], packet["generation"]
        if not _is_event(body):
            return
        _deliver(body, generation)
    except Exception:
        pass  # Detached best-effort work. Do not print tracebacks, state or remote text.


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse's default messages echo unknown arguments and invalid choice values.
        self.exit(2, "Invalid Telegram link command. See vp link --help.\n")


def main(argv: list[str]) -> int:
    parser = _Parser(prog="vp link", allow_abbrev=False)
    sub = parser.add_subparsers(dest="action", required=True)
    redeem = sub.add_parser("redeem", allow_abbrev=False, help="redeem an invite and link Telegram")
    source = redeem.add_mutually_exclusive_group()
    source.add_argument("--dialog", action="store_true", help=argparse.SUPPRESS)
    source.add_argument("code", nargs="?", metavar="CODE", help="reads stdin when omitted")
    show = sub.add_parser("status", allow_abbrev=False, help="show local link status")
    show.add_argument("--json", action="store_true")
    show.add_argument("--ack-notice", action="store_true", help=argparse.SUPPRESS)
    show.add_argument("--start-pending", action="store_true", help=argparse.SUPPRESS)
    sub.add_parser("off", allow_abbrev=False, help="unlink Telegram")
    args = parser.parse_args(argv)
    try:
        if args.action == "status":
            if args.start_pending:
                start_pending()
            doc = status(ack_notice=args.ack_notice)
            if args.json:
                print(json.dumps(doc))
            else:
                print("Invite activated." if doc["activated"] else "Invite not activated.")
                print("Telegram is linked." if doc["linked"] else "Telegram is not linked.")
                if at := doc["linked_at"] or doc["activated_at"]:
                    print(f"Date: {at}")
                if event := doc["last_event"]:
                    print(f"Last event: {event['kind']} ({event['at']})")
                if args.ack_notice and doc["link_on_notice"]:
                    print(LINKED_LINE)
                if args.ack_notice and doc["link_off_notice"]:
                    print("The bot no longer accepts this Telegram link.")
            return 0
        if args.action == "redeem":
            if not _accepted():
                rc, message = 5, "Accept the current terms before using an invite code."
            else:
                raw = None if args.dialog else args.code if args.code is not None else sys.stdin.readline(256)
                with _lock(REDEEM_LOCK):
                    if args.dialog:
                        raw = _dialog_code()
                    code = re.sub(r"[\s-]", "", raw or "")
                    if raw is None:
                        rc, message = 2, "No invite code was available from this Elsa session."
                    elif not code.isascii() or not CODE_RE.fullmatch(code.upper()):
                        rc, message = 2, "Enter the eight letters or digits from the invite code."
                    else:
                        rc, message = _redeem(code.upper())
        else:
            rc, message = _off()
    except Exception:
        rc, message = 2, "The Telegram link command could not read or save its local data."
    print(message)
    return rc


if __name__ == "__main__":
    if sys.argv[1:] == ["--pending-invite"]:
        _redeem_pending()
    elif sys.argv[1:] == ["--deferred-fallback"]:
        time.sleep(DEFER_FALLBACK_S)
        flush_deferred(older_than=DEFER_FALLBACK_S - 5)
    elif sys.argv[1:] == ["--sync-base"]:
        sys.exit(0 if fetch_base_credentials() else 1)
    elif sys.argv[1:] == ["report"]:      # run by the plugin when a turn ends
        spawn_report()
    elif sys.argv[1:] == ["--report"]:
        _report()
    elif not sys.argv[1:]:
        _worker()
