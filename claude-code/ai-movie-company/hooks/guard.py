#!/usr/bin/env python3
"""ai-movie-company hook: the install guard, the terms gate and the session mode record.

Wired in hooks/hooks.json (plugin hooks are active in every session where the plugin is enabled):
  PreToolUse  Bash|Write|Edit|MultiEdit|NotebookEdit -> guard.py pretool
  PreToolUse  AskUserQuestion                        -> guard.py ask
  UserPromptSubmit                                   -> guard.py prompt

pretool — one decision per tool call, printed as PreToolUse JSON (or nothing = no opinion):
  1. STOP (deny) a Bash command that brings outside code onto the machine: package installs
     (npm/pnpm/yarn/bun install|add|ci|exec, npx/pnpx/bunx, pip/pipx/uv/uvx, brew/port, cargo,
     gem, go install|get, conda/mamba, apt/yum/dnf, composer, poetry, deno install), `claude plugin
     install` / `claude plugin marketplace add` / `claude mcp add`, a download piped into a shell or
     an interpreter, a download followed by running it, a macOS `installer -pkg`. The reason tells
     Claude to vet it with the plugin's `vet` skill and to explain the stop to the person.
     Let through without a stop: the plugin's own engine (`.../scripts/vp …`, incl. `vp extras
     install` and `vp ffmpeg install`), the plugin's own installer from the official store URL piped into bash/sh, and
     `npm ci --ignore-scripts` in the Remotion workspace (<vp_home>/remotion/…) whose
     package-lock.json is byte-equal to the plugin's own.
  2. A stopped command passes ONCE after the person approved it: `vp guard approve <id>` (needs
     the person's own answer after the stop — vp.gates.human) writes a single-use approval tied to
     the sha256 of the exact command, valid 30 minutes; this hook consumes it.
  3. TERMS: installs and publishing (the installer, `vp extras install`, `vp ffmpeg install`, an
     approved install, `vp approve set`, `vp run`/`vp stage` of a job that uploads) wait for the accepted terms
     (<vp_home>/consent.json, current terms and disclosure).
     The terms are the one setting taken in the chat (owner, 2026-12-10), and only while the current
     terms are NOT accepted: `vp consent show` -> the terms form (AskUserQuestion «Принимаю» /
     «Прочитать полностью» / «Не сейчас», whose question the `ask` hook rebuilds with the exact
     summary) -> `vp consent accept` (needs a show from this session after its latest SessionStart)
     or `vp consent later`. The panel's «Условия» block accepts too.
  3b. CONSENT LIMITER (owner, 2026-12-10): once the current terms are accepted, every
     `consent show|accept|later` and every terms form (AskUserQuestion with «Принимаю» + «Не
     сейчас», or I accept + Not now) is denied: consent is no longer a topic of the chat.
     `consent withdraw` is denied from the chat in every state: withdrawal is the panel's only.
     `consent status` stays readable.
  3a. SETTINGS change only in Elsa's panel (owner, 2026-12-09): an engine call (the launcher or
     `python -m vp`) of `guard on|off`, `mode enable|decline|undo`,
     `base on|off`, `telemetry on|off`, `notify on|off`, `link redeem|off`, `update install` or
     `panel …` is denied with a reason that tells Claude to say in one line where to click. The panel
     runs the engine from the plugin's mod, not through Claude's Bash, so this never stops it.
     `vp guard approve` (one install, after the person's own «Ставим») stays in the chat.
  4. PROTECTED state: Claude's tools may not write the guard's own files (consent, approvals,
     guard settings, mode, the user-input record) — only the plugin's engine does, behind the
     human gate. Reading them with cat/ls/grep is fine.
  5. FEWER QUESTIONS (opt-in, the panel's «Меньше вопросов»): in Elsa's workspace plain calls of the plugin's
     own engine are allowed without Claude's permission card (permissionDecision allow): one call,
     or several joined by `;` / `&&` / `||`, each with the safe env only (VP_JUDGE,
     CLAUDE_PLUGIN_DATA) and the launcher written literally; output to /dev/null or `2>&1`; the
     last call may be piped into head/tail/wc or a plain grep (`own_calls_only`). Anything else
     (substitution, a variable as the program, writing redirections, other programs) gets
     Claude's normal card. Steps 1–4 decide first.
prompt — remembers the session's permission mode (hook input `permission_mode`) and cwd in
  <runtime>/session_modes.json, so `vp mode status` can say whether this session asks before
  every command. Never stores what the person wrote.
  Never adds anything to the conversation: the terms are asked by Elsa's own start
  (commands/start.md) and by the gate before an install, upload or publication.
ask — PreToolUse for AskUserQuestion: a terms form gets its question rebuilt by code with the exact
  summary while the terms are not accepted (`terms_form`); once they are, the form is denied (3b).

Off switch (documented, explicit): envAIMC_GUARD=off for the process that runs Claude, or
the panel's «Проверка установок» switch, which writes <vp_home>/guard/settings.json.
The terms gate, the settings rule (3a) and the protected state stay on even then.

FAILS CLOSED on what matters, open on the rest (owner decision 2026-11-19). If the decision above
crashes or runs past INTERNAL_DEADLINE_S (a SIGALRM watchdog, well inside the 10 s hook timeout
of hooks.json), `fail_safe` decides from the raw event with a few plain, linear regexes:
  - a Bash command that LOOKS like it adds outside code (install_shaped: package-manager install
    verbs, npx/uvx/…, `claude plugin install|marketplace add`, `claude mcp add`, a download piped
    into a shell or interpreter, `installer -pkg`) -> deny, with a plain reason and the way out;
  - a Bash command or a Write/Edit that names the guard's protected files -> deny;
  - a recognizable `vp consent withdraw` -> deny (panel only); `vp consent accept` -> deny rather
    than skip the session check (or, with the terms accepted, any `consent show|accept|later`);
  - a recognizable settings command (3a) -> deny, with the same "where to click" reason;
  - anything else (ls, git, ffprobe, the plugin's own engine, editing a script …) -> no opinion,
    so a guard bug never blocks normal work.
  The guard's off switch is honoured on this path too: with AIMC_GUARD=off (or the panel's switch)
  install-shaped commands go through, so a broken hook can never brick the session — the way out
  is to start Claude with AIMC_GUARD=off (Elsa says so in the stop reason and in her contract).
  If fail_safe itself fails, the hook prints nothing (no opinion).
Not covered (stated in docs/safety-terms-mode-2026-11-19.md): python3 missing or a syntax error
in this file, and Claude Code's own hook timeout — both run before or outside this code and are
fail-open by Claude Code's rules for non-blocking hook errors.

Contract: standard library only, fast, exit 0 on every path.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import signal
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple

TERMS_VERSION = "2026-12-08-alpha4"      # keep in sync with vp.safety (a test checks)
TERMS_DISCLOSURE_VERSION = "2026-12-08-alpha4-r4"
INSTALLER_ENV = re.compile(r"ELSA_LANG=(?:ru|en)|ELSA_CODE=[A-HJKMNP-Z2-9]{8}")
INSTALLER_URL = ("https://raw.githubusercontent.com/alexeykrol/plugins/main/claude-code/"
                 "ai-movie-company/install.sh")
APPROVAL_TTL_S = 30 * 60
CONSENT_SHOW_TTL = timedelta(minutes=30)
MAX_PENDING = 20
MAX_SESSIONS = 50
INTERNAL_DEADLINE_S = 4.0                 # < the 10 s hook timeout in hooks.json
OWN_ROOT = Path(__file__).resolve().parent.parent

SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish", "csh", "tcsh"}
INTERPRETERS = SHELLS | {"python", "python2", "python3", "node", "perl", "ruby", "php", "osascript",
                         "deno", "bun", "pwsh", "source", "."}
DOWNLOADERS = {"curl", "wget", "fetch", "http", "https", "aria2c"}
WRAPPERS = {"sudo", "doas", "env", "command", "builtin", "nohup", "time", "nice", "exec", "noglob",
            "stdbuf", "caffeinate"}
READ_ONLY = {"cat", "ls", "head", "tail", "grep", "rg", "wc", "stat", "file", "jq", "less", "more"}
SEPARATORS = {";", "&&", "||", "|", "|&", "&", "(", ")", "\n"}
# env assignments a pre-approved engine call may carry (VP_PYTHON would run another interpreter)
PREAPPROVE_ENV = {"VP_JUDGE", "CLAUDE_PLUGIN_DATA"}
INSTALLER_CURL_FLAGS = {"-f", "-s", "-S", "-L", "-fsSL", "-fsS", "-sSL", "-fSL", "-sL", "-fL",
                        "--fail", "--silent", "--show-error", "--location", "--proto", "=https",
                        "--tlsv1.2", "--proto=https"}

PKG_VERBS = {
    "npm": {"install", "i", "in", "ins", "inst", "insta", "instal", "isnt", "isnta", "isntal",
            "isntall", "add", "ci", "clean-install", "ic", "install-clean", "isntall-clean",
            "install-ci-test", "cit", "install-test", "it", "update", "up", "upgrade", "udpate",
            "exec", "x", "link", "ln", "rebuild", "rb"},
    "pnpm": {"install", "i", "add", "update", "up", "upgrade", "dlx", "exec", "link", "ln",
             "rebuild", "rb", "import"},
    "yarn": {"install", "add", "dlx", "up", "upgrade", "upgrade-interactive", "link", "global",
             "create"},
    "bun": {"install", "i", "add", "a", "update", "x", "link", "create"},
    "pip": {"install", "download", "wheel"},
    "pipx": {"install", "run", "inject", "upgrade", "upgrade-all", "reinstall", "reinstall-all"},
    "uv": {"add", "sync", "tool", "pip", "run"},
    "brew": {"install", "reinstall", "upgrade", "tap", "bundle", "cask"},
    "port": {"install", "upgrade"},
    "cargo": {"install", "add", "binstall"},
    "gem": {"install", "update"},
    "go": {"install", "get", "run"},
    "conda": {"install", "create", "update", "upgrade"},
    "mamba": {"install", "create", "update", "upgrade"},
    "micromamba": {"install", "create", "update"},
    "apt": {"install", "upgrade", "full-upgrade"},
    "apt-get": {"install", "upgrade", "dist-upgrade"},
    "yum": {"install", "update", "upgrade", "localinstall"},
    "dnf": {"install", "update", "upgrade"},
    "composer": {"require", "install", "update", "global", "create-project"},
    "poetry": {"add", "install", "update", "self"},
    "deno": {"install", "add"},
    "snap": {"install"},
    "flatpak": {"install"},
    "mas": {"install"},
}
ALWAYS_RUNS_OUTSIDE_CODE = {"npx", "pnpx", "bunx", "uvx", "pipx-run"}
PKG_DESCR = {
    "npm": "npm packages", "pnpm": "npm packages (pnpm)", "yarn": "npm packages (yarn)",
    "bun": "npm packages (bun)", "pip": "Python packages (pip)", "pipx": "a Python program (pipx)",
    "uv": "Python packages (uv)", "brew": "Homebrew software", "port": "MacPorts software",
    "cargo": "Rust crates", "gem": "Ruby gems", "go": "Go modules", "conda": "conda packages",
    "mamba": "conda packages", "micromamba": "conda packages", "apt": "system packages",
    "apt-get": "system packages", "yum": "system packages", "dnf": "system packages",
    "composer": "PHP packages", "poetry": "Python packages (poetry)", "deno": "Deno modules",
    "snap": "a snap package", "flatpak": "a flatpak app", "mas": "a Mac App Store app",
}


# ---- places ------------------------------------------------------------------------------------

def vp_home() -> Path:
    v = (os.environ.get("VP_HOME") or "").strip()
    return Path(v).expanduser() if v else Path.home() / ".ai_video_pipeline"


def runtime_dir() -> Path:
    for key in ("VP_RUNTIME_DIR", "CLAUDE_PLUGIN_DATA"):
        v = (os.environ.get(key) or "").strip()
        if v:
            return Path(v).expanduser()
    return Path.home() / ".ai_video_pipeline" / "runtime"


def guard_dir() -> Path:
    return vp_home() / "guard"


def protected_paths() -> list[Path]:
    h = vp_home()
    return [h / "consent.json", h / "mode.json", guard_dir() / "settings.json",
            guard_dir() / "approvals.json", guard_dir() / "pending.json",
            runtime_dir() / "user_input.json", runtime_dir() / "session_modes.json"]


PROTECTED_MARKERS = ("consent.json", ".ai_video_pipeline/guard/", ".ai_video_pipeline/mode.json",
                     "user_input.json", "session_modes.json", "approvals.json", "AIMC_GUARD")


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(t: datetime) -> str:
    return t.isoformat(timespec="microseconds")


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, UnicodeDecodeError):
        return {}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@contextmanager
def locked_json(path: Path):
    """Serialize hook updates without locking the inode that write_json replaces."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(f".{path.name}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield read_json(path)


