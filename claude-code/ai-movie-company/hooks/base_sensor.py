#!/usr/bin/env python3
"""Infocenter v1-slim hook bridge (no global JSONL transcript scraping).

Two modes:
  1. `--dialog`: invoked by hooks/register.tsx ONLY while Elsa is onStage and base/gate.json is open.
     Reads one JSON entry from stdin and appends it to <VP_HOME>/base/dialog.jsonl via vp.base.record_dialog_entry.
  2. Default (Claude Code `Stop` hook): simply calls vp.base.tick() to keep gate.json synced and trigger
     the detached flush when open. Never reads Claude Code's global session JSONL files.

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

        if "--dialog" in sys.argv[1:]:
            raw = sys.stdin.read(1 << 20)
            payload = json.loads(raw) if raw.strip() else None
            if isinstance(payload, dict):
                vp_base.record_dialog_entry(payload)
        else:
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
