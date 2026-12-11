"""Opt-in APNs registration. The device token never goes to stdout or telemetry."""
from __future__ import annotations

import argparse
import ctypes
import fcntl
import http.client
import json
import os
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from . import buildinfo, safety
from .core.paths import vp_home
from .update import _store, _strict_version

# Only terms versions whose text names the notifications.
TERMS_ALLOWING_PUSH: frozenset[str] = frozenset({"2026-12-02-alpha1", "2026-12-03-alpha1",
                                                  "2026-12-03-alpha2", "2026-12-04-alpha3",
                                                  "2026-12-08-alpha4"})
BASE_URL = "https://api.alexeykrol.com/elsa/push"
BUNDLE_ID = "com.alexeykrol.ai-movie-company.panel"
TEAM = "2G56XLDUYS"
OWNER_REQUIREMENT = (f'identifier "{BUNDLE_ID}" and anchor apple generic '
                     f'and certificate leaf[subject.OU] = "{TEAM}" '
                     'and certificate leaf[field.1.2.840.113635.100.6.1.13] exists')
PUSH_REQUIREMENT = (OWNER_REQUIREMENT + ' and entitlement["com.apple.developer.aps-environment"] = "production"'
                    f' and entitlement["com.apple.application-identifier"] = "{TEAM}.{BUNDLE_ID}"'
                    f' and entitlement["com.apple.developer.team-identifier"] = "{TEAM}"')
PROFILE = "Contents/embedded.provisionprofile"
REFRESH_INTERVAL = 24 * 3600
RENEW_INTERVAL = 30 * 24 * 3600  # the service forgets a token it has not seen for 180 days
_TOKEN = re.compile(r"[a-f0-9]{64,160}", re.ASCII)
_APP_ERRORS = {
    "denied": "Elsa does not have notification permission in macOS.",
    "authorization_failed": "macOS could not ask for notification permission.",
    "timeout": "macOS did not finish notification registration in time.",
}
# A short code for every reason, so the panel shows its own words in the person's language and
# never engine text. tests/unit/test_notify.py checks that every reason in this file is here.
REASON_CODES: dict[str, str] = {
    "Notifications are on.": "on",
    "Notifications were checked within the last day.": "on",
    "Notifications are off.": "off",
    "Notification registration has not been confirmed.": "unconfirmed",
    "Notifications are off locally, but removal from the service is not confirmed.": "off_unconfirmed",
    "Notifications are not available under the current terms.": "terms",
    "The accepted terms do not allow notifications.": "terms",
    "Notification consent could not be verified.": "consent",
    "Elsa notifications require macOS.": "macos",
    _APP_ERRORS["denied"]: "denied",
    _APP_ERRORS["authorization_failed"]: "permission",
    _APP_ERRORS["timeout"]: "timeout",
    "The Elsa app did not finish in time.": "timeout",
    "macOS could not register Elsa for notifications.": "register",
    "Elsa's notification service did not confirm the request.": "service",
    "Elsa's notification service could not be reached.": "service",
    "The Elsa app's identity or version could not be verified.": "app",
    "This Mac cannot atomically install Elsa.app.": "app",
    "The existing Elsa.app is not signed by Elsa's team and was not replaced.": "app",
    "The plugin's version could not be verified.": "app",
    "The existing Elsa.app does not support notifications and was not replaced.": "app",
    "The signed Elsa app is missing from this plugin.": "app",
    "This plugin does not contain a verified Elsa app for notifications.": "app",
    "The Elsa app could not be copied.": "app",
    "The copied Elsa app could not be verified.": "app",
    "The Applications folder is a symlink and was not changed.": "app",
    "Elsa's notification data is not private.": "data",
    "Elsa's notification data is invalid.": "data",
    "Elsa's saved notification data is invalid.": "data",
    "Elsa's notification lock is not private.": "data",
    "AIMC_PUSH_URL may only point to a loopback test service.": "failed",
    "Elsa could not complete notification setup on this Mac.": "failed",
}
# While one of these holds, turning notifications on cannot work at all.
BLOCKING_CODES = frozenset({"terms", "consent", "macos"})


