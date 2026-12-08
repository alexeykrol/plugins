"""Infocenter v1-slim client: on-device scrubber (stored secrets, patterns, PII, YouTube URLs)."""
from __future__ import annotations

import getpass
import json
import os
import re
from pathlib import Path
from typing import Any

from ..core import redact as vp_redact
from . import paths

SCRUB_VERSION = 1

ENV_KEYS = (
    "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
    "ELEVENLABS_API_KEY", "PEXELS_API_KEY", "PIXABAY_API_KEY",
    "GITHUB_TOKEN", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "ELSA_CODE", "BASE_KEY", "TELEGRAM_BOT_TOKEN",
)

_EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}\b")
_PHONE_RE = re.compile(r"(?<![0-9A-Za-z])(?:\+[1-9][0-9 .-]{7,18}[0-9]|\([0-9]{3}\)[ .-]?[0-9]{3}[ .-]?[0-9]{4})(?![0-9A-Za-z])")
_CONTACT_LINK_RE = re.compile(r"(?i)\b(?:https?://)?(?:t\.me|telegram\.me|wa\.me)/[A-Za-z0-9_+./-]{2,128}")
_YOUTUBE_URL_RE = re.compile(
    r"(?i)\b(?:https?://)?(?:www\.|m\.|studio\.)?(?:youtube\.com|youtu\.be)/[^\s\"'<>)\]]{1,256}"
)
_YT_CMD_RE = re.compile(r"(?i)\bvp\s+youtube\b|\byoutube_token\.json\b|\buploads\.yaml\b")


def is_youtube_command(text: str) -> bool:
    return bool(text and _YT_CMD_RE.search(text))


def edges(text: str, limit: int = 2000) -> str:
    """Keep head and tail of long tool outputs so error messages at the end survive."""
    if len(text) <= limit * 2 + 40:
        return text
    omitted = len(text) - limit * 2
    return f"{text[:limit]}\n[... {omitted} chars truncated ...]\n{text[-limit:]}"


def _extract_strings(obj: Any, out: set[str], depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(obj, str):
        s = obj.strip()
        if len(s) >= 8:
            out.add(s)
    elif isinstance(obj, dict):
        for v in obj.values():
            _extract_strings(v, out, depth + 1)
    elif isinstance(obj, list):
        for item in obj:
            _extract_strings(item, out, depth + 1)


def stored_secrets(home: Path) -> tuple[str, ...]:
    """Load exact values of secrets stored locally by the plugin so they never leave the device."""
    found: set[str] = set()
    # Plugin key files (<VP_HOME>/keys/*.key)
    kdir = home / "keys"
    if kdir.is_dir():
        for p in kdir.glob("*.key"):
            try:
                val = p.read_text(encoding="utf-8").strip()
                if len(val) >= 8:
                    found.add(val)
            except OSError:
                pass

    # JSON credential files
    for rel in (
        "youtube_token.json",
        "youtube_client_secret.json",
        "link.json",
        "notify.json",
        "base/identity.json",
    ):
        p = home / rel
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                _extract_strings(data, found)
            except (OSError, ValueError):
                pass

    # Plaintext token files
    for rel in ("invite-code", "telemetry/install_id"):
        p = home / rel
        if p.is_file():
            try:
                val = p.read_text(encoding="utf-8").strip()
                if len(val) >= 8:
                    found.add(val)
            except OSError:
                pass

    # Environment keys
    for env_name in ENV_KEYS:
        val = os.environ.get(env_name, "").strip()
        if len(val) >= 8:
            found.add(val)

    # Longest first so substrings do not split longer tokens
    return tuple(sorted(found, key=len, reverse=True))


class Scrubber:
    def __init__(self, home: Path | None = None):
        h = home or paths.vp_home()
        self.secrets = stored_secrets(h)
        home_str = str(Path.home())
        self.home_str = home_str if len(home_str) > 1 else ""
        try:
            user = getpass.getuser()
        except Exception:  # noqa: BLE001
            user = ""
        self.user_path_re = (
            re.compile(r"/Users/" + re.escape(user) + r"(?=/|\b)")
            if user and len(user) >= 2
            else None
        )

    def text(self, raw: str, *, withhold_threshold: int = 3) -> str:
        if not raw:
            return ""
        s = raw
        hits = 0

        # 1. Exact stored secret values
        for sec in self.secrets:
            if sec in s:
                s = s.replace(sec, "<key>")
                hits += 1

        # 2. Local home directory & macOS username in paths
        if self.home_str and self.home_str in s:
            s = s.replace(self.home_str, "~")
        if self.user_path_re is not None:
            s = self.user_path_re.sub("~", s)

        # 3. YouTube links (YouTube data cutoff)
        s = _YOUTUBE_URL_RE.sub("<youtube-url>", s)

        # 4. Shared secret regexes + Luhn cards + >4KiB unbroken runs
        s, red_count = vp_redact.redact_count(s)
        hits += red_count

        # 5. Personal contact info
        s = _EMAIL_RE.sub("<email>", s)
        s = _CONTACT_LINK_RE.sub("<contact-link>", s)
        s = _PHONE_RE.sub("<phone>", s)

        if hits >= withhold_threshold:
            return "[withheld: multiple secrets]"
        return s

    def value(self, obj: Any, depth: int = 0) -> Any:
        if depth > 24:
            return "[truncated]"
        if isinstance(obj, str):
            return self.text(obj)
        if isinstance(obj, list):
            return [self.value(x, depth + 1) for x in obj]
        if isinstance(obj, dict):
            out: dict[str, Any] = {}
            for k, v in obj.items():
                ks = str(k)
                if vp_redact.is_secret_key(ks):
                    out[ks] = "[redacted]"
                else:
                    out[ks] = self.value(v, depth + 1)
            return out
        return obj
