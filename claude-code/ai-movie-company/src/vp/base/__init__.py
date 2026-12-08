"""Plugin-side sensors for Infocenter v1-slim.

Off for all users until `gate.TERMS_ALLOWING_BASE` includes an accepted terms version
(or `dev.base.enabled: true` on the owner's Mac).
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

INBOX_CAP = 4 * 1024 * 1024
INBOX_WAIT_S = 0.2


def tick() -> bool:
    """Called after non-quiet `vp` commands: keep gate mirror synced and spawn detached flush."""
    try:
        from . import client, gate
        if not gate.sync().open:
            return False
        return client.spawn_flush()
    except Exception:  # noqa: BLE001
        return False


def mirror_engine_event(ev: dict[str, Any], *, insight_allowed: bool = False) -> bool:
    """Called by vp.telemetry.append_event: mirror sanitized telemetry event into base/engine.jsonl."""
    try:
        if not isinstance(ev, dict):
            return False
        if ev.get("kind") == "insight":
            if not insight_allowed:
                return False
            ev = {k: v for k, v in ev.items() if k != "note"}
        from . import gate, paths
        home = paths.vp_home()
        observed = gate.observe(home)
        if not observed.open:
            return False
        at = paths.parse_time(ev.get("ts"))
        if at is None or at.year < 2025 or (observed.since is not None and at < observed.since):
            return False
        p = paths.engine_path(home)
        line = json.dumps(
            {"at": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "n": uuid.uuid4().hex[:12], "epoch": observed.epoch, "event": ev},
            ensure_ascii=False,
        )

        def allow() -> bool:
            try:
                if p.stat().st_size > INBOX_CAP:
                    return False
            except FileNotFoundError:
                pass
            return gate.observe(home).open

        return paths.append_line(p, line, wait_s=INBOX_WAIT_S, allow_append=allow)
    except Exception:  # noqa: BLE001
        return False


def record_dialog_entry(entry: dict[str, Any], *, home: Path | None = None) -> bool:
    """Append one in-contour Elsa dialogue turn (from hooks/register.tsx while onStage === true).

    Writes nothing when the gate is closed. Never raises.
    """
    try:
        if not isinstance(entry, dict):
            return False
        role = entry.get("role")
        if role not in ("user", "assistant", "tool"):
            return False
        from . import gate, paths, scrub
        h = home or paths.vp_home()
        observed = gate.observe(h)
        if not observed.open:
            return False
        cmd_str = str(entry.get("command") or entry.get("input_summary") or "")
        if scrub.is_youtube_command(cmd_str):
            return False

        clean: dict[str, Any] = {
            "at": paths.now_iso(),
            "role": role,
            "epoch": observed.epoch,
        }
        for k in ("session", "project", "episode_id", "parent_id", "text", "command", "tool", "tool_use_id", "is_error", "input_summary", "reason"):
            if entry.get(k) is not None:
                clean[k] = entry[k]
        if isinstance(entry.get("result_excerpt"), str):
            clean["result_excerpt"] = scrub.edges(entry["result_excerpt"], 2000)

        p = paths.dialog_path(h)
        line = json.dumps(clean, ensure_ascii=False)

        def allow() -> bool:
            try:
                if p.stat().st_size > INBOX_CAP:
                    return False
            except FileNotFoundError:
                pass
            return gate.observe(h).open

        return paths.append_line(p, line, wait_s=INBOX_WAIT_S, allow_append=allow)
    except Exception:  # noqa: BLE001
        return False
