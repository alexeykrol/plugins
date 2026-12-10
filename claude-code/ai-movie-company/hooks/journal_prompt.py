#!/usr/bin/env python3
"""ai-movie-company hook: the dialog journal (K6, K27) — every prompt the person typed.

Wired in hooks/hooks.json beside record_user_input.py (which stores only the TIME, for the gates):
  UserPromptSubmit -> journal_prompt.py

Appends one JSON line per typed prompt to <home>/journal/<YYYY-MM-DD>.jsonl (local date),
<home> = $VP_HOME, else ~/.ai_video_pipeline (the pipeline home, same as the engine):
  {"at": ISO local time, "session_id": ..., "kind": "prompt", "cwd": ..., "text": ...}

Only Elsa's sessions are recorded (owner, 2026-11-20), not every Claude Code session while the
plugin is enabled. A session is Elsa's once
  * a prompt calls her: a command of this plugin (/ai-movie-company:..., /elsa, /director) or her
    name alone or with a greeting, or one of the installer's restart drafts; that prompt is
    recorded too; or
  * the engine ran a pipeline command in it (vp.cli marks CLAUDE_CODE_SESSION_ID through
    vp.journal.mark_session).
The marks live in <home>/journal/elsa-sessions.json (the last MAX_SESSIONS ids). /director-off
records its own prompt, unmarks the session and appends one line to <home>/journal/elsa-off.jsonl
({"at": UTC time, "session_id": ..., "by": ...}). The mod's Leave button sends no prompt, so the
mod calls this file itself and leaves the same record:
  journal_prompt.py --leave <session id> [<time of the press, ms since 1970>]
The off lines are local like the rest of the journal. The dialog sensor of the information center
(src/vp/base/transcript.py) reads them: what a session writes after it left Elsa is not hers.
Unexpected requests are new scenarios: the journal is read offline (`vp journal show`,
`vp feedback pack`) to find them. This file sends nothing; what the information center
receives is decided by its own gate (src/vp/base/).

Prompts no person typed (background-agent reports, scheduled tasks, cross-session messages) are
skipped by their envelope, exactly like record_user_input.py. Anything that looks like a key or a
token is replaced by [redacted] before writing (same patterns as vp.journal.redact), and an invite
code the person typed is removed by its exact value, however it was written.

Contract: standard library only, fast, prints nothing (UserPromptSubmit stdout would become
context for the model), exit code 0 on every path.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

MAX_CHARS = 20000
MACHINE_PREFIXES = ("<task-notification", "<scheduled-task", "<cross-session-message",
                    "<background-agent")
# What a redacted value looks like afterwards: never a value again.
_DONE = r"(?![\"']?(?:<key>|\[redacted\]|\[withheld|\[long run))"
# Words that stand where a value would be in code and config, and are not one.
_WORD = r"(?!(?i:none|null|nil|true|false|undefined)(?![\w-]))"
# A name that CONTAINS one of these is the name of a secret: DB_PASSWORD, AWS_SECRET_ACCESS_KEY,
# HF_TOKEN, client_secret, x-api-key. Not: tokens (a count), tokenizer or author.
_MARK = (r"(?i:pass(?:word|wd|phrase)|pwd|secret|token(?!s|iz)|api[_.-]?key|access[_.-]?key|"
         r"private[_.-]?key|credential|auth(?!or)|парол[ьяюе]|токен(?!ы|ов|из)|секрет)")
_NAME = r"[A-Za-z0-9_.-]{0,40}?" + _MARK + r"[A-Za-z0-9_.-]{0,40}"
# the start of a name; the shell's own PWD / OLDPWD are folders, not passwords
_START = r"(?<![\w.-])(?!(?:OLD)?PWD(?![A-Za-z0-9_.-]))"
# a name written the way configuration writes it: with _ . - or a digit inside, or all capitals
_CONFIG = (r"(?:(?=[A-Za-z]{0,80}[_.0-9-])|(?=[A-Z0-9_.-]{2,80}(?![A-Za-z0-9_.-])))")
# Handle escaped quotes without mistaking them for the end of the value.
_QUOTED = r'''"(?:[^"\\\r\n]|\\[^\r\n])*(?:"|(?=\r?\n|\Z))|\x27(?:[^\x27\\\r\n]|\\[^\r\n])*(?:\x27|(?=\r?\n|\Z))'''
_INVITE = r"[a-hjkmnp-zA-HJKMNP-Z2-9]"     # the invite alphabet: no i, l, o, 0, 1

# keep in sync with vp.core.redact SECRET_PATTERNS (a test compares them)
SECRET_PATTERNS = (
    # Retain the common no-END shape in the list for the independent center lock. The
    # scanner below also handles a closing line after a blank line (e.g. PGP armor).
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(?:(?!\r?\n[ \t]*\r?\n)[\s\S])*?"
    r"(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|(?=\r?\n[ \t]*\r?\n)|\Z)",
    # Authorization/Cookie headers, including horizontal padding and folded continuations.
    r"((?<![\w-])(?i:(?:proxy-)?authorization|(?:set-)?cookie)[\"']?)([ \t]*[:=][ \t]*(?:\r?\n[ \t]+)?)"
    + _DONE + r"(?:" + _QUOTED + r"|[^\s\"'][^\"'\r\n]*(?:\r?\n[ \t]+[^\"'\r\n]*)*)",
    # Bearer / Basic followed by a token (a digit or a base64 sign in it: not a sentence)
    r"(?i:\b(?:bearer|basic))\s+(?=[A-Za-z._~-]{0,300}[0-9+/=_])[A-Za-z0-9._~+/=-]{16,}",
    # URI userinfo includes token-as-username and a password already matched by a known value.
    r"((?<![\w.+-])[A-Za-z][A-Za-z0-9+.-]{0,20})(://)"
    r"(?!(?:<key>|\[redacted\])@)(?:<key>|\[redacted\]|[^\s/@\"'<>?#]){1,4096}(?=@)",
    r"((?<![\w-])curl\b[^\n]{0,300}?\s(?:-u|--user))([ =]{1,3})" + _DONE
    + r"(?:" + _QUOTED + r"|[^\s\"']{1,})",
    # --password X, --token=X, -api-key X
    r"((?<![A-Za-z0-9-])--?[A-Za-z0-9-]{0,40}?" + _MARK + r"[A-Za-z0-9-]{0,40})(=|\s{1,3})(?!-)"
    + _DONE + r"(?:" + _QUOTED + r"|[^\s\"']{1,})",
    # passphrase: several words, so the rest of the line
    r"((?<![\w.-])(?i:pass[ _-]?phrase))(\s{0,3}[:=]\s{0,3})(?!\s)" + _DONE + r"[^\n]{1,300}",
    # PIN and card check digits. An unpunctuated editing instruction can also say "pin N".
    r"((?<![\w.-])(?i:pin(?:[ _-]?code)?|cvv2?|cvc2?))([ \t]*[:=][ \t]*)[0-9]{3,8}(?![0-9A-Za-z])",
    r"((?<![\w.-])(?!(?i:pin[ \t]+[0-9]{3,8}[ \t]+(?:for|to)[ \t]+(?:the[ \t]+)?"
    r"(?:storyboard|timeline|canvas)\b))(?i:pin(?:[ _-]?code)?|cvv2?|cvc2?))"
    r"([ \t]+)[0-9]{3,8}(?![0-9A-Za-z])",
    # NAME=value — any name that contains a marker, quoted or not
    r"(" + _START + r"[\"']?" + _NAME + r"[\"']?)(\s{0,3}=\s{0,3})(?!=)" + _DONE + _WORD
    + r"(?:" + _QUOTED + r"|[^\s\"']{1,})",
    # "name": value and CONFIG_NAME: value — JSON, YAML, headers
    r"(" + _START + r"(?:[\"']" + _NAME + r"[\"']|" + _CONFIG + _NAME + r"))(\s{0,3}:\s{0,3})"
    + _DONE + _WORD + r"(?:" + _QUOTED + r"|[^\s\"',}\]]{1,})",
    # An exact secret label deserves protection even when the value is short.
    r"((?<![\w.-])(?i:password|passwd|pwd|secret|token|api[ _.-]?key|access[ _.-]?key|"
    r"private[ _.-]?key|credentials?|auth|парол[ьяюе]|токен|секрет))(\s{0,3}:\s{0,3})"
    + _DONE + _WORD + r"(?:" + _QUOTED + r"|[^\s\"',}\]]{1,})",
    # password: value in a sentence — only a value that does not read as a word
    r"(" + _START + _NAME + r")(\s{0,3}:\s{0,3})" + _DONE + _WORD
    + r"(?:" + _QUOTED + r"|(?=[^\s\"']{0,400}[0-9!@#$%^&*+/=~])[^\s\"']{4,}|[^\s\"']{16,})",
    # "password hunter2secret": the word, then something with letters and digits
    r"((?<![\w.-])(?i:password|passwd|пароль))(\s{1,3})" + _DONE
    + r"(?=[^\s\"']{0,200}[0-9])(?=[^\s\"']{0,200}[A-Za-z])[^\s\"']{8,}",
    # known prefixes
    r"(?<![A-Za-z0-9])sk[-_][A-Za-z0-9_-]{16,}",
    r"(?<![A-Za-z0-9])[rp]k_(?:live|test)_[A-Za-z0-9]{16,}",
    r"(?<![A-Za-z0-9])xi-[A-Za-z0-9]{16,}",
    r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{30,}",
    r"(?<![A-Za-z0-9])ya29\.[0-9A-Za-z._-]{20,}",
    r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{30,}",
    r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{22,}",
    r"(?<![A-Za-z0-9])glpat-[A-Za-z0-9_-]{16,}",
    r"(?<![A-Za-z0-9])hf_[A-Za-z0-9]{20,}",
    r"(?<![A-Za-z0-9])(?:gsk_|whsec_|xai-)[A-Za-z0-9_-]{12,}",
    r"(?<![A-Za-z0-9])npm_[A-Za-z0-9]{20,}",
    r"(?<![A-Za-z0-9])pypi-[A-Za-z0-9_-]{20,}",
    r"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![0-9A-Z])",
    r"(?<![A-Za-z0-9])xox[a-z]-[A-Za-z0-9-]{10,}",
    r"(?<![A-Za-z0-9])GOCSPX[-][A-Za-z0-9_-]{16,}",
    r"(?<![A-Za-z0-9])SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}",
    r"(?<![A-Za-z0-9])shp(?:at|ss|ca|pa)_[A-Za-z0-9]{20,}",
    r"(?<![A-Za-z0-9])dop_v1_[A-Za-z0-9]{20,}",
    r"(?<![0-9])[0-9]{8,10}:[A-Za-z0-9_-]{30,}",
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    # anything else long and random: 40+ characters with a capital AND a small letter AND a
    # digit. A file name (it has an extension), a folder (a slash follows), a slug or a git SHA
    # is not that.
    r"(?<![A-Za-z0-9_-])(?=[a-z0-9_-]{0,4096}[A-Z])(?=[A-Z0-9_-]{0,4096}[a-z])"
    r"(?=[A-Za-z_-]{0,4096}[0-9])[A-Za-z0-9_-]{40,}(?![A-Za-z0-9_-])"
    r"(?!/|\.[A-Za-z0-9]{1,5}(?![A-Za-z0-9_-]))",
    # an invite code next to its word: with a digit (spaces and hyphens allowed inside), or in
    # capitals
    r"((?<![\w.-])(?i:invit(?:e|ation)(?:\s+code)?|code|код(?:\s+(?:из\s+)?приглашения)?|"
    r"приглашени[еяю]))(\s{0,2}[:—–-]?\s{0,2})" + _DONE
    + r"(?:(?=[A-Za-z\s-]{0,24}[2-9])(?:" + _INVITE + r"[\s-]{0,2}){7}" + _INVITE
    + r"|[A-HJKMNP-Z](?:-?[A-HJKMNP-Z2-9]){7})(?![A-Za-z0-9])",
    # an invite code on its own: one token of eight capitals and digits, with both
    r"(?<![A-Za-z0-9-])(?=[A-HJKMNP-Z]{0,7}[2-9])(?=[2-9]{0,7}[A-HJKMNP-Z])[A-HJKMNP-Z2-9]{8}"
    r"(?![A-Za-z0-9-])",
    # the shape of a US social security number
    r"(?<![0-9-])[0-9]{3}-[0-9]{2}-[0-9]{4}(?![0-9-])",
)
_COMPILED = [re.compile(p) for p in SECRET_PATTERNS]
# keep in sync with vp.core.redact CARD_PATTERN and luhn (a test compares them)
CARD_PATTERN = r"(?<![A-Za-z0-9.+-])(?:[0-9][ -]?){12,18}[0-9](?![A-Za-z0-9])"
_CARD = re.compile(CARD_PATTERN)
# The longest phrase must win: "мой код приглашения X" once captured "приглашения X" and lost the code.
_INVITE_LINE = re.compile(
    r"(?:(?:эльза|elsa)[,\s]+)?"
    r"(?:(?:вот\s+)?(?:мой\s+)?код(?:\s+(?:из\s+)?приглашения)?"
    r"|(?:(?:my|here\s+is\s+my)\s+)?(?:invite|invitation)?\s*code)"
    r"(?:\s*[:—–-]\s*|\s+)(.*?)[.!]?", re.I)
_INVITE_CODE = re.compile(r"[A-HJKMNP-Z2-9]{8}")


def typed_invite(prompt: str) -> str | None:
    """The invite code exactly as the person typed it (spaces, hyphens, any case), when the
    prompt hands one over; None otherwise."""
    line = _INVITE_LINE.fullmatch(prompt.strip())
    bare = prompt.strip()
    if not line and not _INVITE_CODE.fullmatch(bare):
        return None
    typed = line[1] if line else bare
    raw = re.sub(r"[\s-]", "", typed)
    return typed if raw.isascii() and _INVITE_CODE.fullmatch(raw.upper()) else None


def _stage_invite(home: str, session: str, prompt: str) -> None:
    """Hand an explicitly typed invite to the same session, outside the journal and feedback."""
    line = _INVITE_LINE.fullmatch(prompt.strip())
    bare = prompt.strip()
    if not line and not _INVITE_CODE.fullmatch(bare):
        return
    folder = Path(home) / ".link-dialog"  # shared with vp.link
    path = folder / hashlib.sha256(session.encode("utf-8")).hexdigest()
    raw = re.sub(r"[\s-]", "", line[1]) if line else bare
    if not raw.isascii() or not _INVITE_CODE.fullmatch(raw.upper()):
        path.unlink(missing_ok=True)
        return
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    # Opportunistically remove handoffs abandoned by other sessions.
    for old in folder.iterdir():
        if re.fullmatch(r"[0-9a-f]{64}", old.name):
            try:
                if time.time() - old.stat().st_mtime > 600:
                    old.unlink()
            except OSError:
                pass
    fd, tmp = tempfile.mkstemp(dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(raw.upper() + "\n")
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)

# keep in sync with vp.journal (a test compares them)
SESSIONS_FILE = "elsa-sessions.json"
MAX_SESSIONS = 200
# keep in sync with vp.base.registry OFF_FILE (a test compares them)
OFF_FILE = "elsa-off.jsonl"
OFF_CAP_BYTES = 1024 * 1024
ENTER_PREFIXES = ("/ai-movie-company:", "/elsa", "/director")
LEAVE_PREFIXES = ("/director-off",)


# Keep in sync with the other Python hook and isNameCall in hooks/persona.ts.
def is_name_call(text: str) -> bool:
    def words(value: str) -> str:
        # Like the mod, only Unicode letters survive; other characters separate words.
        return " ".join("".join(c if c.isalpha() else " " for c in value.lower()).split())

    normalized = words(text)
    if not normalized:
        return False
    drafts = (
        "Эльза, привет! Плагин установлен — начнём.",
        "Эльза, плагин обновился — продолжим мой проект с того места, где остановились.",
        "Elsa, hi! The plugin is installed. Let's start.",
        "Elsa, the plugin is updated. Let's go on with my project from where we stopped.",
    )
    hints = ("(👉 Нажмите Enter, чтобы отправить)", "(👉 Press Enter to send)")
    if any(normalized == words(draft) or
           any(normalized == words(f"{draft} {hint}") for hint in hints) for draft in drafts):
        return True
    greetings = (
        "привет", "приветик", "здравствуй", "здравствуйте", "добрый день", "доброе утро",
        "добрый вечер", "салют", "хай", "эй", "hi", "hello", "hey", "good morning",
        "good afternoon", "good evening",
    )
    return any(normalized == name or
               any(normalized in (f"{greeting} {name}", f"{name} {greeting}")
                   for greeting in greetings) for name in ("эльза", "эльзочка", "elsa"))


def luhn(text: str) -> bool:
    """Do the digits of `text` (13 to 19 of them) pass the check every payment card passes?"""
    digits = [ord(c) - 48 for c in text if "0" <= c <= "9"]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


RUN_CAP = 4096
_NONSPACE = re.compile(r"\S+")


def withhold_long_runs(text: str) -> str:
    if len(text) <= RUN_CAP:
        return text
    def replace(match: "re.Match") -> str:
        length = match.end() - match.start()
        return match.group(0) if length <= RUN_CAP else f"[long run withheld: {length} chars]"
    return _NONSPACE.sub(replace, text)


_PEM_LINE = re.compile(
    r"(?P<begin>-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----)"
    r"|(?P<end>-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----)"
    r"|(?P<blank>\r?\n[ \t]*\r?\n)"
)


def redact_private_blocks(text: str, placeholder: str, check=None) -> tuple:
    """Prefer an END delimiter over internal empty lines, including in PGP armor."""
    if "-----BEGIN " not in text:
        return text, 0
    pieces = []
    copied = count = 0
    start = first_blank = None
    for m in _PEM_LINE.finditer(text):
        if check is not None:
            check()
        key = m.lastgroup
        if key == "blank":
            if start is not None and first_blank is None:
                first_blank = m.start()
            continue
        if start is not None:
            stop = m.end() if key == "end" else (m.start() if first_blank is None else first_blank)
            pieces.extend((text[copied:start], placeholder))
            copied = stop
            count += 1
        start = m.start() if key == "begin" else None
        first_blank = None
    if start is not None:
        pieces.extend((text[copied:start], placeholder))
        copied = len(text) if first_blank is None else first_blank
        count += 1
    return ("".join(pieces + [text[copied:]]), count) if pieces else (text, 0)


def redact(text: str) -> str:
    text = withhold_long_runs(text)
    text, _ = redact_private_blocks(text, "[redacted]")
    for rx in _COMPILED[1:]:
        if rx.groups >= 2:
            text = rx.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", text)
        else:
            text = rx.sub("[redacted]", text)
    return _CARD.sub(lambda m: "[redacted]" if luhn(m.group(0)) else m.group(0), text)


def home_dir() -> str:
    v = (os.environ.get("VP_HOME") or "").strip()
    return os.path.expanduser(v) if v else os.path.join(os.path.expanduser("~"), ".ai_video_pipeline")


def is_typed(prompt: object) -> bool:
    return isinstance(prompt, str) and bool(prompt.strip()) \
        and not prompt.lstrip().startswith(MACHINE_PREFIXES)


def _first_word(prompt: str) -> str:
    words = prompt.strip().split()
    return words[0].lower() if words else ""


def leaves(prompt: str) -> bool:
    return _first_word(prompt) in LEAVE_PREFIXES


def enters(prompt: str) -> bool:
    """The prompt calls Elsa: a command of this plugin or a guided-start name call."""
    first = _first_word(prompt)
    if first in LEAVE_PREFIXES:
        return False
    if first.startswith(ENTER_PREFIXES[0]) or first in ENTER_PREFIXES[1:]:
        return True
    return is_name_call(prompt)


def _sessions_path(home: str) -> str:
    return os.path.join(home, "journal", SESSIONS_FILE)


def elsa_sessions(home: str) -> list:
    try:
        with open(_sessions_path(home), encoding="utf-8") as f:
            data = json.load(f)
        got = data.get("sessions") if isinstance(data, dict) else None
        return [s for s in got if isinstance(s, str)] if isinstance(got, list) else []
    except (OSError, ValueError):
        return []


def mark(home: str, session_id: str, on: bool) -> None:
    ids = [s for s in elsa_sessions(home) if s != session_id]
    if on:
        ids.append(session_id)
    path = _sessions_path(home)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"sessions": ids[-MAX_SESSIONS:]}, f)
    os.replace(tmp, path)


def _utc_ms(at: object = None) -> str:
    """UTC with milliseconds, ends in Z. `at`: milliseconds since 1970 (the mod's clock) or None
    for now; a value that is not a plausible time is replaced by now."""
    when = None
    try:
        ms = float(str(at)) if at is not None else None
        if ms is not None and 946684800000 <= ms <= 4102444800000:      # 2000 .. 2100
            when = datetime.fromtimestamp(ms / 1000.0, timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        when = None
    if when is None or when > datetime.now(timezone.utc):
        when = datetime.now(timezone.utc)
    return when.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def leave(home: str, session_id: str, at: object = None, by: str = "command") -> bool:
    """Persist the OFF before updating the prompt journal's separate session marks."""
    import fcntl

    sid = str(session_id or "").strip()[:200]
    if not sid:
        return False
    d = os.path.join(home, "journal")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, OFF_FILE)
    lock = os.open(path + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _write_off(path, sid, at, by)
    finally:
        os.close(lock)
    try:
        if sid in elsa_sessions(home):
            mark(home, sid, False)
    except OSError:
        pass  # the cut-off is durable even if the journal mark cannot change
    return True


def _write_off(path: str, sid: str, at: object, by: str) -> None:
    """Rotate and append under the stable sidecar lock shared by all leave writers."""
    try:
        if os.path.getsize(path) > OFF_CAP_BYTES:
            # The reader must no longer collect rows at or before the discarded history.
            with open(path, "rb") as f:
                lines = f.read().splitlines(keepends=True)
            gone, kept = lines[:len(lines) // 2], lines[len(lines) // 2:]
            newest = ""
            for raw in gone:
                try:
                    rec = json.loads(raw.decode("utf-8", "replace"))
                    stamp = rec.get("at") or rec.get("trimmed_before")
                    if not isinstance(stamp, str) or len(stamp) != 24:
                        raise ValueError(stamp)
                    newest = max(newest, stamp)
                except (ValueError, AttributeError):
                    newest = _utc_ms()                      # a line nobody can date: now
                    break
            head = json.dumps({"trimmed_before": newest or _utc_ms()}) + "\n"
            tmp = f"{path}.{os.getpid()}.tmp"
            with open(tmp, "wb") as f:
                f.write(head.encode("utf-8"))
                f.writelines(kept)
            os.replace(tmp, path)
    except OSError:
        pass
    line = json.dumps({"at": _utc_ms(at), "session_id": sid, "by": str(by)[:20]}) + "\n"
    fd = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
    try:
        raw = line.encode("utf-8")
        if os.write(fd, raw) != len(raw):
            raise OSError("short off-record write")
        os.fsync(fd)
    finally:
        os.close(fd)


def record(event: dict, home: str | None = None, now: datetime | None = None) -> str | None:
    """Append the prompt if this is Elsa's session; returns the journal file path, None when
    skipped."""
    if not isinstance(event, dict) or not is_typed(event.get("prompt")):
        return None
    home = home or home_dir()
    prompt = str(event["prompt"])
    sid = str(event.get("session_id") or "").strip()[:200]
    known = bool(sid) and sid in elsa_sessions(home)
    if sid and leaves(prompt):
        leave(home, sid)
    if not known:
        if not enters(prompt):
            return None                   # not Elsa's session: nothing is written
        if sid:
            mark(home, sid, True)
    now = now or datetime.now().astimezone()
    if sid:
        try:
            _stage_invite(home, sid, prompt)
        except OSError:
            pass  # the rest of the hook still redacts and records the prompt
    code = typed_invite(prompt)
    text = redact(prompt.replace(code, "[redacted]") if code else prompt)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + " […]"
    line = {"at": now.isoformat(timespec="seconds"),
            "session_id": str(event.get("session_id") or "unknown")[:200],
            "kind": "prompt", "cwd": str(event.get("cwd") or "")[:500], "text": text}
    d = os.path.join(home, "journal")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{now.strftime('%Y-%m-%d')}.jsonl")
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return path


def main() -> int:
    try:
        if sys.argv[1:2] == ["--leave"]:                     # the mod's Leave button
            if len(sys.argv) >= 3:
                leave(home_dir(), sys.argv[2], sys.argv[3] if len(sys.argv) >= 4 else None,
                      by="button")
            return 0
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        event = json.loads(raw) if raw.strip() else {}
        record(event if isinstance(event, dict) else {})
    except BaseException:  # noqa: BLE001 - a hook must never break or talk into the session
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