class NotifyError(Exception):
    """Only fixed, user-facing messages. Never wrap external command or service output."""


def _blocked() -> str | None:
    if not TERMS_ALLOWING_PUSH:
        return "Notifications are not available under the current terms."
    try:
        consent = safety.consent_state()
        if not consent["accepted"] or consent.get("accepted_version") not in TERMS_ALLOWING_PUSH:
            return "The accepted terms do not allow notifications."
    except (OSError, ValueError, KeyError, TypeError):
        return "Notification consent could not be verified."
    return None if sys.platform == "darwin" else "Elsa notifications require macOS."


def _valid_token(value: object) -> bool:
    return isinstance(value, str) and len(value) % 2 == 0 and _TOKEN.fullmatch(value) is not None


def _read_private(path: Path, limit: int) -> str:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.geteuid():
            raise NotifyError("Elsa's notification data is not private.")
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise NotifyError("Elsa's notification data is invalid.")
        return data.decode("ascii")


def _read_state(path: Path) -> dict:
    try:
        state = json.loads(_read_private(path, 2048))
    except FileNotFoundError:
        return {}
    if not isinstance(state, dict) or ("token" in state and not _valid_token(state["token"])):
        raise NotifyError("Elsa's saved notification data is invalid.")
    return state


@contextmanager
def _lock(path: Path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb") as lock:
        info = os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.geteuid():
            raise NotifyError("Elsa's notification lock is not private.")
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _service_url() -> str:
    # The test endpoint can only be loopback. A local setting cannot send a token to another host.
    override = os.environ.get("AIMC_PUSH_URL")
    if override is None:
        return BASE_URL
    try:
        url = urlsplit(override)
        if (url.scheme in {"http", "https"} and url.hostname == "127.0.0.1"
                and url.username is None and url.password is None and url.port != 0
                and not any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c in "\\?#" for c in override)):
            return override.rstrip("/")
    except ValueError:
        pass
    raise NotifyError("AIMC_PUSH_URL may only point to a loopback test service.")


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _send(base: str, route: str, payload: dict) -> None:
    # Turning off must work under any terms: only a registration needs them.
    if route != "/forget" and (reason := _blocked()):
        raise NotifyError(reason)
    request = urllib.request.Request(base + route, data=json.dumps(payload).encode("ascii"),
                                     headers={"Content-Type": "application/json"}, method="POST")
    opener = urllib.request.build_opener(_NoRedirects(), urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as response:
            if response.status != 204:
                raise NotifyError("Elsa's notification service did not confirm the request.")
    except urllib.error.HTTPError as exc:
        exc.close()
        raise NotifyError("Elsa's notification service did not confirm the request.") from None
    except (OSError, http.client.HTTPException):
        raise NotifyError("Elsa's notification service could not be reached.") from None


def _run(argv: list[str], timeout: int) -> int:
    return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=timeout).returncode


def _verified(app: Path, requirement: str, run=None) -> bool:
    return not app.is_symlink() and app.is_dir() and (run or _run)([
        "/usr/bin/codesign", "--verify", "--deep", "--strict", "-R", "=" + requirement, str(app),
    ], 15) == 0


