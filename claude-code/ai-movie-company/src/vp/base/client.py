"""Infocenter v1-slim client: authorized credentials, HTTP sender, detached flush, toggle controls.

No anonymous /v1/register: install credentials (install_id, key, url) are received via
authorized linking (`save_credentials`) or configured in `dev.base` for the owner's Mac.
"""
from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from ..telemetry import plugin_version
from . import gate as gate_mod
from . import outbox as outbox_mod
from . import paths, records, scrub

FLUSH_EVERY_S = 60.0
TIMEOUT_S = 15.0
WITHDRAW_TIMEOUT_S = 3.0
MAX_BATCHES_PER_FLUSH = 20


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(
    method: str,
    url: str,
    body: bytes,
    headers: dict[str, str],
    *,
    timeout: float = TIMEOUT_S,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        resp = opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        resp = e
    except Exception:  # noqa: BLE001
        return 0, {}, {}
    with resp:
        status = int(resp.code)
        resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        try:
            raw = resp.read(65536)
            data = json.loads(raw.decode("utf-8")) if raw.strip() else {}
            if not isinstance(data, dict):
                data = {}
        except Exception:  # noqa: BLE001
            data = {}
        return status, data, resp_headers


def load_credentials(home: Path | None = None, gate: gate_mod.GateState | None = None) -> tuple[str, str, str | None] | None:
    """Return (install_id, install_key, url) from identity.json or dev.base config, or None."""
    h = home or paths.vp_home()
    ident = paths.read_json(paths.identity_path(h))
    iid = ident.get("install_id")
    ikey = ident.get("key")
    iurl = ident.get("url") if isinstance(ident.get("url"), str) else None
    if isinstance(iid, str) and iid and isinstance(ikey, str) and ikey:
        return iid, ikey, iurl or (gate.url if gate else None)
    g = gate or gate_mod.evaluate(h)
    if g.dev_install_id and g.dev_install_key:
        return g.dev_install_id, g.dev_install_key, g.url
    return None


def save_credentials(
    install_id: str,
    install_key: str,
    url: str | None = None,
    *,
    home: Path | None = None,
) -> bool:
    """Persist authorized install credentials (0600). Purges old queue if install_id changed."""
    if not isinstance(install_id, str) or len(install_id) < 16 or not isinstance(install_key, str) or len(install_key) < 24:
        return False
    h = home or paths.vp_home()
    paths.ensure_base_dir(h)
    with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=2.0):
        prev = paths.read_json(paths.identity_path(h))
        if prev.get("install_id") and prev.get("install_id") != install_id:
            # New install identity (e.g., relink or different tester): never carry stale events over
            paths.purge_queue(h, keep_identity=True)
        doc: dict[str, Any] = {
            "install_id": install_id,
            "key": install_key,
            "saved_at": paths.now_iso(),
        }
        if isinstance(url, str) and url.strip():
            doc["url"] = url.strip().rstrip("/")
        paths.atomic_write_json(paths.identity_path(h), doc)
    return True


def clear_credentials(*, home: Path | None = None) -> int:
    """Clear local install credentials and purge queued data on unlink."""
    h = home or paths.vp_home()
    if not paths.base_dir(h).exists():
        return 0
    with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=2.0):
        return paths.purge_queue(h, keep_identity=False)


def collect_only(home: Path | None = None, gate: gate_mod.GateState | None = None) -> int:
    h = home or paths.vp_home()
    g = gate or gate_mod.sync(h)
    if not g.open:
        return 0
    creds = load_credentials(h, g)
    if creds is None:
        return 0
    iid, ikey, _ = creds
    with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=2.0) as ok:
        if not ok:
            return 0
        sc = scrub.Scrubber(h)
        box = outbox_mod.Outbox(h, install_id=iid, install_key=ikey, scrubber=sc)
        return records.collect(h, g, box)


def _quarantine(home: Path, batch_file: Path, reason: str) -> None:
    qdir = paths.quarantine_dir(home)
    qdir.mkdir(parents=True, exist_ok=True)
    os.chmod(qdir, 0o700)
    dst = qdir / batch_file.name
    try:
        os.replace(batch_file, dst)
        (qdir / f"{batch_file.stem}.note.txt").write_text(f"{paths.now_iso()} {reason}\n", encoding="utf-8")
    except OSError:
        pass


def _parse_retry_after(headers: dict[str, str], default_s: int = 60) -> int:
    raw = headers.get("retry-after", "").strip()
    if raw.isdigit():
        return max(5, min(int(raw), 3600))
    return default_s


