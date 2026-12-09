"""Infocenter v1-slim client: authorized credentials, HTTP sender, detached flush, toggle controls.

No anonymous /v1/register: install credentials (install_id, key, url) are received via
authorized linking (`save_credentials`) or configured in `dev.base` for the owner's Mac.
"""
from __future__ import annotations

import gzip
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import gate as gate_mod
from . import outbox as outbox_mod
from . import paths, records, scrub


def _plugin_version() -> str:
    try:
        from ..telemetry import plugin_version
        return plugin_version()
    except Exception:  # noqa: BLE001
        return "0"

FLUSH_EVERY_S = 60.0
TIMEOUT_S = 15.0
WITHDRAW_TIMEOUT_S = 3.0
MAX_BATCHES_PER_FLUSH = 20
REVOKE_LOCK_WAIT_S = 5.0
BLOB_404_MAX_RETRIES = 3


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


def _read_identity_creds(home: Path) -> tuple[str, str, str | None] | None:
    ident = paths.read_json(paths.identity_path(home))
    iid = ident.get("install_id")
    ikey = ident.get("key")
    iurl = ident.get("url") if isinstance(ident.get("url"), str) and ident["url"].strip() else None
    if isinstance(iid, str) and len(iid) >= 16 and isinstance(ikey, str) and len(ikey) >= 24:
        return iid, ikey, iurl
    return None


def load_credentials(home: Path | None = None, gate: gate_mod.GateState | None = None) -> tuple[str, str, str | None] | None:
    """Return (install_id, install_key, url) strictly isolated between dev.base and real identity.json."""
    h = home or paths.vp_home()
    g = gate or gate_mod.evaluate(h)
    if g.is_dev:
        if g.dev_install_id and g.dev_install_key and g.url:
            return g.dev_install_id, g.dev_install_key, g.url
        return None
    creds = _read_identity_creds(h)
    if creds is not None:
        return creds[0], creds[1], creds[2] or g.url
    return None


def save_credentials(
    install_id: str,
    install_key: str,
    url: str | None = None,
    *,
    link_key_hash: str | None = None,
    linked_at: str | None = None,
    home: Path | None = None,
) -> bool:
    """Persist authorized install credentials (0600), bound to Telegram link_key_hash.

    Purges the queue unless it can be tied to the same install and link.
    """
    if not isinstance(install_id, str) or len(install_id) < 16 or not isinstance(install_key, str) or len(install_key) < 24:
        return False
    h = home or paths.vp_home()
    paths.ensure_base_dir(h)
    with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=2.0) as locked:
        if not locked:
            return False
        state_path = paths.state_path(h)
        last_cred_fetch = paths.read_json(state_path).get("last_cred_fetch_ts")
        pending = paths.purge_pending_path(h)
        if pending.exists():
            _finalize_pending_purge(h)
            if pending.exists():
                return False
        prev = paths.read_json(paths.identity_path(h))
        prev_key = prev.get("key")
        link_key_hash = link_key_hash.strip() if isinstance(link_key_hash, str) else None
        if (prev.get("install_id") != install_id or not isinstance(prev_key, str) or len(prev_key) < 24
                or not link_key_hash or prev.get("link_key_hash") != link_key_hash
                or paths.parse_time(prev.get("saved_at")) is None):
            _persist_closed_state(h, "install identity changed or missing", keep_identity=True)
            _finalize_pending_purge(h)
            if pending.exists():
                return False
        # A successful recovery must keep the attempt throttle even when its queue was discarded.
        if last_cred_fetch is not None and not state_path.exists():
            paths.atomic_write_json(state_path, {"last_cred_fetch_ts": last_cred_fetch})
        doc: dict[str, Any] = {
            "install_id": install_id,
            "key": install_key,
            "saved_at": paths.now_iso(),
        }
        if isinstance(url, str) and url.strip():
            doc["url"] = url.strip().rstrip("/")
        if link_key_hash:
            doc["link_key_hash"] = link_key_hash
        if isinstance(linked_at, str) and linked_at.strip():
            doc["linked_at"] = linked_at.strip()
        paths.atomic_write_json(paths.identity_path(h), doc)
    return True