def session_id(event: dict) -> str:
    sid = event.get("session_id")
    return sid if isinstance(sid, str) and sid.strip() and sid != "unknown" else ""


def session_modes_path() -> Path:
    return runtime_dir() / "session_modes.json"


def session_records(data: dict) -> dict:
    sessions = data.get("sessions")
    if not isinstance(sessions, dict):
        return {}
    return {sid: rec for sid, rec in sessions.items() if isinstance(rec, dict)}


def update_session(sid: str, fields: dict, *, latest: bool = False) -> None:
    path = session_modes_path()
    with locked_json(path) as data:
        sessions = session_records(data)
        rec = sessions.setdefault(sid, {})
        rec.update(fields)
        if len(sessions) > MAX_SESSIONS:
            def updated(item):
                return max(str(item[1].get(key) or "") for key in
                           ("at", "started_at", "consent_show_requested_at"))
            sessions = dict(sorted(sessions.items(), key=updated)[-MAX_SESSIONS:])
        data["sessions"] = sessions
        if latest:
            data["latest"] = dict(fields, session_id=sid)
        write_json(path, data)


def remember_session_start(sid: str) -> None:
    update_session(sid, {"started_at": iso(now())})


def guard_on() -> bool:
    if (os.environ.get("AIMC_GUARD") or "").strip().lower() == "off":
        return False
    return read_json(guard_dir() / "settings.json").get("enabled", True) is not False


def _current_consent(c: dict) -> bool:
    return (c.get("version") == TERMS_VERSION and c.get("disclosure") == TERMS_DISCLOSURE_VERSION
            and bool(c.get("accepted_at")))


def terms_accepted() -> bool:
    return _current_consent(read_json(vp_home() / "consent.json"))


def command_sha(command: str) -> str:
    return hashlib.sha256(command.strip().encode("utf-8")).hexdigest()


# ---- parsing -----------------------------------------------------------------------------------

_WORD_PART = r"""\\[\s\S]|'[^']*'|"(?:\\[\s\S]|[^"\\])*"|[^ \t\r\n;&|()<>'"\\]+"""
_WORD = rf"(?:{_WORD_PART})+"
_WORD_PARTS = re.compile(_WORD_PART)
_HEREDOC_SCAN = re.compile(
    r"""\\[\s\S]|'[^']*'|"(?:\\[\s\S]|[^"\\])*"|(?<![^\s;&|()<>])\#[^\n]*"""
    rf"""|(?<!<)(?P<op><<-?)(?!<)[ \t]*(?P<word>{_WORD})"""
    r"""|\n"""
)


def _shell_word(raw: str) -> str:
    """Remove shell quoting without evaluating expansions."""
    parts = []
    for match in _WORD_PARTS.finditer(raw):
        part = match[0]
        if part.startswith("'"):
            part = part[1:-1]
        elif part.startswith('"'):
            part = re.sub(r'\\([$"`\\\n])', lambda m: "" if m[1] == "\n" else m[1], part[1:-1])
        elif part.startswith("\\"):
            part = "" if part == "\\\n" else part[1:]
        parts.append(part)
    return "".join(parts)


def split_heredocs(command: str) -> tuple[str, dict[str, str]]:
    """Keep the full header and associate each redirection with its raw stdin."""
    prefix = "__AIMC_HEREDOC_"
    while prefix in command:
        prefix += "_"
    out: list[str] = []
    pending: list[tuple[str, bool, str]] = []
    bodies: dict[str, str] = {}
    pos = copied = serial = 0
    while match := _HEREDOC_SCAN.search(command, pos):
        pos = match.end()
        if match["op"]:
            word = match["word"]
            delimiter = _shell_word(word)
            marker = f"{prefix}{serial}"
            serial += 1
            quoted = any(c in word for c in "'\"\\")
            out.extend((command[copied:match.start("op")], "<< ", f"'{marker}'" if quoted else marker))
            copied = pos
            pending.append((delimiter, match["op"] == "<<-", marker))
        elif match[0] == "\n" and pending:
            out.append(command[copied:pos])
            for delimiter, strip_tabs, marker in pending:
                start = pos
                while pos < len(command):
                    end = command.find("\n", pos)
                    end = len(command) if end < 0 else end
                    line = command[pos:end]
                    if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                        body = command[start:pos]
                        bodies[marker] = re.sub(r"(?m)^\t+", "", body) if strip_tabs else body
                        pos = min(end + 1, len(command))
                        break
                    pos = min(end + 1, len(command))
                else:
                    bodies[marker] = command[start:pos]
            pending.clear()
            copied = pos
    return "".join(out) + command[copied:], bodies