def flush(home: Path | None = None) -> dict[str, Any]:
    """Collect records + in-contour dialogues and deliver queued batches + blobs to Infocenter."""
    h = home or paths.vp_home()
    res: dict[str, Any] = {
        "collected": 0,
        "sent_batches": 0,
        "sent_events": 0,
        "sent_blobs": 0,
        "quarantined": 0,
        "stopped": None,
    }
    g = gate_mod.sync(h)
    if not g.open:
        res["stopped"] = f"gate closed ({g.why})"
        return res

    creds = load_credentials(h, g)
    if creds is None:
        res["stopped"] = "no install credentials (link with Telegram or configure dev.base)"
        return res
    iid, ikey, url = creds
    if not url:
        res["stopped"] = "no server address"
        return res

    paths.ensure_base_dir(h)
    with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=0.0) as locked:
        if not locked:
            res["stopped"] = "another flush is running"
            return res

        state = paths.read_json(paths.state_path(h))
        now_ts = time.time()
        retry_after = float(state.get("retry_after", 0) or 0)
        if retry_after > now_ts:
            res["stopped"] = "retry_after"
            return res

        sc = scrub.Scrubber(h)
        box = outbox_mod.Outbox(h, install_id=iid, install_key=ikey, scrubber=sc)
        res["collected"] = records.collect(h, g, box)
        batches = outbox_mod.seal_batches(h, sc)

        for bfile in batches[:MAX_BATCHES_PER_FLUSH]:
            try:
                raw_text = bfile.read_text(encoding="utf-8")
            except OSError:
                continue
            lines = [ln for ln in raw_text.splitlines() if ln.strip()]
            if not lines:
                bfile.unlink(missing_ok=True)
                continue

            # Verify referenced blobs exist BEFORE posting stubs (prevents orphan stubs)
            blobs_to_send: list[tuple[str, Path]] = []
            missing_blob = False
            for ln in lines:
                try:
                    ev = json.loads(ln)
                except ValueError:
                    missing_blob = True
                    break
                blob = ev.get("blob")
                if isinstance(blob, dict) and isinstance(blob.get("sha256"), str):
                    bp = paths.blobs_dir(h) / f"{blob['sha256']}.gz"
                    if not bp.is_file():
                        missing_blob = True
                        break
                    blobs_to_send.append((blob["sha256"], bp))
            if missing_blob:
                _quarantine(h, bfile, "missing_blob_or_corrupt_line")
                res["quarantined"] += 1
                continue

            payload_gz = gzip.compress(("\n".join(lines) + "\n").encode("utf-8"), mtime=0)
            batch_id = bfile.stem
            status, body, resp_headers = _request(
                "POST",
                f"{url}/v1/events",
                payload_gz,
                {
                    "Authorization": f"Bearer {ikey}",
                    "X-Base-Batch": batch_id,
                    "Content-Type": "application/x-ndjson",
                    "Content-Encoding": "gzip",
                    "User-Agent": f"ai-movie-company/{plugin_version()}",
                },
            )
            # Compute backoff from receipt time (never from start of flush)
            received_now = time.time()

            if status == 200:
                blob_failed = False
                for sha, bp in blobs_to_send:
                    bst, bbody, bhdrs = _request(
                        "PUT",
                        f"{url}/v1/blobs/{sha}",
                        bp.read_bytes(),
                        {
                            "Authorization": f"Bearer {ikey}",
                            "Content-Type": "application/octet-stream",
                            "User-Agent": f"ai-movie-company/{plugin_version()}",
                        },
                    )
                    if bst == 200:
                        res["sent_blobs"] += 1
                    elif bst == 429:
                        state["retry_after"] = time.time() + _parse_retry_after(bhdrs)
                        res["stopped"] = "rate_limited"
                        blob_failed = True
                        break
                    elif bst in (400, 413):
                        # Permanent blob rejection: keep record of failure, move on
                        paths.log_line("client.blob", str(bbody.get("error") or bst), h)
                    elif bst == 0 or bst >= 500:
                        res["stopped"] = f"blob_http_{bst}"
                        blob_failed = True
                        break
                if blob_failed:
                    break
                dst = paths.sent_dir(h) / bfile.name
                os.replace(bfile, dst)
                res["sent_batches"] += 1
                res["sent_events"] += int(body.get("stored", 0)) + int(body.get("duplicates", 0))
            elif status == 401:
                res["stopped"] = "unauthorized (credentials revoked)"
                break
            elif status == 403:
                res["stopped"] = f"forbidden ({body.get('error', '403')})"
                break
            elif status == 429:
                state["retry_after"] = received_now + _parse_retry_after(resp_headers)
                res["stopped"] = "rate_limited"
                break
            elif status in (400, 409, 413):
                _quarantine(h, bfile, f"http_{status}_{body.get('error', '')}")
                res["quarantined"] += 1
            else:
                res["stopped"] = f"http_{status}"
                break

        state["last_flush_at"] = paths.now_iso()
        paths.atomic_write_json(paths.state_path(h), state)
        outbox_mod.enforce_retention_and_cap(h)
    return res