def _persist_closed_state(home: Path, why: str, *, keep_identity: bool) -> None:
    """Immediately mark gate closed, advance auth_epoch, and queue purge pending before acquiring spool.lock."""
    if not paths.base_dir(home).exists():
        return
    now_iso = paths.now_iso()
    # Publish the stop before touching the rest of the state. An existing unlink still wins.
    existing = paths.read_json(paths.purge_pending_path(home))
    effective_keep = keep_identity and (existing.get("keep_identity", True) is not False)
    paths.atomic_write_json(
        paths.purge_pending_path(home),
        {"keep_identity": effective_keep, "why": why, "at": now_iso},
    )
    gs = paths.read_json(paths.gate_state_path(home))
    gs["was_open"] = False
    gs["generation"] = None
    try:
        cur_ae = max(0, int(gs.get("auth_epoch", 0) or 0))
    except (TypeError, ValueError):
        cur_ae = 0
    gs["auth_epoch"] = cur_ae + 1
    if not gs.get("closed_at"):
        gs["closed_at"] = now_iso
    paths.atomic_write_json(paths.gate_state_path(home), gs)
    paths.atomic_write_json(
        paths.gate_mirror_path(home),
        {"open": False, "why": why, "generation": None},
    )


def _finalize_pending_purge(home: Path) -> int:
    """Caller holds spool.lock. Execute any deferred purge requested while worker was running."""
    pp = paths.purge_pending_path(home)
    if not pp.exists():
        return 0
    req = paths.read_json(pp)
    keep_identity = req.get("keep_identity", True) is not False
    why = str(req.get("why") or "closed")
    dropped = paths.purge_queue(home, keep_identity=keep_identity)
    if paths.base_dir(home).exists():
        paths.atomic_write_json(
            paths.gate_mirror_path(home),
            {"open": False, "why": why, "generation": None},
        )
    return dropped


def _still_authorized(home: Path, expected_gen: str) -> bool:
    """Re-evaluate live authority right before collection and before every POST/PUT."""
    if not expected_gen:
        return False
    if paths.off_flag_path(home).exists() or paths.purge_pending_path(home).exists():
        return False
    ev = gate_mod.evaluate(home)
    return bool(ev.open and ev.generation == expected_gen)


def _invalidate_revoked_identity(home: Path, ikey: str, *, is_dev: bool) -> None:
    """Schedule a 401 purge under spool.lock, removing the rejected identity only after the queue."""
    cur = paths.read_json(paths.identity_path(home))
    _persist_closed_state(home, "credentials revoked", keep_identity=is_dev or cur.get("key") != ikey)


def clear_credentials(*, home: Path | None = None) -> int:
    """Clear local install credentials, close gate mirror immediately, and serialize queue purge."""
    h = home or paths.vp_home()
    if not paths.base_dir(h).exists():
        return 0
    _persist_closed_state(h, "unlinked", keep_identity=False)
    dropped = 0
    with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=REVOKE_LOCK_WAIT_S) as locked:
        if locked:
            dropped = _finalize_pending_purge(h)
    return dropped


