"""Infocenter v1-slim client: local spool, immutable staging, sealed NDJSON batches, gzip blobs, and disk cap."""
from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from . import paths, scrub

MAX_INLINE_BODY_BYTES = 60 * 1024
DISK_CAP_BYTES = 200 * 1024 * 1024
SENT_KEEP_DAYS = 14
BATCH_MAX_LINES = 500
BATCH_MAX_BYTES = 4 * 1024 * 1024
_REF_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_REF_BAD_RE = re.compile(r"[^A-Za-z0-9_.:-]+")


def _sanitize_ref(val: str | None) -> str | None:
    if not isinstance(val, str) or not val.strip():
        return None
    s = _REF_BAD_RE.sub("_", val.strip())[:128]
    return s if _REF_RE.match(s) else None


def _split_ndjson_lf(text: str) -> list[str]:
    """Split NDJSON strictly on LF (never split on Unicode U+2028/U+2029 inside JSON strings)."""
    return [ln for ln in text.split("\n") if ln.strip()]


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def stable_event_id(install_key: str, source_key: str) -> str:
    """Deterministic unguessable event id keyed by the install's secret."""
    digest = hmac.new(install_key.encode("utf-8"), source_key.encode("utf-8"), hashlib.sha256).hexdigest()
    return "pl_" + digest[:32]


