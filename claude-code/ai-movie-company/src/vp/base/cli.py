"""`vp base ...` — user & developer controls for Infocenter v1-slim sensors."""
from __future__ import annotations

import argparse
import json

from . import client, outbox, paths
from . import gate as gate_mod


def _print(data: dict, as_json: bool) -> None:
    print(json.dumps(data, ensure_ascii=False) if as_json else "\n".join(f"{k}: {v}" for k, v in data.items()))


def _show(as_json: bool, blobs: bool) -> int:
    home = paths.vp_home()
    gate = gate_mod.sync(home)
    if not gate.open:
        if as_json:
            print(json.dumps({"collecting": False, "why": gate.why, "events": [], "blobs": {}}))
        else:
            print(f"Collection: OFF ({gate.why}). Nothing is collected, queued or sent.")
        return 0
    collected = client.collect_only(home, gate)
    items = outbox.pending_events(home)
    texts = {}
    for ev, packed in items:
        if packed is not None and isinstance(ev.get("blob"), dict):
            texts[ev["blob"]["sha256"]] = outbox.blob_text(packed) or ""
    if as_json:
        print(json.dumps({
            "collecting": True,
            "why": gate.why,
            "terms": gate.terms,
            "url": gate.url,
            "collected_now": collected,
            "events": [ev for ev, _ in items],
            "blobs": texts if blobs else {k: len(v) for k, v in texts.items()},
        }, ensure_ascii=False))
        return 0
    print(f"Collection: ON ({gate.why}); terms: {gate.terms}.")
    print("Sending: " + (f"to {gate.url}" if gate.url else "nowhere (no server address)") + ".")
    print(f"{len(items)} event(s) waiting:" if items else "Nothing is waiting.")
    for ev, packed in items:
        print(outbox.dumps(ev))
        if packed is not None and isinstance(ev.get("blob"), dict):
            sha = ev["blob"]["sha256"]
            text = texts.get(sha, "")
            if blobs:
                print(f"--- blob {sha} ({len(packed)} bytes gzip) ---\n{text}\n--- end ---")
            else:
                print(f"    blob {sha}: {len(packed)} bytes gzip, {len(text)} chars (--blobs prints it)")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="vp base", description="Infocenter v1-slim sensors")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="show gate, credentials, queue, and last flush")
    s.add_argument("--json", action="store_true")

    sh = sub.add_parser("show", help="print exactly what would be sent after scrubbing; sends nothing")
    sh.add_argument("--json", action="store_true")
    sh.add_argument("--blobs", action="store_true")

    f = sub.add_parser("flush", help="collect and send queued events")
    f.add_argument("--detach", action="store_true")
    f.add_argument("--json", action="store_true")

    sub.add_parser("on", help="remove the stop set by `vp base off`")
    sub.add_parser("off", help="stop collecting and delete local queue")

    sk = sub.add_parser("set-key", help="store authorized install credentials (dev/manual setup)")
    sk.add_argument("--install-id", required=True)
    sk.add_argument("--key", required=True)
    sk.add_argument("--url", default=None)

    a = ap.parse_args(argv)
    if a.cmd == "status":
        _print(client.status(), a.json)
        return 0
    if a.cmd == "show":
        return _show(a.json, a.blobs)
    if a.cmd == "flush":
        if a.detach:
            started = client.spawn_flush(force=True)
            print(json.dumps({"started": started}) if a.json else ("started" if started else "not started"))
            return 0
        res = client.flush()
        print(json.dumps(res, ensure_ascii=False) if a.json else " ".join(f"{k}={v}" for k, v in res.items()))
        stopped = res.get("stopped") or ""
        calm = (not stopped or stopped.startswith(("gate closed", "no server address", "no install credentials"))
                or stopped in ("another flush is running", "retry_after"))
        return int(not calm or res.get("quarantined", 0) > 0)
    if a.cmd in ("off", "on"):
        try:
            from .. import link as vp_link
            _notify_bot = vp_link.start_pending  # tells the bot the switch's new position, in the background
        except Exception:  # noqa: BLE001
            _notify_bot = lambda: None  # noqa: E731
    if a.cmd == "off":
        try:
            res = client.set_enabled(False)
        except OSError as e:
            print(f"base: NOT stopped — {e}")
            return 1
        _notify_bot()
        print("base: OFF — nothing is collected, queued or sent"
              + (f"; {res['dropped_files']} file(s) deleted" if res["dropped_files"] else ""))
        return 0
    if a.cmd == "on":
        try:
            res = client.set_enabled(True)
        except Exception as e:  # noqa: BLE001
            print(f"base: the stop could not be removed — {e}")
            return 1
        if res.get("blocked"):
            print(f"base: the stop could not be removed — {res['why']}")
            return 1
        try:
            vp_link.mark_collect_on()
        except Exception:  # noqa: BLE001
            pass
        _notify_bot()
        print(f"base: ON ({res['why']})" if res["collecting"] else f"base: stop removed, gate still closed ({res['why']})")
        return 0
    if a.cmd == "set-key":
        home = paths.vp_home()
        link_info = gate_mod._read_active_link(home)
        lkh = link_info[0] if link_info else None
        lat = link_info[1].strftime("%Y-%m-%dT%H:%M:%SZ") if link_info else None
        ok = client.save_credentials(a.install_id, a.key, a.url, link_key_hash=lkh, linked_at=lat, home=home)
        print("saved" if ok else "invalid credentials")
        return 0 if ok else 2
    return 2
