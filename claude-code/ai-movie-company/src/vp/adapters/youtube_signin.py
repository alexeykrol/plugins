"""Elsa's YouTube OAuth service. Tokens are persisted only by the local engine."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .publisher import PublisherError

BASE_URL = "https://api.alexeykrol.com/elsa/youtube"
TOKEN_TYPE = "elsa_signin"
LOGIN_TIMEOUT_S = 600
HTTP_TIMEOUT_S = 15
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]
SIGN_IN = "Run `vp youtube authorize` again."
_MESSAGES = {
    "invalid_grant": ("auth", "The YouTube login or sign-in code expired or was revoked. " + SIGN_IN),
    "access_denied": ("auth", "Google did not grant access. " + SIGN_IN
                      + " Choose the account with your YouTube channel and allow both permissions."),
    "missing_scope": ("auth", "Both YouTube permissions are required. " + SIGN_IN
                      + " Tick both YouTube permissions on Google's consent screen."),
    "timeout": ("auth", "No answer arrived from the browser in time. " + SIGN_IN
                + " Complete Google's sign-in and consent before closing the tab."),
    "state_mismatch": ("auth", "The browser reply did not match this sign-in. " + SIGN_IN
                       + " Use the new tab to finish."),
    "bad_request": ("auth", "The sign-in request was rejected. " + SIGN_IN
                    + " If it persists, update Elsa."),
    "browser": ("auth", "Elsa could not open the browser. Open your default browser and " + SIGN_IN),
    "listener": ("auth", "Elsa could not listen for the browser on this Mac. Allow local loopback "
                 "connections and " + SIGN_IN),
    "not_configured": ("transport", "Elsa's YouTube sign-in service is not ready. Try again later."),
    "unreachable": ("transport", "Elsa's YouTube sign-in service is unreachable. Check your network "
                    "and try again later."),
    "rate_limited": ("transport", "Elsa's YouTube sign-in service is busy and limited this request. "
                     "Wait and try again."),
    "google_unreachable": ("transport", "The sign-in service could not reach Google. Try again later."),
    "google_refused": ("transport", "Google could not complete the sign-in request. Try again later."),
    "bad_response": ("transport", "Elsa's sign-in service sent an unexpected reply. Try again later."),
    "bad_url": ("data", "The sign-in service URL is invalid. Remove AIMC_YOUTUBE_SIGNIN_URL or use "
                "an HTTPS URL (HTTP is allowed only on 127.0.0.1 for tests)."),
}


class SignInError(PublisherError):
    def __init__(self, code: str):
        self.code = code
        kind, message = _MESSAGES[code]
        super().__init__(kind, message)


def service_url() -> str:
    base = os.environ.get("AIMC_YOUTUBE_SIGNIN_URL", BASE_URL).rstrip("/")
    try:
        parsed = urlsplit(base)
        port = parsed.port
        valid_scheme = parsed.scheme == "https" or (
            parsed.scheme == "http" and parsed.hostname == "127.0.0.1")
        if (valid_scheme and parsed.hostname and parsed.username is None
                and parsed.password is None and port != 0 and not parsed.query
                and not parsed.fragment and not any(ord(c) <= 32 or ord(c) == 127 or c.isspace() for c in base)
                and not any(c in base for c in "\\?#")):
            return base
    except ValueError:
        pass
    raise SignInError("bad_url")


class _NoRedirects(HTTPRedirectHandler):
    # Token and refresh POSTs must never be redirected to another endpoint.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(request: Request, *, timeout: float):
    return build_opener(_NoRedirects()).open(request, timeout=timeout)


def _json_request(base: str, route: str, data: dict | None = None) -> dict:
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = Request(base + route, data=body, headers={"Content-Type": "application/json"} if body else {})
    try:
        with _open(req, timeout=HTTP_TIMEOUT_S) as response:
            result = json.loads(response.read(65537))
    except HTTPError as e:
        try:
            error = json.loads(e.read(65537))
        except (ValueError, OSError, HTTPException):
            error = {}
        finally:
            e.close()
        code = error.get("error") if isinstance(error, dict) else None
        if e.code == 429:
            raise SignInError("rate_limited") from None
        if e.code == 503:
            raise SignInError("not_configured") from None
        if isinstance(code, str) and code in {
            "bad_request", "invalid_grant", "google_unreachable", "google_refused"
        }:
            raise SignInError(code) from None
        raise SignInError("unreachable" if e.code >= 500 else "bad_response") from None
    except (URLError, OSError, HTTPException):
        raise SignInError("unreachable") from None
    except ValueError:
        raise SignInError("bad_response") from None
    if not isinstance(result, dict):
        raise SignInError("bad_response")
    return result


def require_scopes(scopes) -> list[str]:
    if isinstance(scopes, str):
        scopes = scopes.split()
    if (not isinstance(scopes, (list, tuple)) or not all(isinstance(s, str) for s in scopes)
            or not set(SCOPES).issubset(scopes)):
        raise SignInError("missing_scope")
    return list(scopes)


def _token_fields(data: dict, previous_scopes: list[str] | None = None):
    token, expires = data.get("access_token"), data.get("expires_in")
    if not isinstance(token, str) or not token.strip() or type(expires) is not int or expires <= 0:
        raise SignInError("bad_response")
    try:
        expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=expires)
    except OverflowError:
        raise SignInError("bad_response") from None
    scopes = require_scopes(data.get("scope", previous_scopes))
    return token, expiry, scopes


def _login_expiry_update(reply: dict) -> datetime | None:
    seconds = reply.get("refresh_token_expires_in")
    if type(seconds) is int and seconds > 0:
        try:
            return datetime.now(timezone.utc) + timedelta(seconds=seconds)
        except OverflowError:
            pass
    return None


def saved_login_expiry(data: dict) -> datetime | None:
    value = data.get("login_expires")
    if data.get("type") == TOKEN_TYPE and isinstance(value, str) and value.endswith("Z"):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return None


def login_expiry_warning(end: datetime) -> str | None:
    left = end - datetime.now(timezone.utc)
    if left > timedelta(days=3):
        return None
    when = "expired" if left <= timedelta(0) else "ends"
    return f"The YouTube login {when} on {end.date()} (UTC). {SIGN_IN}"


class _Callback:
    def __init__(self, state: str):
        self.state = state
        self.reply: tuple[str, str] | None = None
        self.mismatch = False

    def accept(self, target: str) -> int:
        if self.reply is not None:
            return 409
        if not target.startswith("/callback?"):
            return 404
        if len(target) > 8192:
            return 400
        try:
            fields = parse_qs(target.partition("?")[2], keep_blank_values=True, max_num_fields=16)
        except ValueError:
            return 400
        state = fields.get("state", [])
        if (len(state) != 1 or not state[0].isascii()
                or not hmac.compare_digest(state[0], self.state)):
            self.mismatch = True
            return 400
        for key, other in (("code", "error"), ("error", "code")):
            values = fields.get(key, [])
            if len(values) == 1 and values[0] and other not in fields:
                self.reply = (key, values[0])
                return 200
        return 400

    def result(self) -> str:
        if self.reply is None:
            raise SignInError("state_mismatch" if self.mismatch else "timeout")
        key, value = self.reply
        if key == "error":
            raise SignInError("access_denied" if value == "access_denied" else "google_refused")
        return value


def _browser_callback(base: str, state: str, challenge: str, announce) -> str:
    callback = _Callback(state)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(2)
            super().setup()

        def log_message(self, *args):
            pass  # No query strings, codes, or state in logs.

        def do_GET(self):
            status = callback.accept(self.path)
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Return to Elsa to see the sign-in result." if status == 200
                             else b"This is not the expected sign-in reply. Return to Elsa.")

    class Server(HTTPServer):
        def handle_error(self, request, client_address):
            pass  # Browser sockets can close early. Do not dump request details.

    try:
        server = Server(("127.0.0.1", 0), Handler)
    except OSError:
        raise SignInError("listener") from None
    with server:
        url = base + "/start?" + urlencode({
            "port": server.server_port, "state": state, "challenge": challenge,
        })
        announce()
        try:
            opened = webbrowser.open(url)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            raise SignInError("browser")
        deadline = time.monotonic() + LOGIN_TIMEOUT_S
        while callback.reply is None and (left := deadline - time.monotonic()) > 0:
            server.timeout = left
            server.handle_request()
    return callback.result()


def authorize(announce) -> dict:
    base = service_url()
    if _json_request(base, "/health").get("ready") is not True:
        raise SignInError("not_configured")
    verifier = secrets.token_urlsafe(48)
    state = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
    code = _browser_callback(base, state, challenge.rstrip(b"=").decode("ascii"), announce)
    reply = _json_request(base, "/token", {"code": code, "verifier": verifier})
    token, expiry, scopes = _token_fields(reply)
    refresh_token = reply.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token.strip():
        raise SignInError("bad_response")
    data = {"type": TOKEN_TYPE, "token": token, "refresh_token": refresh_token,
            "expiry": expiry.isoformat() + "Z", "scopes": scopes}
    if end := _login_expiry_update(reply):
        data["login_expires"] = end.isoformat().replace("+00:00", "Z")
    return data


def credentials(data: dict, expiry: datetime, path: Path | None):
    # Keep Google libraries lazy so offline doctor and non-YouTube jobs can still run.
    from google.oauth2.credentials import Credentials

    class ElsaCredentials(Credentials):
        login_expires = saved_login_expiry(data)

        def refresh(self, request):
            reply = _json_request(service_url(), "/refresh", {"refresh_token": self.refresh_token})
            token, expiry, scopes = _token_fields(reply, self.scopes)
            self.token, self.expiry, self._scopes = token, expiry, scopes
            if end := _login_expiry_update(reply):
                self.login_expires = end
            if path is not None:
                from ..core.io import atomic_write
                try:
                    atomic_write(path, self.to_json())  # mkstemp + replace, already mode 0600.
                except OSError:
                    raise PublisherError("data", "Could not save the refreshed YouTube login. "
                                         "Check permissions on the token folder and retry.") from None

        def to_json(self):
            saved = {"type": TOKEN_TYPE, "token": self.token, "refresh_token": self.refresh_token,
                     "expiry": self.expiry.isoformat() + "Z", "scopes": self.scopes}
            if self.login_expires is not None:
                saved["login_expires"] = self.login_expires.isoformat().replace("+00:00", "Z")
            return json.dumps(saved)

    return ElsaCredentials(data["token"], refresh_token=data["refresh_token"],
                           expiry=expiry, scopes=data["scopes"])