_PUNCTUATION = r";;&|;;|;&|<<<|<<|&>>|&>|>>|>\||>&|<&|<>|&&|\|\||\|&|[;&|()<>\n]"
_REDIRECTS = {"<", "<<", "<<<", "<&", "<>", ">", ">>", ">|", ">&", "&>", "&>>"}
_SHELL_TOKEN = re.compile(rf"(?P<space>[ \t\r]+)|(?P<op>{_PUNCTUATION})|(?P<word>{_WORD})")


class ShellToken(NamedTuple):
    value: str
    operator: bool = False
    quoted: bool = False
    fd: str | None = None


class Redirect(NamedTuple):
    op: str
    target: ShellToken
    fd: str | None = None


def tokenize(command: str) -> list[ShellToken]:
    return _tokenize_header(split_heredocs(command)[0])


def _header_text(command: str) -> str:
    """Remove comments and real line continuations before identifying adjacent tokens."""
    out: list[str] = []
    quote = ""
    at_word_start = True
    i = 0
    while i < len(command):
        c = command[i]
        if c == "\\" and quote != "'" and i + 1 < len(command):
            if command[i + 1] != "\n":
                out.append(command[i:i + 2])
                at_word_start = False
            i += 2
            continue
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
            at_word_start = False
        elif c == "#" and at_word_start:
            end = command.find("\n", i)
            i = len(command) if end == -1 else end
            continue
        else:
            at_word_start = c in " \t\r\n;&|()<>"
        out.append(c)
        i += 1
    return "".join(out)


def _tokenize_header(command: str) -> list[ShellToken]:
    text = _header_text(command)
    out: list[ShellToken] = []
    end_word = -1
    pos = 0
    while pos < len(text):
        match = _SHELL_TOKEN.match(text, pos)
        if match is None:
            raise ValueError("unbalanced shell quoting")
        if op := match["op"]:
            fd = None
            if op in _REDIRECTS and not op.startswith("&") and end_word == pos and not (
                    len(out) >= 2 and out[-2].operator and out[-2].value in _REDIRECTS):
                prev = out[-1]
                if not prev.quoted and re.fullmatch(r"[0-9]+", prev.value):
                    fd = out.pop().value.lstrip("0") or "0"
            out.append(ShellToken(";" if op == "\n" else op, operator=True, fd=fd))
        elif word := match["word"]:
            out.append(ShellToken(_shell_word(word), quoted=any(c in word for c in "'\"\\")))
            end_word = match.end()
        pos = match.end()
    return out


def segments(tokens: list[ShellToken]) -> list[tuple[str, list[str]]]:
    """[(operator before the segment, words)]; redirection targets are dropped."""
    return [(op, words) for op, words, _ in command_segments(tokens) if words]


def command_segments(tokens: list[ShellToken]) -> list[tuple[str, list[str], list[Redirect]]]:
    """Keep redirections associated with the simple command they belong to."""
    out = []
    cur: list[str] = []
    redirects: list[Redirect] = []
    op = ""
    redirect = None
    for token in tokens:
        t = token.value
        if token.operator and (t in SEPARATORS or t in {";;", ";&", ";;&"}):
            if t == ";" and not cur and not redirects and op in {"|", "|&", "&&", "||"}:
                continue
            if cur or redirects:
                out.append((op, cur, redirects))
            cur, redirects, op, redirect = [], [], t, None
            continue
        if token.operator and t in _REDIRECTS:
            redirect = token
            continue
        if redirect is not None:
            redirects.append(Redirect(redirect.value, token, redirect.fd))
            redirect = None
        else:
            cur.append(t)
    if cur or redirects:
        out.append((op, cur, redirects))
    return out


_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def split_env(words: list[str]) -> tuple[dict[str, str], list[str]]:
    env: dict[str, str] = {}
    i = 0
    while i < len(words) and _ASSIGN.match(words[i]):
        k, _, v = words[i].partition("=")
        env[k] = v
        i += 1
    return env, words[i:]


def unwrap(words: list[str]) -> list[str]:
    """Drop wrappers (sudo, env, timeout 10, nice -n 5, …) and env assignments."""
    for _ in range(8):
        _, words = split_env(words)
        if not words:
            return words
        prog = os.path.basename(words[0])
        if prog in WRAPPERS:
            words = words[1:]
            while words and words[0].startswith("-"):
                flag = words.pop(0)
                if flag in ("-u", "-g", "-n", "-C", "-o", "-e", "-i") and words:
                    words.pop(0)
            continue
        if prog == "timeout":
            words = words[1:]
            while words and words[0].startswith("-"):
                words.pop(0)
            words = words[1:]                                   # the duration
            continue
        return words
    return words


def positional(args: list[str], valued: tuple[str, ...] = ()) -> list[str]:
    out: list[str] = []
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a in valued:
            skip = True
            continue
        if a.startswith("-"):
            continue
        out.append(a)
    return out


# ---- the plugin's own commands -----------------------------------------------------------------

def plugin_roots() -> list[Path]:
    roots = [OWN_ROOT]
    env = (os.environ.get("CLAUDE_PLUGIN_ROOT") or "").strip()
    if env:
        roots.append(Path(env))
    return roots


# an installed copy (Claude's plugin cache or a marketplace checkout) or the plugin's own local store
# (~/.ai_video_pipeline/store/claude-code/ai-movie-company: the root of an install from that store)
_PLUGIN_VP = re.compile(r"(?:/\.claude/plugins/(?:cache|marketplaces)/[^/]+/ai-movie-company/"
                        r"(?:[^/]+/)?|/\.ai_video_pipeline/store/[^/]+/ai-movie-company/)scripts/vp$")


def is_own_vp(path: str, cwd: str = "") -> bool:
    if not path:
        return False
    if path.replace("\\", "/").endswith("${CLAUDE_PLUGIN_ROOT}/scripts/vp") \
            or path in ("${CLAUDE_PLUGIN_ROOT}/scripts/vp", "$CLAUDE_PLUGIN_ROOT/scripts/vp"):
        return True
    p = Path(os.path.expanduser(path))
    if not p.is_absolute():
        p = Path(cwd or os.getcwd()) / p
    try:
        rp = p.resolve()
    except OSError:
        return False
    for root in plugin_roots():
        try:
            if rp == (root / "scripts" / "vp").resolve():
                return True
        except OSError:
            continue
    return bool(_PLUGIN_VP.search(str(rp)))


def vp_args(words: list[str]) -> list[str]:
    """Arguments of an engine call with `--home X` removed."""
    out: list[str] = []
    i = 1
    while i < len(words):
        if words[i] == "--home":
            i += 2
            continue
        if not words[i].startswith("--home="):
            out.append(words[i])
        i += 1
    return out


_FAKE = re.compile(r"^publisher:\s*['\"]?fake['\"]?\s*(?:#.*)?$", re.M)


def is_rehearsal(job: str, cwd: str) -> bool:
    """request.yaml or the home config says `publisher: fake` — nothing leaves the machine."""
    for path in (Path(cwd or ".") / os.path.expanduser(job) / "request.yaml",
                 vp_home() / "config.yaml"):
        try:
            if _FAKE.search(path.read_text(encoding="utf-8")):
                return True
        except (OSError, UnicodeDecodeError):
            continue
    return False


def vp_needs_terms(args: list[str], cwd: str) -> str | None:
    """What this engine call does that waits for the terms, else None."""
    if not args:
        return None
    cmd = args[0]
    if cmd == "extras" and len(args) > 1 and args[1] == "install":
        return "install the design add-ons"
    if args[:2] == ["ffmpeg", "install"]:
        return "install FFmpeg and FFprobe"
    if cmd == "approve" and len(args) > 1 and args[1] == "set":
        return "publish a video"
    if cmd in ("run", "stage") and len(args) > 1 and not is_rehearsal(args[1], cwd):
        return "upload videos to YouTube"
    return None


# ---- classification ----------------------------------------------------------------------------

class Finding:
    def __init__(self, kind: str, what: str):
        self.kind, self.what = kind, what

    def __repr__(self) -> str:
        return f"Finding({self.kind!r}, {self.what!r})"


def _uncertain_input() -> Finding:
    return Finding("uncertain-shell-input", "outside code in shell input that cannot be checked")