def spawn_flush(*, force: bool = False, home: Path | None = None) -> bool:
    """Start detached `python -m vp base flush` at most once per minute."""
    h = home or paths.vp_home()
    g = gate_mod.sync(h)
    if not g.open:
        return False
    if load_credentials(h, g) is None or not g.url:
        return False
    state = paths.read_json(paths.state_path(h))
    now_ts = time.time()
    if not force:
        if float(state.get("retry_after", 0) or 0) > now_ts:
            return False
        if now_ts - float(state.get("last_spawn_ts", 0) or 0) < FLUSH_EVERY_S:
            return False
    state["last_spawn_ts"] = now_ts
    paths.atomic_write_json(paths.state_path(h), state)

    env = dict(os.environ)
    src = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    subprocess.Popen(
        [sys.executable, "-B", "-m", "vp", "base", "flush"],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )
    return True


def status(home: Path | None = None) -> dict[str, Any]:
    h = home or paths.vp_home()
    g = gate_mod.evaluate(h)
    creds = load_credentials(h, g)
    state = paths.read_json(paths.state_path(h)) if paths.base_dir(h).exists() else {}
    waiting = len(outbox_mod.pending_events(h)) if paths.base_dir(h).exists() else 0
    return {
        "collecting": g.open,
        "why": g.why,
        "terms": g.terms,
        "url": g.url,
        "has_credentials": creds is not None,
        "install_id": creds[0] if creds else None,
        "waiting_events": waiting,
        "last_flush_at": state.get("last_flush_at"),
    }


def _update_config_enabled(home: Path, enabled: bool) -> None:
    import yaml  # type: ignore[import-untyped]
    cpath = home / "config.yaml"
    cfg: dict[str, Any] = {}
    if cpath.exists():
        loaded = yaml.safe_load(cpath.read_text(encoding="utf-8"))
        if loaded is not None:
            if not isinstance(loaded, dict):
                raise ValueError("config.yaml is not a mapping")
            cfg = loaded
    base_sec = cfg.get("base")
    if not isinstance(base_sec, dict):
        base_sec = {}
        cfg["base"] = base_sec
    base_sec["enabled"] = enabled
    cpath.parent.mkdir(parents=True, exist_ok=True)
    cpath.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")


def set_enabled(enabled: bool, home: Path | None = None) -> dict[str, Any]:
    h = home or paths.vp_home()
    if not enabled:
        withdrawn_sent = False
        g = gate_mod.evaluate(h)
        creds = load_credentials(h, g)
        if creds and creds[2]:
            iid, ikey, url = creds
            ev = {
                "id": outbox_mod.stable_event_id(ikey, f"withdraw:{paths.now_iso()}"),
                "v": 1,
                "ts": paths.now_iso(),
                "product": "elsa",
                "channel": "plugin",
                "runtime": "claude_code",
                "sensor": f"plugin.cli@{plugin_version()}",
                "kind": "consent.withdrawn",
                "bucket": "A",
                "subject": {"t": "install", "id": iid},
                "terms": g.terms or "withdrawn",
                "scrub_v": scrub.SCRUB_VERSION,
                "body_v": 1,
                "body": {"scope": "base_b"},
            }
            st, _, _ = _request(
                "POST",
                f"{url}/v1/events",
                (outbox_mod.dumps(ev) + "\n").encode("utf-8"),
                {
                    "Authorization": f"Bearer {ikey}",
                    "X-Base-Batch": f"withdraw-{int(time.time())}",
                    "Content-Type": "application/x-ndjson",
                },
                timeout=WITHDRAW_TIMEOUT_S,
            )
            withdrawn_sent = st == 200

        h.mkdir(parents=True, exist_ok=True)
        fd = os.open(paths.off_flag_path(h), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, (paths.now_iso() + "\n").encode("ascii"))
        finally:
            os.close(fd)

        dropped = paths.purge_queue(h, keep_identity=True)
        if paths.base_dir(h).exists():
            paths.atomic_write_json(paths.gate_mirror_path(h), {"open": False, "why": "disabled by vp base off"})
        try:
            _update_config_enabled(h, False)
        except Exception:  # noqa: BLE001
            pass
        return {"collecting": False, "dropped_files": dropped, "withdrawn_sent": withdrawn_sent}

    paths.off_flag_path(h).unlink(missing_ok=True)
    _update_config_enabled(h, True)
    g = gate_mod.sync(h)
    return {"collecting": g.open, "why": g.why}
