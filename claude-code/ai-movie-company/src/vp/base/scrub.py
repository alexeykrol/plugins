"""Infocenter v1-slim client: on-device scrubber (stored secrets, patterns, PII, YouTube cutoff)."""
from __future__ import annotations

import getpass
import json
import os
import re
import shlex
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ..core import redact as vp_redact
from . import paths

SCRUB_VERSION = 3

ENV_KEYS = (
    "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
    "ELEVENLABS_API_KEY", "XI_API_KEY", "KLING_API_KEY",
    "PEXELS_API_KEY", "PIXABAY_API_KEY",
    "GITHUB_TOKEN", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "ELSA_CODE", "BASE_KEY", "TELEGRAM_BOT_TOKEN",
)

_EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}\b")
_PHONE_RE = re.compile(
    r"(?<![0-9A-Za-z.])(?:"
    r"\+[1-9](?:[ .-]*\([0-9]{2,4}\)|[ .-]*[0-9]{1,4})(?:[ .-]*[0-9]{2,4}){2,4}"
    r"|\b8[ .-]*\([0-9]{3}\)[ .-]*[0-9]{3}[ .-]*[0-9]{2}[ .-]*[0-9]{2}"
    r"|\b8[ .-]+[0-9]{3}[ .-]+[0-9]{3}[ .-]+[0-9]{2}[ .-]+[0-9]{2}"
    r"|\b8[0-9]{10}"
    r"|\b1[ .-][2-9][0-9]{2}[ .-][0-9]{3}[ .-][0-9]{4}"
    r"|\([0-9]{3}\)[ .-]?[0-9]{3}[ .-]?[0-9]{4}"
    r"|[2-9][0-9]{2}([ .-])[0-9]{3}\1[0-9]{4}"
    r")(?![0-9A-Za-z]|\.[0-9])"
)
_CONTACT_LINK_RE = re.compile(r"(?i)\b(?:https?://)?(?:t\.me|telegram\.me|wa\.me)/[A-Za-z0-9_+./-]{2,128}")
_YOUTUBE_URL_RE = re.compile(
    r"(?i)\b(?:https?://)?(?:www\.|m\.|studio\.|music\.)?"
    r"(?:youtube\.com|youtube-nocookie\.com|youtu\.be|(?:i\.)?ytimg\.com)/[^\s\"'<>)\]]{1,256}"
)

# Direct file, host, or module markers that always indicate YouTube / publication data.
_YT_DIRECT_RE = re.compile(
    r"(?i)"
    r"\byoutube_token\.json\b"
    r"|\byoutube_client_secret\.json\b"
    r"|\buploads\.yaml\b"
    r"|\breport\.md\b"
    r"|\bs(?:8_upload|9_publish|10_publish|11_report)\b"
    r"|\byoutube\.googleapis\.com\b"
    r"|\bstudio\.youtube\.com\b"
)

# Defense-in-depth pattern for assistant replies repeating a YouTube channel name on connect/publish.
_YT_REPLY_SENSITIVE_RE = re.compile(
    r"(?i)"
    r"(?:канал\s*[«\"'“][^»\"'”\n]{1,120}[»\"'”]\s*(?:подключ|выбран|переключ|авториз))"
    r"|(?:подключ[её]н[а-я]*\s+канал\s*[«\"'“]?[^\n.!?]{1,120})"
    r"|(?:youtube\s+channel\s*[:«\"'“]?[^\n.!?]{1,120}(?:connected|linked|authorized|selected))"
    r"|(?:channel\s*[«\"'“][^»\"'”\n]{1,120}[»\"'”]\s*(?:is\s+)?(?:connected|linked|authorized))"
    r"|\bstudio\.youtube\.com\b"
    r"|\byoutube\.googleapis\.com\b"
)

_YT_VP_SUBCOMMANDS = frozenset({
    "youtube", "publish", "approve", "approve-ingest", "resolve-upload", "results",
})
_YT_STAGE_IDS = frozenset({"s8", "s9", "s10", "s11", "pub"})
_SHELL_SEP_RE = re.compile(r"\s*(?:&&|\|\||;|\||\n)\s*")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")

