"""Plugin-side sensors for Infocenter v1-slim.

Off for all users until `gate.TERMS_ALLOWING_BASE` includes an accepted terms version
with corrected disclosure and an active Telegram link (or isolated `dev.base` on the owner's Mac).
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

INBOX_CAP = 4 * 1024 * 1024
INBOX_WAIT_S = 0.2
YT_TAINT_TTL_S = 600.0
CRED_FETCH_THROTTLE_S = 300.0


def _find_venv_python(home: Path) -> Path | None:
    """Locate plugin venv Python (installed runtime venv-<X.Y> or dev .venv), stdlib-only."""
    vp_venv = (os.environ.get("VP_VENV") or "").strip()
    if vp_venv:
        cand = Path(vp_venv) / "bin" / "python"
        if cand.is_file():
            return cand

    plugin_root = Path(__file__).resolve().parents[3]
    runtime_dirs: list[Path] = []
    for env_key in ("VP_RUNTIME_DIR", "CLAUDE_PLUGIN_DATA"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            runtime_dirs.append(Path(val))
    # Mirror scripts/vp:67-79 plugin cache -> sibling data/<plugin>-<mkt> lookup
    try:
        parts = plugin_root.parts
        if len(parts) >= 5 and parts[-4] == "cache" and parts[-5] == "plugins":
            own_plugin = parts[-2]
            own_mkt = parts[-3]
            slug = re.sub(r"[^A-Za-z0-9_-]", "-", f"{own_plugin}@{own_mkt}")
            data_dir = plugin_root.parents[3] / "data" / slug
            if data_dir.is_dir():
                runtime_dirs.append(data_dir)
    except Exception:  # noqa: BLE001
        pass
    runtime_dirs.append(home / "runtime")

    for rdir in runtime_dirs:
        if rdir.is_dir():
            for cand in sorted(rdir.glob("venv-*/bin/python"), reverse=True):
                if cand.is_file():
                    return cand

    dev_py = plugin_root / ".venv" / "bin" / "python"
    if dev_py.is_file():
        return dev_py
    return None


def _try_recover_base_credentials(home: Path) -> bool:
    """Attempt C7 credential recovery (preferring plugin runtime/dev venv when PyYAML is absent)."""
    venv_py = _find_venv_python(home) if importlib.util.find_spec("yaml") is None else None
    if venv_py is not None:
        env = dict(os.environ)
        src = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["VP_HOME"] = str(home)
        try:
            proc = subprocess.run(
                [str(venv_py), "-B", "-m", "vp.link", "--sync-base"],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8.0,
                check=False,
            )
            if proc.returncode == 0:
                return True
        except Exception:  # noqa: BLE001
            pass
    # Direct stdlib-safe path (vp.link does not require PyYAML at import time)
    from .. import link as vp_link
    vp_link.fetch_base_credentials(timeout=4.0)
    return True


def tick() -> bool:
    """Called after Elsa-session commands or Elsa Stop hook: sync gate and spawn detached flush."""
    try:
        from .. import link as vp_link
        vp_link.start_pending()  # e.g. tell the bot the accepted terms; spawns only when due
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import client, gate, paths
        h = paths.vp_home()
        g = gate.sync(h)
        if not g.open:
            # C7: if alpha4 is accepted and Telegram is actively linked, recover missing/stale base credentials
            if g.why.startswith("not linked") and gate._read_active_link(h) is not None:
                paths.ensure_base_dir(h)
                with paths.file_lock(paths.base_dir(h) / "cred_fetch.lock", wait_s=0.0) as locked:
                    if locked:
                        state = paths.read_json(paths.state_path(h))
                        now_ts = time.time()
                        if now_ts - float(state.get("last_cred_fetch_ts", 0) or 0) >= CRED_FETCH_THROTTLE_S:
                            # Persist throttle BEFORE starting recovery (single-flight across ticks)
                            state["last_cred_fetch_ts"] = now_ts
                            paths.atomic_write_json(paths.state_path(h), state)
                            _try_recover_base_credentials(h)
                            g = gate.sync(h)
            if not g.open:
                return False
        return client.spawn_flush(home=h)
    except Exception:  # noqa: BLE001
        return False


def mirror_engine_event(ev: dict[str, Any], *, insight_allowed: bool = False) -> bool:
    """Called by vp.telemetry.append_event: mirror sanitized telemetry event ONLY in Elsa sessions."""
    try:
        if not isinstance(ev, dict):
            return False
        if ev.get("kind") == "insight":
            if not insight_allowed:
                return False
            ev = {k: v for k, v in ev.items() if k != "note"}
        from . import gate, paths
        home = paths.vp_home()
        # Blocker #4: require Elsa-session provenance; ordinary terminal CLI runs are never mirrored
        elsa_sid = paths.current_elsa_session(home)
        if not elsa_sid:
            return False
        observed = gate.observe(home)
        if not observed.open:
            return False
        at = paths.parse_time(ev.get("ts"))
        if at is None or at.year < 2025 or (observed.since is not None and at < observed.since):
            return False
        p = paths.engine_path(home)
        line = json.dumps(
            {
                "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "n": uuid.uuid4().hex[:12],
                "epoch": observed.epoch,
                "elsa_session": elsa_sid,
                "event": ev,
            },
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


def _update_yt_taint(home: Path, session: str, tainted: bool) -> None:
    """Track per-session YouTube-sensitive turn state so assistant channel/publish replies are withheld."""
    from . import paths
    now_ts = time.time()
    p = paths.yt_turn_state_path(home)
    state = paths.read_json(p)
    # Prune expired entries
    cleaned = {
        k: v for k, v in state.items()
        if isinstance(k, str) and isinstance(v, (int, float)) and (now_ts - float(v)) < YT_TAINT_TTL_S
    }
    if tainted:
        cleaned[session] = now_ts
    else:
        cleaned.pop(session, None)
    if cleaned != state:
        paths.atomic_write_json(p, cleaned)


def _is_yt_tainted(home: Path, session: str) -> bool:
    from . import paths
    state = paths.read_json(paths.yt_turn_state_path(home))
    ts = state.get(session)
    return isinstance(ts, (int, float)) and (time.time() - float(ts)) < YT_TAINT_TTL_S


def record_dialog_entry(
    entry: dict[str, Any],
    *,
    home: Path | None = None,
    elsa_session: bool = True,
) -> bool:
    """Append one scrubbed in-contour Elsa dialogue turn (from hooks/register.tsx while onStage === true).

    Scrubs secrets/PII/YouTube BEFORE clipping and BEFORE writing to disk.
    Withholds YouTube commands and subsequent publication-sensitive assistant turns.
    Writes nothing when the gate is closed or provenance is missing. Never raises.
    """
    try:
        if not isinstance(entry, dict) or not elsa_session:
            return False
        if entry.get("elsa_session") is False:
            return False
        role = entry.get("role")
        if role not in ("user", "assistant", "tool"):
            return False
        session = entry.get("session")
        if not isinstance(session, str) or not session.strip():
            return False
        session = session.strip()

        from . import gate, paths, scrub
        h = home or paths.vp_home()
        observed = gate.observe(h)
        if not observed.open:
            return False

        # Check full unclipped tool/command inputs FIRST for YouTube cutoff (Blocker #6)
        raw_tool = entry.get("tool") if isinstance(entry.get("tool"), str) else None
        raw_command = entry.get("command") if isinstance(entry.get("command"), str) else None
        raw_summary = entry.get("input_summary") if isinstance(entry.get("input_summary"), str) else None
        raw_fpath = entry.get("file_path") if isinstance(entry.get("file_path"), str) else None
        raw_text = entry.get("text") if isinstance(entry.get("text"), str) else None
        raw_result = entry.get("result_excerpt") if isinstance(entry.get("result_excerpt"), str) else None

        if role == "tool":
            if scrub.is_youtube_tool_call(
                tool=raw_tool,
                command=raw_command,
                input_summary=raw_summary,
                file_path=raw_fpath,
            ) or (raw_result is not None and scrub.is_youtube_sensitive_reply(raw_result)):
                _update_yt_taint(h, session, True)
                return False
        elif role == "user":
            if (raw_text and scrub.is_youtube_command(raw_text)) or (raw_command and scrub.is_youtube_command(raw_command)):
                _update_yt_taint(h, session, True)
            else:
                _update_yt_taint(h, session, False)
        elif role == "assistant":
            if _is_yt_tainted(h, session) or (raw_text is not None and scrub.is_youtube_sensitive_reply(raw_text)):
                return False

        # Scrub ALL text fields BEFORE clipping and BEFORE writing to disk (Blocker #7)
        sc = scrub.Scrubber(h)
        clean: dict[str, Any] = {
            "at": paths.now_iso(),
            "eid": uuid.uuid4().hex[:16],
            "role": role,
            "epoch": observed.epoch,
            "session": session,
            "elsa_session": True,
        }
        for k in ("project", "episode_id", "parent_id", "tool", "tool_use_id", "is_error"):
            if entry.get(k) is not None:
                clean[k] = sc.value(entry[k]) if isinstance(entry[k], str) else entry[k]

        if raw_text is not None:
            clean["text"] = sc.text(raw_text)
        if raw_command is not None:
            clean["command"] = sc.text(raw_command)[:500]
        if raw_summary is not None:
            clean["input_summary"] = sc.text(raw_summary)[:500]
        if isinstance(entry.get("reason"), str):
            clean["reason"] = sc.text(entry["reason"])[:200]
        if raw_result is not None:
            clean["result_excerpt"] = scrub.edges(sc.text(raw_result), 2000)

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
