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

LAUNCHER = os.path.join("scripts", "vp")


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


def main() -> int:
    try:
        sys.stdin.read()          # the event itself is not needed
    except (OSError, ValueError):
        pass
    root = (os.environ.get("CLAUDE_PLUGIN_ROOT") or "").strip()
    if not root or not os.path.isfile(os.path.join(root, LAUNCHER)):
        return 0
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                  "additionalContext": context(root, own_data_dir(root))}}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:            # a hook never stands in the way of a session
        sys.exit(0)