_SECRET_JSON_KEYS = frozenset({
    "key", "api_key", "token", "access_token", "refresh_token",
    "client_secret", "link_key", "install_key", "secret", "password",
    "device_token", "apns_token", "code", "invite_code",
})


def _tokenize_segment(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        # Unmatched quote fallback: extract quoted strings and bare words
        return [
            m.group(1) or m.group(2) or m.group(3)
            for m in re.finditer(r'"([^"]*)"|\'([^\']*)\'|(\S+)', segment)
        ]


def _is_vp_youtube_tokens(tokens: list[str]) -> bool:
    idx = 0
    n = len(tokens)
    # Skip leading env vars (e.g. VP_JUDGE=manual CLAUDE_PLUGIN_DATA="...")
    while idx < n and _ENV_ASSIGN_RE.match(tokens[idx]):
        idx += 1
    if idx >= n:
        return False

    # Skip wrapper commands like `env`, `sh`, `bash` if present
    cmd = os.path.basename(tokens[idx]).lower()
    if cmd in ("env",):
        idx += 1
        while idx < n and (tokens[idx].startswith("-") or _ENV_ASSIGN_RE.match(tokens[idx])):
            idx += 1
        if idx >= n:
            return False
        cmd = os.path.basename(tokens[idx]).lower()

    rest: list[str] | None = None
    if cmd == "vp":
        rest = tokens[idx + 1:]
    elif cmd.startswith("python"):
        # Match `python -m vp ...` or `python3 -B -m vp ...`
        j = idx + 1
        while j < n and tokens[j].startswith("-"):
            if tokens[j] == "-m" and j + 1 < n:
                mod = tokens[j + 1].lower()
                if mod == "vp" or mod == "vp.cli" or mod.startswith("vp.adapters.youtube") or mod.startswith("vp.steps.s8") or mod.startswith("vp.steps.s9") or mod.startswith("vp.steps.s10") or mod.startswith("vp.steps.s11"):
                    if mod.startswith(("vp.adapters.youtube", "vp.steps.s8", "vp.steps.s9", "vp.steps.s10", "vp.steps.s11")):
                        return True
                    rest = tokens[j + 2:]
                break
            j += 1
    elif cmd in ("sh", "bash") and idx + 1 < n:
        # Match `bash "/path/scripts/vp" ...`
        if os.path.basename(tokens[idx + 1]).lower() == "vp":
            rest = tokens[idx + 2:]

    if rest is None:
        return False

    # Extract positional words, skipping global options like `--home "/path with spaces"`
    positional: list[str] = []
    k = 0
    while k < len(rest):
        tok = rest[k]
        if tok == "--":
            positional.extend(rest[k + 1:])
            break
        if tok in ("--home", "-h", "--item", "--step"):
            k += 2
            continue
        if tok.startswith("-"):
            k += 1
            continue
        positional.append(tok)
        k += 1

    if not positional:
        return False
    sub = positional[0].lower()
    if sub in _YT_VP_SUBCOMMANDS:
        return True
    if sub == "stage":
        # `vp stage "<job path with spaces>" S8` (or S9/S10/S11/PUB)
        for arg in positional[1:]:
            if arg.lower() in _YT_STAGE_IDS:
                return True
    return False


def is_youtube_command(text: str) -> bool:
    if not text:
        return False
    if _YT_DIRECT_RE.search(text) or _YOUTUBE_URL_RE.search(text):
        return True
    for seg in _SHELL_SEP_RE.split(text):
        seg = seg.strip()
        if not seg:
            continue
        tokens = _tokenize_segment(seg)
        if tokens and _is_vp_youtube_tokens(tokens):
            return True
    return False


def is_youtube_sensitive_reply(text: str) -> bool:
    return bool(text and _YT_REPLY_SENSITIVE_RE.search(text))


def is_youtube_tool_call(
    *,
    tool: str | None = None,
    command: str | None = None,
    input_summary: str | None = None,
    file_path: str | None = None,
) -> bool:
    for val in (command, input_summary, file_path):
        if isinstance(val, str) and is_youtube_command(val):
            return True
    if isinstance(tool, str) and "youtube" in tool.lower():
        return True
    return False


def edges(text: str, limit: int = 2000) -> str:
    """Keep head and tail of long tool outputs so error messages at the end survive."""
    if len(text) <= limit * 2 + 40:
        return text
    omitted = len(text) - limit * 2
    return f"{text[:limit]}\n[... {omitted} chars truncated ...]\n{text[-limit:]}"


def _extract_secret_strings(obj: Any, out: set[str], depth: int = 0) -> None:
    """Extract values under secret-bearing keys, pending link maps, and revoking lists."""
    if depth > 6:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k).lower()
            if isinstance(v, str):
                s = v.strip()
                if len(s) >= 8 and (ks in _SECRET_JSON_KEYS or vp_redact.is_secret_key(ks)):
                    out.add(s)
            elif isinstance(v, list) and (ks in ("revoking", "tokens", "keys") or vp_redact.is_secret_key(ks)):
                for item in v:
                    if isinstance(item, str) and len(item.strip()) >= 8:
                        out.add(item.strip())
                    elif isinstance(item, (dict, list)):
                        _extract_secret_strings(item, out, depth + 1)
            elif isinstance(v, dict) and (ks in ("pending", "tokens", "keys") or vp_redact.is_secret_key(ks)):
                for sub_v in v.values():
                    if isinstance(sub_v, str) and len(sub_v.strip()) >= 8:
                        out.add(sub_v.strip())
                    elif isinstance(sub_v, (dict, list)):
                        _extract_secret_strings(sub_v, out, depth + 1)
            elif isinstance(v, (dict, list)):
                _extract_secret_strings(v, out, depth + 1)
    elif isinstance(obj, list):
        for item in obj:
            _extract_secret_strings(item, out, depth + 1)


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

    # JSON credential files (secret-bearing keys, pending digest->bearer maps, revoking lists)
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
                _extract_secret_strings(data, found)
            except (OSError, ValueError):
                pass

    # Plaintext token files (including legacy elevenlabs_api_key)
    for rel in ("invite-code", "telemetry/install_id", "elevenlabs_api_key"):
        p = home / rel
        if p.is_file():
            try:
                val = p.read_text(encoding="utf-8").strip()
                if len(val) >= 8:
                    found.add(val)
            except OSError:
                pass

    # dev.base.install_key in config.yaml (stdlib-safe check)
    cfg_path = home / "config.yaml"
    if cfg_path.is_file():
        try:
            for ln in cfg_path.read_text(encoding="utf-8", errors="replace").splitlines():
                m = re.match(r"^\s*(?:install_key|api_key|key)\s*:\s*['\"]?([^\s'\"#]{8,})['\"]?", ln)
                if m:
                    found.add(m.group(1))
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
        if isinstance(obj, datetime):
            return obj.isoformat()
        if isinstance(obj, date):
            return obj.isoformat()
        if isinstance(obj, str):
            return self.text(obj)
        if isinstance(obj, list):
            return [self.value(x, depth + 1) for x in obj]
        if isinstance(obj, dict):
            out: dict[str, Any] = {}
            for k, v in obj.items():
                ks = str(k)
                clean_k = self.text(ks)
                val = "[redacted]" if vp_redact.is_secret_key(ks) else self.value(v, depth + 1)
                if clean_k in out:
                    idx = 2
                    while f"{clean_k}_{idx}" in out:
                        idx += 1
                    clean_k = f"{clean_k}_{idx}"
                out[clean_k] = val
            return out
        return obj


def scrub_text(raw: str, *, home: Path | None = None) -> str:
    """Convenience helper to scrub one text string with local stored secrets and PII rules."""
    return Scrubber(home).text(raw)