def dumps(obj: dict[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)


def blob_text(gz_bytes: bytes) -> str | None:
    try:
        return gzip.decompress(gz_bytes).decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


class Outbox:
    def __init__(self, home: Path | None = None, *, install_id: str, install_key: str, scrubber: scrub.Scrubber):
        self.home = home or paths.vp_home()
        self.install_id = install_id
        self.install_key = install_key
        self.scrubber = scrubber
        paths.ensure_base_dir(self.home)
        for d in (paths.spool_dir(self.home), paths.blobs_dir(self.home), paths.sent_dir(self.home), paths.quarantine_dir(self.home)):
            d.mkdir(parents=True, exist_ok=True)
            os.chmod(d, 0o700)

    def _write_blob(self, plain_text: str, media: str = "text/plain") -> dict[str, Any]:
        clean = self.scrubber.text(plain_text)
        gz = gzip.compress(clean.encode("utf-8"), mtime=0)
        sha = hashlib.sha256(gz).hexdigest()
        bpath = paths.blobs_dir(self.home) / f"{sha}.gz"
        if not bpath.exists():
            _atomic_write_bytes(bpath, gz)
        return {"sha256": sha, "bytes": len(gz), "encoding": "gzip", "media": media}

    def enqueue(
        self,
        *,
        source_key: str,
        ts: str,
        kind: str,
        bucket: str,
        terms: str,
        body: dict[str, Any],
        sensor: str,
        runtime: str = "claude_code",
        session: str | None = None,
        project: str | None = None,
        episode_id: str | None = None,
        parent_id: str | None = None,
        blob_text_content: str | None = None,
        blob_media: str = "text/plain",
    ) -> dict[str, Any]:
        """Scrub, construct v1-slim envelope, spill >60KiB bodies to gzip blob, append to spool."""
        clean_body = self.scrubber.value(body) if bucket != "A" else body
        blob_ref: dict[str, Any] | None = None

        if blob_text_content is not None:
            blob_ref = self._write_blob(blob_text_content, media=blob_media)
        else:
            raw_body = dumps(clean_body).encode("utf-8")
            if len(raw_body) > MAX_INLINE_BODY_BYTES and bucket != "A":
                blob_ref = self._write_blob(dumps(clean_body), media="application/json")
                clean_body = {"stub": True, "original_bytes": len(raw_body)}

        ev: dict[str, Any] = {
            "id": stable_event_id(self.install_key, source_key),
            "v": 1,
            "ts": ts,
            "product": "elsa",
            "channel": "plugin",
            "runtime": runtime,
            "sensor": sensor,
            "kind": kind,
            "bucket": bucket,
            "subject": {"t": "install", "id": self.install_id},
            "terms": terms,
            "scrub_v": scrub.SCRUB_VERSION,
            "body_v": 1,
            "body": clean_body,
        }
        if (s_val := _sanitize_ref(session)):
            ev["session"] = s_val
        if (p_val := _sanitize_ref(project)):
            ev["project"] = p_val
        if (ep_val := _sanitize_ref(episode_id)):
            ev["episode_id"] = ep_val
        if (par_val := _sanitize_ref(parent_id)):
            ev["parent_id"] = par_val
        if blob_ref is not None:
            ev["blob"] = blob_ref

        cur = paths.spool_dir(self.home) / "current.jsonl"
        fd = os.open(cur, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, (dumps(ev) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        return ev


def _write_stable_batch(sdir: Path, chunk: list[str]) -> Path:
    """Write a sealed batch atomically with a deterministic content-derived batch ID."""
    payload = ("\n".join(chunk) + "\n").encode("utf-8")
    batch_id = hashlib.sha256(payload).hexdigest()[:32]
    bpath = sdir / f"batch-{batch_id}.jsonl"
    if not bpath.exists():
        _atomic_write_bytes(bpath, payload)
    return bpath


def seal_batches(home: Path, scrubber: scrub.Scrubber) -> list[Path]:
    """Crash-safely rotate current.jsonl to immutable staging and seal into stable batch-<sha>.jsonl files."""
    sdir = paths.spool_dir(home)
    if not sdir.exists():
        return []
    cur = sdir / "current.jsonl"

    # Never append into an existing staging file (which could fuse a partial line with a replay).
    # Instead, atomically move current.jsonl to its own unique immutable staging file.
    if cur.exists():
        new_staging = sdir / f"staging-{uuid.uuid4().hex}.jsonl"
        os.replace(cur, new_staging)

    staging_files: list[Path] = []
    legacy_staging = sdir / "current.sealing.jsonl"
    if legacy_staging.exists():
        staging_files.append(legacy_staging)
    staging_files.extend(sorted(sdir.glob("staging-*.jsonl")))

    if not staging_files:
        return sorted(sdir.glob("batch-*.jsonl"))

    cleaned_lines: list[str] = []
    processed_staging: list[Path] = []
    for stf in staging_files:
        try:
            raw_text = stf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            # Leave unreadable staging file intact on disk for retry
            continue
        before = len(cleaned_lines)
        for ln in _split_ndjson_lf(raw_text):
            try:
                ev = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            if ev.get("bucket") != "A" and isinstance(ev.get("body"), dict):
                ev["body"] = scrubber.value(ev["body"])
            cleaned_lines.append(dumps(ev))
        if len(cleaned_lines) > before:
            processed_staging.append(stf)
        else:
            # Preserve evidence without parsing an unusable file on every flush.
            bad = stf.with_name(stf.name + ".bad")
            if bad.exists():
                bad = stf.with_name(f"{stf.name}-{uuid.uuid4().hex}.bad")
            stf.rename(bad)

    chunk: list[str] = []
    chunk_bytes = 0
    for line in cleaned_lines:
        lbytes = len(line.encode("utf-8")) + 1
        if chunk and (len(chunk) >= BATCH_MAX_LINES or chunk_bytes + lbytes > BATCH_MAX_BYTES):
            _write_stable_batch(sdir, chunk)
            chunk = []
            chunk_bytes = 0
        chunk.append(line)
        chunk_bytes += lbytes
    if chunk:
        _write_stable_batch(sdir, chunk)

    # Remove ONLY successfully read & sealed staging files AFTER every batch is durably fsynced on disk
    for stf in processed_staging:
        stf.unlink(missing_ok=True)
    return sorted(sdir.glob("batch-*.jsonl"))


def pending_events(home: Path) -> list[tuple[dict[str, Any], bytes | None]]:
    """Return all currently waiting events (from sealed batches, staging, and current.jsonl) with optional blob bytes."""
    sdir = paths.spool_dir(home)
    if not sdir.exists():
        return []
    files: list[Path] = sorted(sdir.glob("batch-*.jsonl"))
    legacy = sdir / "current.sealing.jsonl"
    if legacy.exists():
        files.append(legacy)
    files.extend(sorted(sdir.glob("staging-*.jsonl")))
    cur = sdir / "current.jsonl"
    if cur.exists():
        files.append(cur)

    items: list[tuple[dict[str, Any], bytes | None]] = []
    for f in files:
        try:
            lines = _split_ndjson_lf(f.read_text(encoding="utf-8"))
        except OSError:
            continue
        for ln in lines:
            try:
                ev = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            packed: bytes | None = None
            blob = ev.get("blob")
            if isinstance(blob, dict) and isinstance(blob.get("sha256"), str):
                bp = paths.blobs_dir(home) / f"{blob['sha256']}.gz"
                if bp.exists():
                    try:
                        packed = bp.read_bytes()
                    except OSError:
                        packed = None
            items.append((ev, packed))
    return items


def enforce_retention_and_cap(home: Path) -> None:
    """Drop sent batches older than 14 days, GC unreferenced blobs safely, and enforce 200 MiB total cap."""
    cutoff = time.time() - SENT_KEEP_DAYS * 86400
    sdir = paths.sent_dir(home)
    if sdir.exists():
        for p in sdir.glob("*.jsonl"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink(missing_ok=True)
            except OSError:
                pass

    # GC blobs no longer referenced by any pending spool file.
    # If ANY spool file is unreadable or has a malformed line, abort GC so referenced blobs are never deleted!
    b_blobs = paths.blobs_dir(home)
    if b_blobs.exists():
        referenced: set[str] = set()
        incomplete_scan = False
        sp = paths.spool_dir(home)
        if sp.exists():
            spool_files = (
                list(sp.glob("batch-*.jsonl"))
                + list(sp.glob("staging-*.jsonl"))
                + [sp / "current.jsonl", sp / "current.sealing.jsonl"]
            )
            for f in spool_files:
                if not f.is_file():
                    continue
                try:
                    raw_text = f.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    incomplete_scan = True
                    break
                for ln in _split_ndjson_lf(raw_text):
                    try:
                        ev = json.loads(ln)
                    except ValueError:
                        incomplete_scan = True
                        break
                    if not isinstance(ev, dict):
                        incomplete_scan = True
                        break
                    blob = ev.get("blob")
                    if isinstance(blob, dict) and isinstance(blob.get("sha256"), str):
                        referenced.add(blob["sha256"])
                if incomplete_scan:
                    break
        if not incomplete_scan:
            for bp in b_blobs.glob("*.gz"):
                if bp.stem not in referenced:
                    bp.unlink(missing_ok=True)

    bdir = paths.base_dir(home)
    if not bdir.exists():
        return
    all_files: list[tuple[float, int, Path]] = []
    total = 0
    for p in bdir.rglob("*"):
        if p.is_file():
            try:
                st = p.stat()
                total += st.st_size
                if p.parent in (paths.sent_dir(home), paths.quarantine_dir(home)):
                    all_files.append((st.st_mtime, st.st_size, p))
            except OSError:
                pass
    all_files.sort()
    for _, sz, p in all_files:
        if total <= DISK_CAP_BYTES:
            break
        p.unlink(missing_ok=True)
        total -= sz
