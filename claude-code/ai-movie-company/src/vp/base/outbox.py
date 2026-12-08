"""Infocenter v1-slim client: local spool, sealed NDJSON batches, gzip blobs, and disk cap."""
from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

from . import paths, scrub

MAX_INLINE_BODY_BYTES = 60 * 1024
DISK_CAP_BYTES = 200 * 1024 * 1024
SENT_KEEP_DAYS = 14
BATCH_MAX_LINES = 500


def stable_event_id(install_key: str, source_key: str) -> str:
    """Deterministic unguessable event id keyed by the install's secret."""
    digest = hmac.new(install_key.encode("utf-8"), source_key.encode("utf-8"), hashlib.sha256).hexdigest()
    return "pl_" + digest[:32]


def dumps(obj: dict[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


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
            fd = os.open(bpath, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            try:
                os.write(fd, gz)
            finally:
                os.close(fd)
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
        if session:
            ev["session"] = session[:128]
        if project:
            ev["project"] = project[:128]
        if episode_id:
            ev["episode_id"] = episode_id[:128]
        if parent_id:
            ev["parent_id"] = parent_id[:128]
        if blob_ref is not None:
            ev["blob"] = blob_ref

        cur = paths.spool_dir(self.home) / "current.jsonl"
        fd = os.open(cur, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, (dumps(ev) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        return ev


def seal_batches(home: Path, scrubber: scrub.Scrubber) -> list[Path]:
    """Re-scrub current.jsonl and seal into immutable batch-<uuid>.jsonl files."""
    sdir = paths.spool_dir(home)
    cur = sdir / "current.jsonl"
    if not cur.exists():
        return sorted(sdir.glob("batch-*.jsonl"))

    raw_lines = [ln for ln in cur.read_text(encoding="utf-8").splitlines() if ln.strip()]
    cur.unlink(missing_ok=True)

    # Re-scrub every queued event right before sealing so scrubber upgrades protect old queued items
    cleaned_lines: list[str] = []
    for ln in raw_lines:
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("bucket") != "A" and isinstance(ev.get("body"), dict):
            ev["body"] = scrubber.value(ev["body"])
        cleaned_lines.append(dumps(ev))

    for i in range(0, len(cleaned_lines), BATCH_MAX_LINES):
        chunk = cleaned_lines[i : i + BATCH_MAX_LINES]
        bpath = sdir / f"batch-{uuid.uuid4().hex}.jsonl"
        fd = os.open(bpath, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, ("\n".join(chunk) + "\n").encode("utf-8"))
        finally:
            os.close(fd)

    return sorted(sdir.glob("batch-*.jsonl"))


def pending_events(home: Path) -> list[tuple[dict[str, Any], bytes | None]]:
    """Return all currently waiting events (from sealed batches and current.jsonl) with optional blob bytes."""
    sdir = paths.spool_dir(home)
    if not sdir.exists():
        return []
    files = sorted(sdir.glob("batch-*.jsonl"))
    cur = sdir / "current.jsonl"
    if cur.exists():
        files.append(cur)

    items: list[tuple[dict[str, Any], bytes | None]] = []
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for ln in lines:
            if not ln.strip():
                continue
            try:
                ev = json.loads(ln)
            except ValueError:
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
    """Drop sent batches older than 14 days and enforce 200 MiB total cap."""
    cutoff = time.time() - SENT_KEEP_DAYS * 86400
    sdir = paths.sent_dir(home)
    if sdir.exists():
        for p in sdir.glob("*.jsonl"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink(missing_ok=True)
            except OSError:
                pass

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
