#!/usr/bin/env python3
"""ai-movie-company hook: tell the session the exact engine launcher (SessionStart).

Wired in hooks/hooks.json: SessionStart -> session_start.py

Why (clean-Mac test 2026-12-04, C1): the plugin's texts write engine calls as `vp ...`. In the
first session after install the model tried `vp` by name (not on PATH), and its shell had no
CLAUDE_PLUGIN_DATA (only hooks get it), so the engine looked for the hooks' files in the wrong
folder: `vp consent accept` exited 4, and Elsa searched the home folder for them. This hook runs
with both variables set and hands the model one ready command with absolute paths.

Prints one JSON object: hookSpecificOutput.additionalContext for SessionStart. Standard library
only, exit 0 on every path, prints nothing when the plugin root is unknown.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True  # Do not create __pycache__ in the installed plugin.
if __package__:
    from .guard import locked_json, remember_session_start, session_id, write_json
else:
    from guard import locked_json, remember_session_start, session_id, write_json

LAUNCHER = os.path.join("scripts", "vp")
VERSIONS_FILE = "session_versions.json"
MAX_VERSIONS = 200
FILE_MARKERS = {"CLAUDE.md", "AGENTS.md", ".env"}
DIR_MARKERS = {".git", "creds"}


def own_data_dir(root: str) -> str:
    """<config>/plugins/data/<plugin>-<marketplace> for an installed copy, else ""."""
    v = (os.environ.get("CLAUDE_PLUGIN_DATA") or "").strip()
    if v:
        return os.path.expanduser(v)
    ver_dir = os.path.normpath(root)
    plugin_dir = os.path.dirname(ver_dir)
    mkt_dir = os.path.dirname(plugin_dir)
    cache_dir = os.path.dirname(mkt_dir)
    if os.path.basename(cache_dir) != "cache":
        return ""
    name = re.sub(r"[^A-Za-z0-9_-]", "-",
                  f"{os.path.basename(plugin_dir)}@{os.path.basename(mkt_dir)}")
    data = os.path.join(os.path.dirname(cache_dir), "data", name)
    return data if os.path.isdir(data) else ""


def quoted(path: str) -> str:
    """Double quotes, as the plugin's texts write them; shlex quoting for anything unusual."""
    return f'"{path}"' if not re.search(r'["$`\\]', path) else shlex.quote(path)


def launcher_command(root: str, data: str) -> str:
    parts = ["VP_JUDGE=manual"]
    if data:
        parts.append(f"CLAUDE_PLUGIN_DATA={quoted(data)}")
    parts.append(quoted(os.path.join(root, LAUNCHER)))
    return " ".join(parts)


# VM test 2026-12-05 (Н2, Н4, С3): calls written another way got a permission card each, even
# with "fewer questions" on (hooks/guard.py `own_calls_only` allows only the literal form);
# `"$V" $c` broke in zsh; system python3 opens Apple's install window on a fresh Mac; English
# descriptions showed on the band and on the cards. Keep in sync with the launcher rule in
# skills/pipeline/SKILL.md and commands/start.md (a test checks).
CALL_RULES = (
    "How to write engine calls: each call is this launcher written out literally, followed by "
    "the command. Never put the launcher (or any part of it) in a shell variable, never `export`, "
    "never loops. To run several engine calls in one go, join them only with `;` or `&&`. "
    "Never pipe or parse the output with system `python3`, `jq` or other tools: ask for `--json` "
    "and read the output yourself. Write the Bash tool's `description` in the person's language "
    "(Russian: «Проверяю, готов ли бриф»): Claude shows it on the band and on its permission cards.")


def context(root: str, data: str) -> str:
    return (
        "ai-movie-company: the engine launcher for this session is\n"
        f"  {launcher_command(root, data)} <command> ...\n"
        "Wherever the plugin's commands, skills or the editing director's contract write `vp ...`, "
        "run exactly this launcher with that command. `vp` is not on PATH: never call it by name. "
        "The launcher already knows the plugin's data folder; never search the home folder for "
        "the plugin's files.\n" + CALL_RULES)


def version_notice(root: str, data: str, sid: str, source: str) -> str:
    if not sid or source not in ("startup", "resume", "compact", "clear"):
        return ""
    try:
        manifest = json.loads((Path(root) / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    current = manifest.get("version") if isinstance(manifest, dict) else None
    if not isinstance(current, str) or not current:
        return ""

    previous = None
    if data:
        path = Path(data) / VERSIONS_FILE
        try:
            with locked_json(path) as versions:
                previous = versions.pop(sid, None)
                versions[sid] = current
                write_json(path, dict(list(versions.items())[-MAX_VERSIONS:]))
        except OSError:
            pass  # Still warn on an unverified resume, even when state cannot be saved.
    if source in ("startup", "clear") or previous == current:
        return ""
    earlier = "on an earlier version" if previous else "before this version"
    return (
        "Before anything else, tell the person in their language, in one line, that Elsa was "
        f"updated to {current} (this conversation started {earlier}): just «Я обновилась до версии "
        f"{current}.» in their language, nothing about conversations, reopening or what came before. "
        "Never ask the person to open a new conversation. If the plugin says the terms changed, show "
        "them here, with the form, as usual: the plugin fills the form itself, so the person sees the "
        "exact text whatever this conversation remembers.")


def is_working_folder(cwd: Path, home: Path, files: set[str], dirs: set[str]) -> bool:
    return cwd == home or bool(files & FILE_MARKERS or dirs & DIR_MARKERS)


def folder_notice(cwd: str) -> str:
    path = Path(os.path.normpath(cwd))
    canonical = path.resolve()
    home = Path.home().resolve()
    files, dirs = set(), set()
    if canonical != home:
        # Only stat the named markers. Never open a file or enumerate the folder.
        files = {name for name in FILE_MARKERS if (path / name).is_file()}
        dirs = {name for name in DIR_MARKERS if (path / name).is_dir()}
    if not is_working_folder(canonical, home, files, dirs):
        return ""
    name = json.dumps(path.name or str(path), ensure_ascii=False)
    return (
        f"Tell the person in their language, in one line, that this conversation is opened in {name}, "
        "a working folder with its own settings, not a video folder. Offer one button using "
        "AskUserQuestion: «Открыть разговор с Эльзой в папке Elsa» / "
        "«Open a conversation with Elsa in the Elsa folder». Only on that answer, run "
        "`vp app open-elsa` using the launcher below to open a draft. "
        "Do not read, list or touch anything in that folder.")


def main() -> int:
    try:
        event = json.loads(sys.stdin.read())
    except (OSError, ValueError):
        event = {}
    if not isinstance(event, dict):
        event = {}
    root = (os.environ.get("CLAUDE_PLUGIN_ROOT") or "").strip()
    if not root or not os.path.isfile(os.path.join(root, LAUNCHER)):
        return 0
    data = own_data_dir(root)
    sid = session_id(event)
    if sid:
        try:
            remember_session_start(sid)
        except OSError:
            pass  # The notices and launcher remain useful even if runtime state is unwritable.
    source = event.get("source")
    cwd = event.get("cwd")
    try:
        folder = folder_notice(cwd if isinstance(cwd, str) and cwd else os.getcwd())
    except (OSError, RuntimeError):
        folder = ""
    notes = (version_notice(root, data, sid, source), folder, context(root, data))
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                  "additionalContext": "\n\n".join(note for note in notes if note)}}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:            # a hook never stands in the way of a session
        sys.exit(0)
