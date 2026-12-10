#!/usr/bin/env python3
"""Infocenter v1-slim hook bridge (no global JSONL transcript scraping).

Two modes:
  1. `--dialog`: invoked by hooks/register.tsx ONLY while Elsa is onStage and base/gate.json is open.
     Reads one JSON entry from stdin, marks the session as Elsa's, and appends a scrubbed entry to
     <VP_HOME>/base/dialog.jsonl via vp.base.record_dialog_entry.
  2. Default (Claude Code `Stop` hook): reads stdin JSON to check `session_id` against Elsa's active
     sessions (<VP_HOME>/journal/elsa-sessions.json). For non-Elsa sessions, exits 0 immediately
     without touching the gate or triggering any collection/flush.

Always exits 0 so a sensor error never blocks a turn.
"""
import json
import os
import sys


def main() -> int:
    try:
        src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
        if src not in sys.path:
            sys.path.insert(0, src)
        import vp.base as vp_base
        from vp.base import paths

        if "--dialog" in sys.argv[1:]:
            raw = sys.stdin.read(1 << 20)
            payload = json.loads(raw) if raw.strip() else None
            if isinstance(payload, dict):
                sid = payload.get("session")
                if isinstance(sid, str) and sid.strip():
                    paths.mark_elsa_session(paths.vp_home(), sid.strip())
                    vp_base.record_dialog_entry(payload, elsa_session=True)
        else:
            raw = sys.stdin.read(65536) if not sys.stdin.isatty() else ""
            payload = json.loads(raw) if raw.strip() else {}
            sid = payload.get("session_id") if isinstance(payload, dict) else None
            if not isinstance(sid, str) or not sid.strip():
                return 0
            try:  # «video ready» waited for this turn to end (vp.link.defer)
                from vp import link as vp_link
                vp_link.turn_ended(sid.strip())
            except BaseException:  # noqa: BLE001
                pass
            home = paths.vp_home()
            if not paths.is_elsa_session(home, sid.strip()):
                return 0
            vp_base.tick()
    except BaseException as e:  # noqa: BLE001 - never hold a session
        try:
            from vp.base import paths
            paths.log_line("hook.base_sensor", type(e).__name__)
        except BaseException:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