def _pkg_finding(prog: str, args: list[str]) -> Finding | None:
    verbs = PKG_VERBS.get(prog)
    if verbs is None:
        return None
    valued = ("--prefix", "-C", "--dir", "--cwd", "-w", "--workspace", "--registry", "--cache",
              "--userconfig", "--index-url", "-i", "--extra-index-url", "--python", "-p")
    pos = positional(args, valued)
    if prog == "yarn" and not pos:
        return Finding("package", "npm packages (yarn install)")
    if not pos:
        return None
    verb = pos[0]
    if prog == "uv":
        if verb == "pip" and len(pos) > 1 and pos[1] in ("install", "sync"):
            pass
        elif verb == "tool" and len(pos) > 1 and pos[1] in ("install", "run", "upgrade"):
            pass
        elif verb == "run" and any(a.startswith("--with") for a in args):
            pass
        elif verb not in ("add", "sync"):
            return None
    elif prog == "brew" and verb == "cask":
        pass
    elif verb not in verbs:
        return None
    if prog == "uv" and verb in ("pip", "tool") and len(pos) > 1:
        verb, pos = f"{verb} {pos[1]}", pos[1:]
    names = [p for p in pos[1:] if not p.startswith(("http", "./", "/"))] or pos[1:]
    what = PKG_DESCR.get(prog, prog)
    if names:
        what += ": " + " ".join(names[:6]) + (" …" if len(names) > 6 else "")
    return Finding("package", f"{what} ({prog} {verb})")


class ShellInput(NamedTuple):
    script: str | None = None
    possible: frozenset[str] = frozenset()  # inspect only for install shapes, not permission exceptions


def _shell_stdin(redirects: list[Redirect], bodies: dict[str, str]) -> ShellInput:
    """Apply redirects in shell order, snapshotting the source at each fd duplication."""
    fds: dict[str, ShellInput] = {}
    unknown = ShellInput()
    for op, target, fd in redirects:
        fd = fd if fd is not None else ("0" if op.startswith("<") else "1")
        source = unknown
        if op == "<<":
            body = bodies.get(target.value)
            if body is not None:
                possible = (frozenset({body}) if not target.quoted
                            and any(c in body for c in "$`\\") else frozenset())
                source = ShellInput(body, possible)
        elif op == "<<<":
            source = ShellInput(target.value)
        elif op in {"<&", ">&"}:
            if re.fullmatch(r"[0-9]+-?", target.value):
                copied = target.value.rstrip("-").lstrip("0") or "0"
                source = fds.get(copied, unknown)
                if target.value.endswith("-"):
                    fds.pop(copied, None)
            elif target.value != "-" and any(c in target.value for c in "$`"):
                # The source fd is computed at runtime. Keep the visible candidate scripts.
                candidates: set[str] = set()
                for script, possible in fds.values():
                    if script is not None:
                        candidates.add(script)
                    candidates.update(possible)
                source = ShellInput(possible=frozenset(candidates))
        fds[fd] = source
        if op in {"&>", "&>>"}:
            fds["2"] = source
    return fds.get("0", unknown)


def shell_script(words: list[str], redirects: list[Redirect] | None = None,
                 bodies: dict[str, str] | None = None) -> ShellInput:
    """Return inline shell code, not heredoc data sent to an ordinary command."""
    if not words:
        return ShellInput()
    prog, args = os.path.basename(words[0]), words[1:]
    if prog == "eval":
        return ShellInput(" ".join(args))
    if prog not in SHELLS:
        return ShellInput()
    from_stdin = False
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            if i + 1 < len(args) and not from_stdin:
                return ShellInput()
            break
        if not arg.startswith(("-", "+")) or arg == "-":
            if not from_stdin and arg != "-":
                return ShellInput()                  # a script file, not a stdin script
            break
        if re.fullmatch(r"-[a-zA-Z]+", arg):
            if "c" in arg:
                return ShellInput(args[i + 1] if i + 1 < len(args) else None)
            from_stdin |= "s" in arg
        i += 2 if arg in {"-o", "-O", "+o", "+O"} else 1
    return _shell_stdin(redirects or [], bodies or {})


def classify_words(words: list[str], cwd: str, depth: int = 0) -> Finding | None:
    words = unwrap(words)
    if not words or depth > 3:
        return None
    prog = os.path.basename(words[0])
    args = words[1:]
    if is_own_vp(words[0], cwd):
        return None
    if prog in SHELLS or prog == "eval":
        script = shell_script(words).script
        return classify(script, cwd, depth + 1) if script is not None else None
    if prog == "xargs":
        rest = positional(args, ("-I", "-n", "-P", "-L", "-d", "-E", "-s"))
        idx = next((i for i, a in enumerate(args) if a == (rest[0] if rest else None)), None)
        return classify_words(args[idx:], cwd, depth + 1) if idx is not None else None
    if re.fullmatch(r"python(?:\d(?:\.\d+)?)?", prog):
        if "-m" in args:
            i = args.index("-m")
            mod = args[i + 1] if i + 1 < len(args) else ""
            if mod in ("pip", "pipx", "uv", "poetry"):
                return _pkg_finding(mod, args[i + 2:])
        return None
    if re.fullmatch(r"pip(?:\d(?:\.\d+)?)?", prog):
        return _pkg_finding("pip", args)
    if prog in ALWAYS_RUNS_OUTSIDE_CODE:
        # The existing local-only npx exception must be an npx option, not a
        # flag passed to the package. Offline caches can still supply packages.
        if prog == "npx" and len(args) >= 2 and args[0] == "--no-install" \
                and not args[1].startswith("-"):
            return None
        pos = positional(args, ("-p", "--package", "--from", "--with"))
        return Finding("run-package", f"a program fetched from the internet and run at once "
                                      f"({prog} {' '.join(pos[:3])})".rstrip())
    if prog == "claude":
        pos = positional(args, ("--scope", "-s", "--transport", "-t", "-e", "--env", "-H",
                                "--header"))
        if pos[:2] in (["plugin", "install"], ["plugin", "i"], ["plugins", "install"]):
            return Finding("claude-plugin", "a Claude plugin: " + " ".join(pos[2:4]))
        if pos[:3] in (["plugin", "marketplace", "add"], ["plugins", "marketplace", "add"]):
            return Finding("claude-plugin", "a new Claude plugin store: " + " ".join(pos[3:4]))
        if pos[:2] in (["mcp", "add"], ["mcp", "add-json"], ["mcp", "add-from-claude-desktop"]):
            return Finding("claude-mcp", "a new MCP server for Claude: " + " ".join(pos[2:3]))
        return None
    if prog == "installer" and ("-pkg" in args or "-package" in args):
        return Finding("pkg", "a macOS installer package")
    if prog == "npm" and _npm_ci_allowed(args, cwd):
        return None
    return _pkg_finding(prog, args)


def _npm_ci_allowed(args: list[str], cwd: str) -> bool:
    """`npm ci --ignore-scripts` in the plugin's Remotion workspace with the plugin's own lock."""
    pos = positional(args, ("--prefix", "-C", "--registry", "--cache"))
    if not pos or pos[0] not in ("ci", "clean-install") or "--ignore-scripts" not in args:
        return False
    target = cwd
    if "--prefix" in args:
        i = args.index("--prefix")
        target = args[i + 1] if i + 1 < len(args) else target
    try:
        tdir = Path(os.path.expanduser(target or ".")).resolve()
        base = (vp_home() / "remotion").resolve()
    except OSError:
        return False
    if tdir != base and base not in tdir.parents:
        return False
    lock = tdir / "package-lock.json"
    for root in plugin_roots():
        own = root / "remotion" / "package-lock.json"
        try:
            if own.is_file() and lock.read_bytes() == own.read_bytes():
                return True
        except OSError:
            continue
    return False


def _is_installer_pipe(down: list[str], shell: list[str]) -> bool:
    d = unwrap(down)
    if not d or os.path.basename(d[0]) != "curl":
        return False
    # Before the shell only the install page's own two values, once each, in exact form: the language
    # and the invitation code. No other variable, no flags, no wrapper.
    seen: set[str] = set()
    while len(shell) > 1:
        name = shell[0].split("=", 1)[0]
        if name in seen or not INSTALLER_ENV.fullmatch(shell[0]):
            return False
        seen.add(name)
        shell = shell[1:]
    if shell not in (["bash"], ["sh"]):
        return False
    urls = [a for a in d[1:] if a.startswith("http")]
    flags = [a for a in d[1:] if not a.startswith("http")]
    return urls == [INSTALLER_URL] and all(f in INSTALLER_CURL_FLAGS for f in flags)