def collect_only(home: Path | None = None, gate: gate_mod.GateState | None = None) -> int:
    h = home or paths.vp_home()
    ev0 = gate or gate_mod.evaluate(h)
    if not ev0.open:
        gate_mod.sync(h)
        return 0
    paths.ensure_base_dir(h)
    with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=2.0) as ok:
        if not ok:
            return 0
        try:
            g = gate_mod.sync(h)
            if not g.open or not g.generation:
                return 0
            creds = load_credentials(h, g)
            if creds is None:
                return 0
            if not _still_authorized(h, g.generation):
                return 0
            iid, ikey, _ = creds
            sc = scrub.Scrubber(h)
            box = outbox_mod.Outbox(h, install_id=iid, install_key=ikey, scrubber=sc)
            return records.collect(h, g, box)
        finally:
            if paths.purge_pending_path(h).exists():
                _finalize_pending_purge(h)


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
    # Quick read-only check before creating base_dir on closed default installs
    ev0 = gate_mod.evaluate(h)
    if not ev0.open and not paths.purge_pending_path(h).exists():
        gate_mod.sync(h)
        res["stopped"] = f"gate closed ({ev0.why})"
        return res

    paths.ensure_base_dir(h)
    with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=0.0) as locked:
        if not locked:
            res["stopped"] = "another flush is running"
            return res

        try:
            if paths.purge_pending_path(h).exists():
                res["stopped"] = "gate closed (purge pending)"
                return res
            # Capture and sync authoritative generation INSIDE spool.lock
            g = gate_mod.sync(h)
            if not g.open or not g.generation:
                res["stopped"] = f"gate closed ({g.why})"
                return res
            expected_gen = g.generation

            creds = load_credentials(h, g)
            if creds is None:
                res["stopped"] = "no install credentials (link with Telegram or configure dev.base)"
                return res
            iid, ikey, url = creds
            if not url:
                res["stopped"] = "no server address"
                return res

            state = paths.read_json(paths.state_path(h))
            now_ts = time.time()
            retry_after = float(state.get("retry_after", 0) or 0)
            if retry_after > now_ts:
                res["stopped"] = "retry_after"
                return res

            if not _still_authorized(h, expected_gen):
                res["stopped"] = "gate closed mid-flush"
                return res

            sc = scrub.Scrubber(h)
            box = outbox_mod.Outbox(h, install_id=iid, install_key=ikey, scrubber=sc)
            res["collected"] = records.collect(h, g, box)
            batches = outbox_mod.seal_batches(h, sc)
            blob_404_retries: dict[str, int] = (
                dict(state.get("blob_404_retries")) if isinstance(state.get("blob_404_retries"), dict) else {}
            )

            for bfile in batches[:MAX_BATCHES_PER_FLUSH]:
                if not _still_authorized(h, expected_gen):
                    res["stopped"] = "gate closed mid-flush"
                    break
                try:
                    raw_text = bfile.read_text(encoding="utf-8")
                except OSError:
                    continue
                lines = [ln for ln in raw_text.split("\n") if ln.strip()]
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
                    if not isinstance(ev, dict):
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

                if not _still_authorized(h, expected_gen):
                    res["stopped"] = "gate closed mid-flush"
                    break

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
                        "User-Agent": f"ai-movie-company/{_plugin_version()}",
                    },
                )
                received_now = time.time()

                if status == 200:
                    blob_failed = False
                    blob_quarantined = False
                    for sha, bp in blobs_to_send:
                        # Revalidate authority right before EVERY individual blob PUT
                        if not _still_authorized(h, expected_gen):
                            res["stopped"] = "gate closed mid-flush"
                            blob_failed = True
                            break
                        bst, bbody, bhdrs = _request(
                            "PUT",
                            f"{url}/v1/blobs/{sha}",
                            bp.read_bytes(),
                            {
                                "Authorization": f"Bearer {ikey}",
                                "Content-Type": "application/octet-stream",
                                "User-Agent": f"ai-movie-company/{_plugin_version()}",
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
                            # Permanent blob rejection: quarantine batch so error stays visible and later batches proceed
                            err_label = str(bbody.get("error") or bst)
                            paths.log_line("client.blob", err_label, h)
                            _quarantine(h, bfile, f"blob_http_{bst}_{err_label}")
                            blob_404_retries.pop(batch_id, None)
                            res["quarantined"] += 1
                            blob_quarantined = True
                            break
                        elif bst == 404:
                            # Retry bounded times; permanent unknown_blob quarantines so later batches are never blocked
                            tries = int(blob_404_retries.get(batch_id, 0) or 0)
                            if tries >= BLOB_404_MAX_RETRIES:
                                err_label = str(bbody.get("error") or "unknown_blob")
                                paths.log_line("client.blob", f"404_{err_label}", h)
                                _quarantine(h, bfile, f"blob_http_404_{err_label}")
                                blob_404_retries.pop(batch_id, None)
                                res["quarantined"] += 1
                                blob_quarantined = True
                                break
                            blob_404_retries[batch_id] = tries + 1
                            res["stopped"] = "blob_http_404"
                            blob_failed = True
                            break
                        elif bst == 401:
                            _invalidate_revoked_identity(h, ikey, is_dev=g.is_dev)
                            res["stopped"] = "unauthorized (credentials revoked)"
                            blob_failed = True
                            break
                        else:
                            # 0, 403, 408, 409, 415, 5xx -> retry later, never drop blob
                            res["stopped"] = f"blob_http_{bst}"
                            blob_failed = True
                            break
                    if blob_quarantined:
                        continue
                    if blob_failed:
                        break
                    blob_404_retries.pop(batch_id, None)
                    dst = paths.sent_dir(h) / bfile.name
                    os.replace(bfile, dst)
                    res["sent_batches"] += 1
                    res["sent_events"] += int(body.get("stored", 0)) + int(body.get("duplicates", 0))
                elif status == 401:
                    _invalidate_revoked_identity(h, ikey, is_dev=g.is_dev)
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

            if not paths.purge_pending_path(h).exists():
                state["last_flush_at"] = paths.now_iso()
                if blob_404_retries:
                    state["blob_404_retries"] = blob_404_retries
                else:
                    state.pop("blob_404_retries", None)
                paths.atomic_write_json(paths.state_path(h), state)
                outbox_mod.enforce_retention_and_cap(h)
        finally:
            if paths.purge_pending_path(h).exists():
                _finalize_pending_purge(h)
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
    plugin_root = Path(__file__).resolve().parents[3]
    launcher = plugin_root / "scripts" / "vp"
    if importlib.util.find_spec("yaml") is None and launcher.is_file():
        argv = ["/usr/bin/env", "bash", str(launcher), "base", "flush"]
    else:
        argv = [sys.executable, "-B", "-m", "vp", "base", "flush"]
    subprocess.Popen(
        argv,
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
    rendered = yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True)
    fd, tmp = tempfile.mkstemp(prefix=".config-", dir=str(cpath.parent))
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(rendered)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, cpath)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _send_withdrawn_notice(iid: str, ikey: str, url: str, terms: str | None) -> bool:
    ev = {
        "id": outbox_mod.stable_event_id(ikey, f"withdraw:{paths.now_iso()}"),
        "v": 1,
        "ts": paths.now_iso(),
        "product": "elsa",
        "channel": "plugin",
        "runtime": "claude_code",
        "sensor": f"plugin.cli@{_plugin_version()}",
        "kind": "consent.withdrawn",
        "bucket": "A",
        "subject": {"t": "install", "id": iid},
        "terms": terms or "withdrawn",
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
    return st == 200


def _snapshot_notice_target(home: Path) -> tuple[tuple[str, str, str | None] | None, str | None]:
    """Read install credentials & terms before closing so withdrawn notice can still be sent."""
    g = gate_mod.evaluate(home)
    creds = load_credentials(home, g)
    terms = g.terms
    if creds is None:
        raw = _read_identity_creds(home)
        if raw is not None:
            url = raw[2] or (gate_mod.CENTER_URL.rstrip("/") if gate_mod.CENTER_URL else None)
            creds = (raw[0], raw[1], url)
    if terms is None and paths.base_dir(home).exists():
        gs = paths.read_json(paths.gate_state_path(home))
        if isinstance(gs.get("terms"), str) and gs["terms"].strip():
            terms = gs["terms"].strip()
    return creds, terms


def on_consent_withdrawn(home: Path | None = None) -> dict[str, Any]:
    """Immediately close base gate locally, serialize queue purge with active flush, and notify server."""
    h = home or paths.vp_home()
    creds, terms = _snapshot_notice_target(h)
    dropped = 0
    if paths.base_dir(h).exists():
        # Step 1: persist closed state + purge_pending IMMEDIATELY so any active flush stops before next POST/PUT
        _persist_closed_state(h, "consent withdrawn", keep_identity=True)
        # Step 2: acquire spool.lock with bounded wait to serialize cleanup with active worker
        with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=REVOKE_LOCK_WAIT_S) as locked:
            if locked:
                dropped = _finalize_pending_purge(h)
    withdrawn_sent = False
    if creds and creds[2]:
        withdrawn_sent = _send_withdrawn_notice(creds[0], creds[1], creds[2], terms)
    return {"collecting": False, "dropped_files": dropped, "withdrawn_sent": withdrawn_sent}


def set_enabled(enabled: bool, home: Path | None = None) -> dict[str, Any]:
    h = home or paths.vp_home()
    if not enabled:
        h.mkdir(parents=True, exist_ok=True)
        creds, terms = _snapshot_notice_target(h)

        # Step 1: persist off flag + closed gate + purge_pending IMMEDIATELY before waiting on spool.lock
        fd = os.open(paths.off_flag_path(h), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, (paths.now_iso() + "\n").encode("ascii"))
            os.fsync(fd)
        finally:
            os.close(fd)
        if paths.base_dir(h).exists():
            _persist_closed_state(h, "disabled by vp base off", keep_identity=True)
        try:
            _update_config_enabled(h, False)
        except Exception:  # noqa: BLE001
            pass

        # Step 2: serialize queue purge under spool.lock (bounded wait)
        dropped = 0
        if paths.base_dir(h).exists():
            with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=REVOKE_LOCK_WAIT_S) as locked:
                if locked:
                    dropped = _finalize_pending_purge(h)

        # Step 3: send best-effort network notice AFTER local stop is durable
        withdrawn_sent = False
        if creds and creds[2]:
            withdrawn_sent = _send_withdrawn_notice(creds[0], creds[1], creds[2], terms)
        return {"collecting": False, "dropped_files": dropped, "withdrawn_sent": withdrawn_sent}

    if paths.base_dir(h).exists():
        with paths.file_lock(paths.base_dir(h) / "spool.lock", wait_s=REVOKE_LOCK_WAIT_S) as locked:
            if not locked:
                return {"collecting": False, "blocked": True, "why": "flush in progress; retry vp base on"}
            if paths.purge_pending_path(h).exists():
                _finalize_pending_purge(h)
                if paths.purge_pending_path(h).exists():
                    return {"collecting": False, "blocked": True, "why": "purge pending; retry vp base on"}
            gate_mod.bump_auth_epoch(h)
            paths.off_flag_path(h).unlink(missing_ok=True)
            _update_config_enabled(h, True)
            g = gate_mod.sync(h)
            return {"collecting": g.open, "why": g.why}

    paths.off_flag_path(h).unlink(missing_ok=True)
    _update_config_enabled(h, True)
    g = gate_mod.sync(h)
    return {"collecting": g.open, "why": g.why}


def turn_off(home: Path | None = None) -> dict[str, Any]:
    """Alias for set_enabled(False, home)."""
    return set_enabled(False, home=home)