def _bundle_version(app: Path) -> str:
    with (app / "Contents/Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    if isinstance(info, dict) and info.get("CFBundleIdentifier") == BUNDLE_ID:
        version = info.get("CFBundleShortVersionString")
        if _strict_version(version) is not None:
            return version
    raise NotifyError("The Elsa app's identity or version could not be verified.")


def _has_push(app: Path, run=None) -> bool:
    return (not (app / PROFILE).is_symlink() and (app / PROFILE).is_file()
            and _verified(app, PUSH_REQUIREMENT, run))


def _atomic_install(candidate: Path, target: Path, *, replacing: bool) -> None:
    # Both directories are on the same volume. Darwin swaps the complete bundles in one
    # operation; for a first install EXCL never clobbers a destination that suddenly appeared.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renamex_np", None)
    if rename is None:
        raise NotifyError("This Mac cannot atomically install Elsa.app.")
    rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(os.fsencode(candidate), os.fsencode(target), 0x02 if replacing else 0x04):
        raise OSError(ctypes.get_errno(), "Could not install the Elsa app atomically")


def _install_app(target: Path) -> str:
    return install_app_bundle(target)[0]


def install_app_bundle(target: Path, *, run=None) -> tuple[str, bool]:
    """Use the newest signed Elsa without touching an unknown or newer bundle."""
    run = run or _run
    root = buildinfo.plugin_root()
    running = buildinfo.read(root).version
    current = None
    if os.path.lexists(target):
        if not _verified(target, OWNER_REQUIREMENT, run):
            raise NotifyError("The existing Elsa.app is not signed by Elsa's team and was not replaced.")
        current = _bundle_version(target)
    if _strict_version(running) is None:
        raise NotifyError("The plugin's version could not be verified.")
    if current is not None and _strict_version(current) >= _strict_version(running):
        if not _has_push(target, run):
            raise NotifyError("The existing Elsa.app does not support notifications and was not replaced.")
        return current, False
    if root is None:
        raise NotifyError("The signed Elsa app is missing from this plugin.")
    source = root / "panel/Elsa.app"
    if not _has_push(source, run) or _bundle_version(source) != running:
        raise NotifyError("This plugin does not contain a verified Elsa app for notifications.")
    with tempfile.TemporaryDirectory(prefix=".elsa-notify-", dir=target.parent) as work:
        candidate = Path(work) / target.name
        # ditto keeps the signature, notarization ticket and macOS metadata intact.
        if run(["/usr/bin/ditto", str(source), str(candidate)], 30) != 0:
            raise NotifyError("The Elsa app could not be copied.")
        if not _has_push(candidate, run) or _bundle_version(candidate) != running:
            raise NotifyError("The copied Elsa app could not be verified.")
        _atomic_install(candidate, target, replacing=current is not None)
    return running, True


@contextmanager
def app_install_target():
    """Serialize notifications and shortcut installs of the same user app."""
    apps = Path.home() / "Applications"
    apps.mkdir(exist_ok=True)
    if apps.is_symlink():
        raise NotifyError("The Applications folder is a symlink and was not changed.")
    # An older session or a different VP_HOME must use the same lock for the same app.
    with _lock(apps / ".elsa-notify-install.lock"):
        yield apps / "Elsa.app"


def _register_app(home: Path, *, quiet: bool) -> tuple[str, str]:
    with app_install_target() as app:
        version = _install_app(app)
        with tempfile.TemporaryDirectory(prefix=".notify-register-", dir=home) as work:
            out = Path(work).resolve()
            command = ["/usr/bin/open", "-n", "-W", "-a", str(app), "--args", "--notify-register", str(out)]
            if quiet:
                command.append("--quiet")
            if _run(command, 120) == 0:
                try:
                    token = _read_private(out / "token", 160)
                except FileNotFoundError:
                    pass
                else:
                    if _valid_token(token):
                        return token, version
            try:
                reason = _read_private(out / "error", 32)
            except FileNotFoundError:
                reason = ""
            raise NotifyError(_APP_ERRORS.get(reason, "macOS could not register Elsa for notifications."))


def _language() -> str:
    locale = next((os.environ[k] for k in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(k)), "en")
    return "ru" if re.match(r"ru(?:[_.@-]|$)", locale, re.IGNORECASE) else "en"


def _status(state: dict, *, ok: bool = True, reason: str | None = None, allow_offer: bool = False) -> dict:
    enabled = state.get("enabled") is True
    registered = enabled and state.get("registered") is True and _valid_token(state.get("token"))
    offer = allow_offer and not enabled and not state.get("declined")
    if reason is None:
        if registered:
            reason = "Notifications are on."
        elif enabled:
            reason = "Notification registration has not been confirmed."
        elif state.get("token"):
            reason = "Notifications are off locally, but removal from the service is not confirmed."
        else:
            reason = "Notifications are off."
    code = REASON_CODES.get(reason, "failed")
    return {"ok": ok, "enabled": enabled, "registered": registered, "offer_now": offer, "reason": reason,
            "code": code, "available": code not in BLOCKING_CODES}


def _change(action: str, home: Path, path: Path, state: dict, lang: str | None) -> dict:
    old_token = state.get("token")
    if action == "off":
        off = {"enabled": False, "declined": True}
        if old_token:
            _store(path, {**off, "token": old_token})
            _send(_service_url(), "/forget", {"token": old_token})
        _store(path, off)
        return _status(off)

    refresh = action == "refresh"
    now = time.time()
    if refresh:
        if state.get("enabled") is not True:
            return _status(state)
        last = state.get("attempted_at")
        if type(last) in (int, float) and now - last < REFRESH_INTERVAL:
            return _status(state, reason="Notifications were checked within the last day.")
    base = _service_url()
    if refresh:
        # Reserve the attempt even if registration fails or the process is interrupted.
        _store(path, {**state, "attempted_at": now})
    token, version = _register_app(home, quiet=refresh)
    saved_lang = state.get("lang")
    lang = lang or (saved_lang if saved_lang in ("ru", "en") else _language())
    pending = {"enabled": True, "token": token, "version": version, "lang": lang, "attempted_at": now}
    same = old_token == token and state.get("registered") is True \
        and state.get("version") == version and state.get("lang") == lang \
        and type(state.get("sent_at")) in (int, float) and 0 <= now - state["sent_at"] < RENEW_INTERVAL
    if not same:
        if old_token and old_token != token:
            _send(base, "/forget", {"token": old_token})
        # Leave the key for an idempotent retry/forget if the service processes a request
        # whose reply does not reach this Mac.
        _store(path, pending)
        _send(base, "/register", {"token": token, "lang": lang, "version": version})
    final = {**pending, "registered": True, "sent_at": state["sent_at"] if same else now}
    _store(path, final)
    return _status(final)


def run(action: str, lang: str | None = None) -> dict:
    home = vp_home()
    path = home / "notify.json"
    off = action == "off" and os.path.lexists(path)
    if not off and (reason := _blocked()):
        return _status({}, ok=action == "status", reason=reason)
    state = {}
    try:
        if action == "status":
            return _status(_read_state(path), allow_offer=True)
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _lock(home / "notify.lock"):
            state = _read_state(path)
            if not off and (reason := _blocked()):
                return _status(state, ok=False, reason=reason)
            try:
                return _change(action, home, path, state, lang)
            except (NotifyError, OSError, ValueError, subprocess.SubprocessError):
                state = _read_state(path)
                raise
    except NotifyError as exc:
        return _status(state, ok=False, reason=str(exc))
    except subprocess.TimeoutExpired:
        return _status(state, ok=False, reason="The Elsa app did not finish in time.")
    except (OSError, ValueError, subprocess.SubprocessError):
        return _status(state, ok=False, reason="Elsa could not complete notification setup on this Mac.")


def disable_on_withdraw() -> dict | None:
    """Deregister APNs token on consent withdrawal (retryable if /forget fails)."""
    path = vp_home() / "notify.json"
    if not os.path.lexists(path):
        return None
    return run("off")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vp notify", description="Elsa's optional macOS notifications")
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("status", "on", "off", "refresh"):
        command = sub.add_parser(action)
        command.add_argument("--json", action="store_true")
        if action == "on":
            command.add_argument("--lang", choices=("ru", "en"))
    args = parser.parse_args(argv)
    result = run(args.action, getattr(args, "lang", None))
    print(json.dumps(result) if args.json else result["reason"])
    return 0 if result["ok"] else 2