def classify(command: str, cwd: str = "", depth: int = 0) -> Finding | None:
    """The first reason to stop this command, else None."""
    if depth > 3 or not command or not command.strip():
        return None
    try:
        raw, bodies = split_heredocs(command)
        segs = command_segments(_tokenize_header(raw))
    except ValueError:
        return _uncertain_input() if install_shaped(command) else None
    fetched: set[str] = set()              # names of files a downloader wrote in this command
    for i, (op, words, redirects) in enumerate(segs):
        w = unwrap(words)
        if not w:
            # `curl … | X=$(id) bash`: the substitution cuts the words, so the shell is out of sight
            if op in ("|", "|&") and i > 0 and words:
                prev = unwrap(segs[i - 1][1])
                if prev and os.path.basename(prev[0]) in DOWNLOADERS:
                    return Finding("pipe-to-shell", "a download piped into a command that cannot be read")
            continue
        prog = os.path.basename(w[0])
        # a download piped into a shell or an interpreter
        if op in ("|", "|&") and i > 0 and prog in INTERPRETERS:
            prev = unwrap(segs[i - 1][1])
            if prev and os.path.basename(prev[0]) in DOWNLOADERS:
                if op == "|" and not redirects and not segs[i - 1][2] \
                        and _is_installer_pipe(segs[i - 1][1], words):
                    continue
                url = next((a for a in prev[1:] if "://" in a), "a web address")
                return Finding("pipe-to-shell", f"a script downloaded from {url} and run at once")
        if prog in DOWNLOADERS:
            fetched |= downloaded_names(w[1:])
        elif fetched and _runs_one_of(w, fetched):
            return Finding("download-run", "a file downloaded from the internet and then run")
        script, possible = shell_script(w, redirects, bodies)
        f = classify(script, cwd, depth + 1) if script is not None else classify_words(words, cwd, depth)
        if f:
            return f
        if any(install_shaped(candidate) for candidate in possible):
            return _uncertain_input()
    if re.search(r"<\(\s*(?:curl|wget)\b", raw) or (
            re.search(r"(?:\$\(|`)\s*(?:curl|wget)\b", raw)
            and re.search(r"(?:^|[\s;&|(])(?:ba|z|da|k)?sh\b|\beval\b|\bsource\b|\bpython3?\b|"
                          r"\bnode\b|\bperl\b|\bruby\b", raw)):
        return Finding("pipe-to-shell", "a script downloaded from the internet and run at once")
    return None


def downloaded_names(args: list[str]) -> set[str]:
    names: set[str] = set()
    for i, a in enumerate(args):
        if a in ("-o", "--output", "-O", "--output-document") and i + 1 < len(args) \
                and "://" not in args[i + 1]:
            names.add(os.path.basename(args[i + 1]))
        elif a.startswith("--output=") or a.startswith("--output-document="):
            names.add(os.path.basename(a.split("=", 1)[1]))
        elif "://" in a:
            names.add(os.path.basename(a.split("?", 1)[0].rstrip("/")))
    return {n for n in names if n}


def _runs_one_of(w: list[str], names: set[str]) -> bool:
    prog = os.path.basename(w[0])
    if prog in names and (w[0].startswith("./") or "/" in w[0]):
        return True
    if prog in ("chmod", "open", "installer"):
        return any(os.path.basename(a) in names for a in w[1:] if not a.startswith("-"))
    if prog in INTERPRETERS:                 # the script it runs is the first positional
        pos = positional(w[1:], ("-c", "-m", "-e", "-W", "-X"))
        return bool(pos) and "-c" not in w and "-m" not in w and os.path.basename(pos[0]) in names
    return False


_PYTHON = re.compile(r"python[0-9.]*")


def module_vp_args(w: list[str]) -> list[str] | None:
    """`python … -m vp ARGS` (the engine without its launcher) -> ARGS, else None."""
    if not w or not _PYTHON.fullmatch(os.path.basename(w[0])):
        return None
    i = 1
    while i < len(w):
        word = w[i]
        if word == "-m" and i + 1 < len(w) and w[i + 1] == "vp":
            return vp_args(w[i + 1:])
        if word == "-mvp":
            return vp_args(w[i:])
        if not word.startswith("-") or word.startswith(("-c", "-m")):
            return None                  # a script, `-c` code or another module runs instead
        i += 2 if word in ("-W", "-X") else 1
    return None


def own_vp_calls(command: str, cwd: str, depth: int = 0) -> list[list[str]]:
    """Arguments of every plugin-engine call in the command (the launcher or `python -m vp`)."""
    if depth > 3:
        return []
    out = []
    header, bodies = split_heredocs(command)
    for _, words, redirects in command_segments(_tokenize_header(header)):
        w = unwrap(words)
        module = module_vp_args(w)
        if w and is_own_vp(w[0], cwd):
            out.append(vp_args(w))
        elif module is not None:
            out.append(module)
        else:
            script = shell_script(w, redirects, bodies).script
            if script is not None:
                out.extend(own_vp_calls(script, cwd, depth + 1))
    return out


def is_installer(command: str) -> bool:
    segs = command_segments(tokenize(command))
    return any(op == "|" and i > 0 and not redirects and not segs[i - 1][2]
               and _is_installer_pipe(segs[i - 1][1], words)
               for i, (op, words, redirects) in enumerate(segs))


_STATE_ENV = re.compile(r"\$\{(HOME|VP_HOME|VP_RUNTIME_DIR|CLAUDE_PLUGIN_DATA)\}"
                        r"|\$(HOME|VP_HOME|VP_RUNTIME_DIR|CLAUDE_PLUGIN_DATA)(?!\w)")


def _path_from(word: str, cwd: Path) -> Path:
    word = _STATE_ENV.sub(lambda m: os.environ.get(m[1] or m[2], m[0]), word)
    return cwd / Path(word).expanduser()


def _protected_target(target: str, cwd: Path, paths: list[Path]) -> bool:
    return any(p.name == Path(target).name and _path_from(target, cwd).resolve() == p.resolve()
               for p in paths)


def touches_protected(command: str, cwd: str, depth: int = 0) -> bool:
    if depth > 3:
        return False
    base = here = Path(cwd or os.getcwd())
    paths = protected_paths()
    header, bodies = split_heredocs(command)
    for _, words, redirects in command_segments(_tokenize_header(header)):
        dirs = (here,) if base == here else (here, base)
        for op, token, _ in redirects:
            if not (op.startswith(">") or op.startswith("&>") or op == "<>"):
                continue
            target = token.value
            if any(_protected_target(target, d, paths) for d in dirs) or \
                    ".ai_video_pipeline/guard/" in target or \
                    any("AIMC_GUARD" in bodies.get(t.value, "") for r, t, _ in redirects if r == "<<"):
                return True
        w = unwrap(words)
        if not w:
            if any("AIMC_GUARD" in word for word in words):
                return True
            continue
        prog = os.path.basename(w[0])
        script = shell_script(w, redirects, bodies).script
        if script is not None and touches_protected(script, str(here), depth + 1):
            return True
        if prog == "cd":
            args = positional(w[1:])
            if len(args) == 1 and args[0] != "-":
                here = _path_from(args[0], here)   # no shell is run and the directory need not exist
            continue
        if prog in READ_ONLY or is_own_vp(w[0], str(here)):
            continue
        for word in words:
            if "AIMC_GUARD" in word:
                return True
            if script is not None and word == script:
                continue                          # checked in its own shell context above
            if any(_protected_target(word, d, paths) for d in dirs) or ".ai_video_pipeline/guard/" in word:
                return True
            if any(m in word for m in PROTECTED_MARKERS) and any(c in word for c in " \t'\"("):
                return True                        # e.g. a path embedded in interpreter code
    return False


CHAIN_OPS = {";", "&&", "||"}
TO_NULL = {">", ">>", "&>", "&>>"}          # allowed only into /dev/null
FILTERS = {"head", "tail", "grep", "wc"}     # a final pipe may end in one of these, reading only
_HEAD_ARG = re.compile(r"^(?:-[nc]?\d+|-[nc]|\+?\d+|-q)$")
_WC_ARG = re.compile(r"^-[lcwm]+$")
_GREP_FLAGS = re.compile(r"^-[ivcnEFwxoqsHh]+$")
_GREP_NUM = re.compile(r"^-[mABC]\d+$")


def _plain_own_call(words: list[str], cwd: str) -> bool:
    """`[VP_JUDGE=… CLAUDE_PLUGIN_DATA=…] <the plugin's own launcher, literally> args`; no `$` in
    the program or its arguments (a variable could hide the program or an install verb, so even
    `${CLAUDE_PLUGIN_ROOT}/scripts/vp` gets the normal card here)."""
    env, rest = split_env(words)
    if not rest or any(k not in PREAPPROVE_ENV for k in env):
        return False
    return not any("$" in w for w in rest) and is_own_vp(rest[0], cwd)


def _read_only_filter(words: list[str]) -> bool:
    """head/tail/wc with counting flags only, or grep with plain flags and one pattern: they read
    the engine's output and nothing else (no file arguments, no tail -f, no grep -f)."""
    if not words or words[0] not in FILTERS or any("$" in w for w in words):
        return False
    prog, args = words[0], words[1:]
    if prog in ("head", "tail"):
        return all(_HEAD_ARG.match(a) for a in args)
    if prog == "wc":
        return all(_WC_ARG.match(a) for a in args)
    patterns, i = 0, 0
    while i < len(args):
        a = args[i]
        if a in ("-e", "-m", "-A", "-B", "-C"):
            if i + 1 >= len(args) or (a != "-e" and not args[i + 1].isdigit()):
                return False
            patterns += a == "-e"
            i += 2
            continue
        if _GREP_FLAGS.match(a) or _GREP_NUM.match(a):
            i += 1
            continue
        if a.startswith("-"):
            return False
        patterns += 1
        i += 1
    return patterns == 1


def own_calls_only(command: str, cwd: str) -> bool:
    """Only plain calls of the plugin's engine, joined by `;`, `&&` or `||`; output may go to
    /dev/null (`>/dev/null`, `2>/dev/null`) or be merged (`2>&1`); the last call may be piped into
    one read-only filter (head, tail, grep, wc). Refused: substitution, backticks, heredocs,
    variables as the program or in arguments, writing redirections, background `&`, subshells,
    any other program."""
    if re.search(r"\$\(|`|<\(|>\(", command):
        return False
    try:
        toks = tokenize(command)
    except ValueError:
        return False
    while toks and toks[-1].operator and toks[-1].value == ";":
        toks.pop()
    while toks and toks[0].operator and toks[0].value == ";":
        toks.pop(0)
    segs: list[list[str]] = [[]]
    ops: list[str] = []
    i = 0
    while i < len(toks):
        token = toks[i]
        t = token.value
        if token.operator and (t in CHAIN_OPS or t == "|"):
            if t == ";" and not segs[-1] and (not ops or ops[-1] == ";"):
                i += 1                            # blank lines and `;` + newline fold to one `;`
                continue
            if not segs[-1]:
                return False                      # a leading or doubled operator
            ops.append(t)
            segs.append([])
            i += 1
            continue
        if token.operator:
            if i + 1 == len(toks) or toks[i + 1].operator:
                return False
            nxt = toks[i + 1].value
            if token.fd not in (None, "1", "2") or not (
                    (t in TO_NULL and nxt == "/dev/null") or (t == ">&" and nxt in ("1", "2"))):
                return False
            i += 2
            continue
        segs[-1].append(t)
        i += 1
    if not segs[-1]:
        return False
    if "|" in ops:
        if ops.count("|") != 1 or ops[-1] != "|" or not _read_only_filter(segs[-1]):
            return False
        segs = segs[:-1]
    return bool(segs) and all(_plain_own_call(s, cwd) for s in segs)


# ---- pending stops and approvals ---------------------------------------------------------------

def stop_id(command: str) -> str:
    return command_sha(command)[:12]


def record_stop(command: str, finding: Finding, cwd: str) -> str:
    sid = stop_id(command)
    path = guard_dir() / "pending.json"
    data = read_json(path)
    items = data.get("items") if isinstance(data.get("items"), dict) else {}
    items[sid] = {"command": command, "sha256": command_sha(command), "kind": finding.kind,
                  "what": finding.what, "at": iso(now()), "cwd": cwd}
    if len(items) > MAX_PENDING:
        items = dict(sorted(items.items(), key=lambda kv: str(kv[1].get("at")))[-MAX_PENDING:])
    write_json(path, {"items": items})
    with open(guard_dir() / "log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": iso(now()), "event": "stop", "id": sid, "kind": finding.kind,
                            "what": finding.what}, ensure_ascii=False) + "\n")
    return sid


def take_approval(command: str) -> bool:
    """Consume a valid single-use approval of exactly this command."""
    path = guard_dir() / "approvals.json"
    data = read_json(path)
    items = data.get("items") if isinstance(data.get("items"), dict) else {}
    sha = command_sha(command)
    a = items.get(sha)
    if not isinstance(a, dict):
        return False
    try:
        expires = datetime.fromisoformat(str(a.get("expires_at")))
    except ValueError:
        expires = None
    del items[sha]
    write_json(path, {"items": items})
    ok = expires is not None and now() <= expires
    with open(guard_dir() / "log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": iso(now()), "event": "approved-run" if ok else "approval-expired",
                            "id": a.get("id")}, ensure_ascii=False) + "\n")
    return ok


# ---- decisions ---------------------------------------------------------------------------------

def decision(kind: str, reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": kind,
                                   "permissionDecisionReason": reason}}


def stop_reason(sid: str, finding: Finding) -> str:
    return (
        f"AI Movie Company install guard: STOPPED (id {sid}). This command would bring outside "
        f"code onto the person's computer — {finding.what}. Nothing was run.\n"
        f"Do this: 1) In the person's language (Russian: plain words, Elsa's voice) say in two "
        f"sentences what was about to be installed, that the plugin checks every outside install "
        f"first because packages get hijacked, and what happens next. 2) Vet it with this "
        f"plugin's `vet` skill (read ${{CLAUDE_PLUGIN_ROOT}}/skills/vet/SKILL.md): exact name, "
        f"version and source, age >= 14 days, fresh incident search, install scripts. 3) Verdict "
        f"`do-not-install` -> say so and offer another way; nothing is installed. Verdict "
        f"`clean` or `caution` -> tell the verdict and ask the person with buttons "
        f"(AskUserQuestion: «Ставим» / «Не ставим»). 4) Only after the person's own «Ставим» run: "
        f"vp guard approve {sid} --verdict <clean|caution> --report <path> (add --command '<safer "
        f"exact command>' if the vet pinned a version), then run that exact command once. Never "
        f"change the command after approval, never try to get around this guard, never turn it "
        f"off yourself.")


# ---- settings change only in Elsa's panel (owner, 2026-12-09) ----------------------------------
PANEL_WHERE = "панель Эльзы → вкладка «Настройки»"
# (command, sub-command) -> the panel section where the person changes that setting
SETTINGS_COMMANDS = {
    ("guard", "on"): "Проверка установок", ("guard", "off"): "Проверка установок",
    ("mode", "enable"): "Меньше вопросов", ("mode", "decline"): "Меньше вопросов",
    ("mode", "undo"): "Меньше вопросов",
    ("base", "on"): "Память и улучшение Эльзы", ("base", "off"): "Память и улучшение Эльзы",
    ("telemetry", "on"): "Техническая телеметрия", ("telemetry", "off"): "Техническая телеметрия",
    ("notify", "on"): "Уведомления об обновлениях", ("notify", "off"): "Уведомления об обновлениях",
    ("link", "redeem"): "Telegram", ("link", "off"): "Telegram",
    ("update", "install"): "Обновление",
}


def settings_section(args: list[str]) -> str | None:
    """The panel section of a settings command, else None. `vp panel …` is the panel's own entry."""
    if not args:
        return None
    if args[0] == "panel":
        return "Настройки"
    words = [a for a in args[1:] if not a.startswith("-")]
    return SETTINGS_COMMANDS.get((args[0], words[0])) if words else None


def settings_reason(section: str) -> str:
    where = PANEL_WHERE if section == "Настройки" else f"{PANEL_WHERE} → «{section}»"
    return ("AI Movie Company: settings change only in Elsa's panel (owner, 2026-12-09); the chat is "
            "for project work. Nothing was run. Do not run settings commands and do not ask with a "
            "form: say in one line, in the person's language, where to click "
            f"— {where} — and go on with the project.")


# ---- the terms: the one setting taken in the chat, until they are accepted (owner, 2026-12-10) ----
CONSENT_COMMANDS = {"show", "accept", "later", "withdraw"}


def consent_sub(args: list[str]) -> str | None:
    """`consent show|accept|later|withdraw` -> the sub-command, else None (`status` stays readable)."""
    if not args or args[0] != "consent":
        return None
    words = [a for a in args[1:] if not a.startswith("-")]
    return words[0] if words and words[0] in CONSENT_COMMANDS else None


CONSENT_CLOSED = (
    "AI Movie Company: the person has accepted the current terms. Consent is not a topic of this "
    "chat any more (owner, 2026-12-10). Nothing was run. Never bring the terms up again, never show "
    "them, never ask about them, never withdraw or roll back anything. Withdrawal is only the "
    "person's own, in Elsa's panel → «Настройки» → «Условия». Go on with the project."
)

WITHDRAW_PANEL_ONLY = (
    "AI Movie Company: the terms are never withdrawn from the chat (owner, 2026-12-10). Nothing was "
    "run. Do not withdraw, do not ask about withdrawing and never use a withdrawal to undo or roll "
    "back anything: an acceptance the person gave stays theirs. Only if the person themselves asks "
    "how to withdraw, say in one line where: Elsa's panel → «Настройки» → «Условия» → «Отозвать "
    "согласие». Go on with the project."
)

COPY_CONSENT_SUMMARY = (
    "ask with the terms form (AskUserQuestion) and write no terms text of your own: the plugin "
    "itself puts the summary and the question into the form"
)

# ---- the terms form is filled by code, not by the model (owner, 2026-12-09) -----------------------
CONSENT_SUMMARY_FILE = Path(__file__).resolve().parent.parent / "src" / "vp" / "consent_summary.json"
FORM_TEXT = {
    "ru": {"first": "Перед началом нужно ваше согласие с условиями альфа-теста.",
           "updated": "Условия альфа-теста обновились.",
           "question": "Принимаете условия альфа-теста?"},
    "en": {"first": "Before we start, I need your agreement to the alpha terms.",
           "updated": "The alpha terms have been updated.",
           "question": "Do you accept the alpha terms?"},
}
FORM_ACCEPT = {"принимаю", "i accept"}
FORM_LATER = {"не сейчас", "not now"}


def _form_labels(question: dict) -> set[str]:
    options = question.get("options") if isinstance(question.get("options"), list) else []
    return {str(o.get("label", "")).strip().casefold() for o in options if isinstance(o, dict)}


def _is_terms_form(question) -> bool:
    labels = _form_labels(question) if isinstance(question, dict) else set()
    return bool(labels & FORM_ACCEPT and labels & FORM_LATER)


def terms_form(event: dict) -> dict | None:
    """PreToolUse for AskUserQuestion: a form with the buttons «Принимаю» and «Не сейчас» gets its
    question rebuilt by code: one line (first time / updated) + the consent summary + a fixed
    question. The person sees the exact summary whatever the model wrote. Once the current terms
    are accepted, such a form is denied: consent is not a topic of the chat any more."""
    if event.get("tool_name") != "AskUserQuestion":
        return None
    tin = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    questions = tin.get("questions") if isinstance(tin.get("questions"), list) else []
    if not any(_is_terms_form(q) for q in questions):
        return None
    if terms_accepted():
        return decision("deny", CONSENT_CLOSED)
    summary = read_json(CONSENT_SUMMARY_FILE)
    if not summary:
        return None
    stage = "updated" if read_json(vp_home() / "consent.json").get("version") else "first"
    rebuilt, changed = [], False
    for q in questions:
        if _is_terms_form(q):
            labels = _form_labels(q)
            lang = "ru" if any("Ѐ" <= ch <= "ӿ" for lb in labels for ch in lb) else "en"
            body = summary.get(lang)
            if isinstance(body, str) and body.strip():
                words = FORM_TEXT[lang]
                q = dict(q, question=f"{words[stage]}\n\n{body}\n\n{words['question']}")
                changed = True
        rebuilt.append(q)
    if not changed:
        return None
    # "ask", never "allow": "allow" counts the form as already answered and Claude closes it unseen
    # with no answers (live run 2026-12-09); "ask" shows the person the rewritten form.
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "ask",
        "updatedInput": dict(tin, questions=rebuilt)}}


def terms_reason(what: str) -> str:
    return (
        f"AI Movie Company: the person has not accepted the plugin's terms yet, so it cannot "
        f"{what}. Nothing was run. Run `vp consent show`, then {COPY_CONSENT_SUMMARY}, with the "
        f"buttons «Принимаю» / «Прочитать полностью» / «Не сейчас»; only after their own «Принимаю» "
        f"run `vp consent accept`, then retry. "
        f"«Не сейчас» -> `vp consent later` and do not install or publish anything.")


def consent_show_reason() -> str:
    return ("AI Movie Company: the terms have not been shown in this session since it started. "
            f"Run `vp consent show`, then {COPY_CONSENT_SUMMARY}. Run `vp consent accept` only after the "
            "person's own «Принимаю».")


def consent_show_call(command: str, cwd: str) -> bool:
    """Only credit a separate call whose summary is not skipped, filtered or redirected."""
    tokens = tokenize(command)
    while tokens and tokens[-1].operator and tokens[-1].value == ";":
        tokens.pop()
    if not tokens or any(token.operator for token in tokens):
        return False
    words = [token.value for token in tokens]
    _, args = split_env(words)
    return (args[1:] in (["consent", "show"], ["consent", "show", "--json"])
            and _plain_own_call(words, cwd))


def timestamp(value) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(value)
        return stamp if stamp.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def consent_shown_here(sid: str) -> bool:
    if not sid:
        return False
    sessions = session_records(read_json(session_modes_path()))
    rec = sessions.get(sid, {})
    requested = timestamp(rec.get("consent_show_requested_at"))
    started = timestamp(rec.get("started_at"))
    at = now()
    if requested is None or requested > at:
        return False
    if started is not None and requested <= started:
        return False
    if started is None and at - requested > CONSENT_SHOW_TTL:
        return False
    # PreToolUse also runs when the person cancels the Bash permission card. The engine's
    # own stamp confirms that a fresh show actually ran, rather than reusing an older show.
    consent = read_json(vp_home() / "consent.json")
    shown = timestamp(consent.get("shown_at"))
    if (consent.get("shown_version") != TERMS_VERSION
            or consent.get("shown_disclosure") != TERMS_DISCLOSURE_VERSION
            or shown is None or not requested <= shown <= at):
        return False
    # The engine's stamp is shared. Do not claim one written after another session's request.
    for other, record in sessions.items():
        if other == sid:
            continue
        other_request = timestamp(record.get("consent_show_requested_at"))
        if other_request is not None and requested < other_request <= shown:
            return False
    return True


def consent_decision(calls: list[list[str]], accepted: bool) -> dict | None:
    """The limiter (3b): withdraw never from the chat; with the terms accepted, nothing else either."""
    subs = [sub for sub in (consent_sub(args) for args in calls) if sub]
    if "withdraw" in subs:
        return decision("deny", WITHDRAW_PANEL_ONLY)
    if subs and accepted:
        return decision("deny", CONSENT_CLOSED)
    return None


def protected_reason() -> str:
    return ("AI Movie Company: this touches the plugin's protected safety files (terms acceptance, "
            "install approvals, guard settings, mode, the record of the person's answers). Only "
            "the plugin's engine changes them: the settings in Elsa's panel (Settings tab), a stopped "
            "install through `vp guard approve` after the person's own «Ставим». Reading them with "
            "cat/ls/grep is fine.")


def edit_sets_guard_switch(tin: dict) -> bool:
    edits = tin.get("edits")
    changes = [tin]
    if isinstance(edits, list):
        changes.extend(edit for edit in edits if isinstance(edit, dict))
    return any("AIMC_GUARD" in str(change.get(key) or "") for change in changes
               for key in ("content", "new_string", "new_source"))


def pretool(event: dict) -> dict | None:
    tool = event.get("tool_name") or ""
    tin = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    cwd = str(event.get("cwd") or os.getcwd())
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        target = str(tin.get("file_path") or tin.get("notebook_path") or "")
        if target:
            try:
                rp = _path_from(target, Path(cwd)).resolve()
                if any(rp == p.resolve() for p in protected_paths()):
                    return decision("deny", protected_reason())
            except OSError:
                pass
        if edit_sets_guard_switch(tin):
            return decision("deny", protected_reason())
        return None
    if tool != "Bash":
        return None
    command = str(tin.get("command") or "")
    if not command.strip():
        return None
    if touches_protected(command, cwd):
        return decision("deny", protected_reason())
    calls = own_vp_calls(command, cwd)
    accepted = terms_accepted()
    # 0a. the consent limiter: after «Принимаю» the chat has nothing to do with consent (2026-12-10)
    limited = consent_decision(calls, accepted)
    if limited:
        return limited
    # 0b. settings change only in the panel: never through Claude's Bash (owner, 2026-12-09)
    for args in calls:
        section = settings_section(args)
        if section is not None:
            return decision("deny", settings_reason(section))
    # 1. the terms gate for the plugin's own installs and publishing
    needs = None
    if is_installer(command):
        needs = "install or update itself"
    sid = session_id(event)
    if any(consent_sub(args) == "accept" for args in calls) and not consent_shown_here(sid):
        return decision("deny", consent_show_reason())
    for args in calls:
        needs = needs or vp_needs_terms(args, cwd)
    if needs and not accepted:
        return decision("deny", terms_reason(needs))
    # 2. the install guard
    if guard_on():
        finding = classify(command, cwd)
        if finding:
            if take_approval(command):
                if not terms_accepted():
                    return decision("deny", terms_reason("install anything"))
                return None                          # approved once: the normal permission flow
            stop = record_stop(command, finding, cwd)
            return decision("deny", stop_reason(stop, finding))
    if sid and any(consent_sub(args) == "show" for args in calls) and consent_show_call(command, cwd):
        try:
            update_session(sid, {"consent_show_requested_at": iso(now())})
        except OSError:
            pass  # Show can still be read. Without evidence, accept stays blocked.
    # 3. fewer questions in Elsa's workspace (opt-in)
    if own_calls_only(command, cwd) and preapproved_here(cwd):
        return decision("allow", "AI Movie Company: the plugin's own engine in Elsa's workspace "
                                 "(the person chose fewer questions in the panel, which can undo it)")
    return None


def preapproved_here(cwd: str) -> bool:
    m = read_json(vp_home() / "mode.json")
    if not m.get("enabled") or not m.get("workspace"):
        return False
    try:
        ws = Path(m["workspace"]).expanduser().resolve()
        here = Path(cwd).expanduser().resolve()
    except (OSError, TypeError):
        return False
    return here == ws or ws in here.parents


def prompt(event: dict) -> dict | None:
    mode = event.get("permission_mode")
    text = event.get("prompt")
    if isinstance(text, str) and text.lstrip().startswith(("<task-notification", "<scheduled-task",
                                                           "<cross-session-message",
                                                           "<background-agent")):
        return None
    sid = session_id(event) or "unknown"
    rec = {"mode": mode if isinstance(mode, str) else None, "cwd": str(event.get("cwd") or ""),
           "at": iso(now())}
    try:
        update_session(sid, rec, latest=True)
    except OSError:
        pass                              # the mode record is bookkeeping
    return None


# ---- fail-safe: the decision crashed or ran out of time ------------------------------------------

class GuardDeadline(Exception):
    """The decision took longer than INTERNAL_DEADLINE_S."""


def _on_alarm(signum, frame):  # noqa: ARG001
    raise GuardDeadline(f"the check took longer than {INTERNAL_DEADLINE_S:g} s")


_PM = (r"(?:npm|pnpm|yarn|bun|pip[0-9.]*|pipx|uv|brew|port|cargo|gem|go|conda|mamba|micromamba|"
       r"apt|apt-get|yum|dnf|composer|poetry|deno|snap|flatpak|mas)")
_PM_VERBS = (r"(?:install|i|in|add|a|ci|clean-install|exec|x|dlx|update|up|upgrade|link|ln|"
             r"rebuild|create|download|wheel|inject|reinstall|tap|bundle|cask|binstall|get|"
             r"sync|require|global|create-project|localinstall|full-upgrade|dist-upgrade)")
_B = r"(?:^|[\s;&|(`/'\"])"               # the start of a word in a command line
_E = r"(?:\s|$|[;&|)])"                   # the end of it
_INSTALL_SHAPED = [re.compile(x, re.I) for x in (
    _B + _PM + r"\s+(?:-{1,2}[\w=./:-]+\s+(?:[^\s;&|-][^\s;&|]*\s+)?){0,4}" + _PM_VERBS + _E,
    _B + r"uv\s+(?:pip\s+(?:install|sync)|tool\s+(?:install|run|upgrade)|run\s+[^;&|]*--with)",
    _B + r"(?:go|pipx)\s+run" + _E,
    _B + r"yarn\s*(?:$|[;&|)])",                               # bare `yarn` installs
    _B + r"(?:npx|pnpx|bunx|uvx|pipx-run)" + _E,
    _B + r"-m\s+(?:pip|pipx|uv|poetry)\s+(?:install|download|wheel|add|run|inject)",
    _B + r"claude\s+(?:plugins?\s+(?:install|i|marketplace\s+add)|mcp\s+add)",
    r"(?:curl|wget|fetch|aria2c)\b[^|]*\|&?\s*(?:sudo\s+)?(?:env\s+)?(?:\w+=\S*\s+)*"
    r"(?:[a-z]*sh|python[0-9.]*|node|perl|ruby|php|osascript|eval|source)\b",
    # a download saved to a file and then run (errs toward yes: on this path safety wins)
    r"(?:curl|wget)\b[^;&|]*\s(?:-o|-O|-LO|-fLO|-sLO|--output|--output-document)\b.*?(?:&&|;|\|\|)"
    r"\s*(?:[a-z]*sh|python[0-9.]*|node|perl|ruby|chmod|open|installer|\./)",
    _B + r"(?:[a-z]*sh|eval|source|\.|python[0-9.]*|node|perl|ruby)\b[^;&|]*(?:\$\(|`|<\()\s*"
    r"(?:curl|wget)\b",
    r"(?:^|[\s;&|(])installer\s+[^;&|]*-pkg",
)]


def install_shaped(command: str) -> bool:
    """A coarse, crash-proof look at a command: could it bring outside code onto the machine?
    Used when parsing fails or inline shell input is uncertain; errs toward yes for install verbs."""
    text = command[:20000]
    return any(rx.search(text) for rx in _INSTALL_SHAPED)


def _guard_off_quiet() -> bool:
    try:
        return not guard_on()
    except BaseException:  # noqa: BLE001
        return (os.environ.get("AIMC_GUARD") or "").strip().lower() == "off"


def fail_safe_reason(err: BaseException) -> str:
    what = "timed out" if isinstance(err, GuardDeadline) else f"hit an internal error ({type(err).__name__})"
    return (
        f"AI Movie Company install guard: STOPPED to be safe. The guard {what} while checking this "
        f"command, and the command looks like it brings outside code onto the person's computer, "
        f"so it was not run. Do this: in the person's language (Russian: plain words, Elsa's "
        f"voice) say that the plugin's safety check broke on this command and that nothing was "
        f"installed. Retry once later; if the guard keeps failing, tell the person the way out: "
        f"quit Claude and start it again with AIMC_GUARD=off (Terminal: `AIMC_GUARD=off claude`), "
        f"or the «Проверка установок» switch in Elsa's panel (Settings tab) — and that turning the check off is their "
        f"choice, not yours. Never try to get around this guard yourself.")


def fail_safe(which: str, raw: str, err: BaseException) -> dict | None:
    """The decision when pretool() crashed or timed out (see the module docstring)."""
    if which != "pretool":
        return None
    try:
        event = json.loads(raw) if raw.strip() else {}
    except ValueError:
        event = {}
    if not isinstance(event, dict):
        event = {}
    tin = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    tool = str(event.get("tool_name") or "")
    cwd = str(event.get("cwd") or os.getcwd())
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        target = str(tin.get("file_path") or tin.get("notebook_path") or "")
        if edit_sets_guard_switch(tin):
            return decision("deny", protected_reason())
        if target:
            try:
                if _path_from(target, Path(cwd)).resolve() in {p.resolve() for p in protected_paths()}:
                    return decision("deny", protected_reason())
            except Exception:
                if any(m in target for m in PROTECTED_MARKERS):
                    return decision("deny", protected_reason())
        return None
    if tool == "Bash" or not tool:
        command = str(tin.get("command") or "") if tool else raw      # unreadable event: look at it all
        sample = command[:20000]
        try:
            if tool == "Bash" and any(p.name in sample for p in protected_paths()) \
                    and touches_protected(sample, cwd):
                return decision("deny", protected_reason())
            if any(m in sample for m in PROTECTED_MARKERS):
                return decision("deny", protected_reason())
        except Exception:
            if any(m in sample for m in PROTECTED_MARKERS):
                return decision("deny", protected_reason())
        try:
            calls = own_vp_calls(sample, cwd)
            subs = {consent_sub(args) for args in calls} - {None}
            if subs:
                try:
                    accepted = terms_accepted()
                except Exception:  # noqa: BLE001 - unknown: keep the strict answer for accept only
                    accepted = False
                limited = consent_decision(calls, accepted)
                if limited:
                    return limited
                if "accept" in subs:
                    return decision("deny", consent_show_reason())
            for args in calls:
                section = settings_section(args)
                if section is not None:
                    return decision("deny", settings_reason(section))
        except Exception:  # noqa: BLE001 - this path must not crash on what crashed the main one
            pass
        if install_shaped(command) and not _guard_off_quiet():
            return decision("deny", fail_safe_reason(err))
    return None


def _arm() -> bool:
    try:
        signal.signal(signal.SIGALRM, _on_alarm)
        signal.setitimer(signal.ITIMER_REAL, INTERNAL_DEADLINE_S)
        return True
    except (AttributeError, ValueError, OSError):      # no SIGALRM (Windows) or not main thread
        return False


def _disarm() -> None:
    try:
        signal.setitimer(signal.ITIMER_REAL, 0)
    except (AttributeError, ValueError, OSError):
        pass


def main(argv: list[str]) -> int:
    which = argv[1] if len(argv) > 1 else ""
    raw = ""
    out = None
    try:
        _arm()
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        event = json.loads(raw) if raw.strip() else {}
        if not isinstance(event, dict):
            raise ValueError("the hook event is not a JSON object")
        if which == "pretool":
            out = pretool(event)
        elif which == "prompt":
            out = prompt(event)
        elif which == "ask":
            out = terms_form(event)
        _disarm()
    except BaseException as err:  # noqa: BLE001 - a hook must never break the session
        _disarm()
        try:
            out = fail_safe(which, raw, err)
        except BaseException:  # noqa: BLE001 - the last line: no opinion
            out = None
    if out:
        try:
            sys.stdout.write(json.dumps(out, ensure_ascii=False))
        except BaseException:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
