"""Manage approved recording exports separately from working renders and stage outputs."""
from __future__ import annotations

import ctypes
import itertools
import os
import shutil
import stat
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING, Any

from yaml import YAMLError

from .errors import VPError
from .io import read_yaml, sha256_file, write_yaml
from .manifest import check_fresh, read_manifest
from .paths import Job
from .status import Status

if TYPE_CHECKING:
    from .ctx import Ctx


def filename(title: str, number: int = 1) -> str:
    clean = unicodedata.normalize("NFC", title)
    clean = "".join(" " if c in "/:" or unicodedata.category(c) in ("Cc", "Cs")
                    else c for c in clean)
    stem = " ".join(clean.split()).lstrip(". ").rstrip(". ") or "Video"
    suffix = (f" {number}" if number > 1 else "") + ".mp4"
    # Leave room even if the filesystem decomposes accents, and never split a code point.
    size = len(suffix)
    for index, c in enumerate(stem):
        size += len(unicodedata.normalize("NFD", c).encode("utf-8"))
        if size > 255:
            stem = stem[:index].rstrip(". ")
            break
    return stem + suffix


def _identity(path: Path) -> os.stat_result | None:
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    return st if stat.S_ISREG(st.st_mode) else None


def _fingerprint(st: os.stat_result) -> list[int | None]:
    return [st.st_dev, st.st_ino, st.st_mtime_ns, getattr(st, "st_birthtime_ns", None)]


def _owned(path: Path, record: dict) -> bool:
    before = _identity(path)
    if before is None or _fingerprint(before) != record.get("file"):
        return False
    try:
        digest = sha256_file(path, missing_ok=False)
    except (FileNotFoundError, VPError):
        return False
    after = _identity(path)
    return (digest == record.get("sha256") and after is not None
            and (after.st_dev, after.st_ino, after.st_ctime_ns) ==
            (before.st_dev, before.st_ino, before.st_ctime_ns))


def _copy(src: Path, dst: Path) -> None:
    # clonefile creates an independent copy-on-write inode on APFS. Fall back to an independent
    # byte copy on other filesystems. The render itself is never hard-linked.
    if sys.platform == "darwin":
        clone = ctypes.CDLL(None).clonefile
        clone.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int)
        clone.restype = ctypes.c_int
        if clone(os.fsencode(src), os.fsencode(dst), 0) == 0:
            return
    shutil.copyfile(src, dst)


def _record(job: Job, item: str) -> dict:
    path = job.finished_state(item)
    if path.is_symlink() or path.parent.resolve() != path.parent:
        return {}
    doc = read_yaml(path, default={})
    return doc if isinstance(doc, dict) else {}


def _path(job: Job, record: dict) -> Path | None:
    name = record.get("name")
    if (isinstance(name, str) and name.endswith(".mp4") and not name.startswith(".")
            and Path(name).name == name and "\0" not in name):
        return job.root / name
    return None


def save(job: Job, item: str, title: str, digest: str) -> Path:
    """Atomically install verified bytes under the final title while holding the job lock."""
    from ..transcribe import guard_inputs

    state = job.finished_state(item)
    guard_inputs(job, state)
    if state.is_symlink() or state.parent.resolve() != state.parent:
        raise VPError("data", f"{state.name} must stay inside the item's working folder")
    record = _record(job, item)
    old = _path(job, record)
    sources = {p.resolve() for p in (job.source_video, job.source_srt, job.source_words)}
    if old in sources:
        old = None  # even an earlier export is no longer ours to replace if it became an input
    same_title = record.get("title") == title
    if old is not None and same_title and record.get("sha256") == digest and _owned(old, record):
        return old

    with tempfile.TemporaryDirectory(prefix=".vp-finished-", dir=job.root) as work:
        staged = Path(work) / "video.mp4"
        _copy(job.render_mp4(item), staged)
        if sha256_file(staged, missing_ok=False) != digest:
            raise VPError("data", f"{item}: render changed while copying the finished video")
        with staged.open("rb") as f:
            os.fsync(f.fileno())
        st = staged.stat()  # record our inode, not a replacement that appeared after install
        if old is not None and same_title and _owned(old, record):
            # Keep this item's existing collision suffix. Recheck ownership after the copy.
            os.replace(staged, old)
            dest = old
        else:
            for number in itertools.count(1):
                dest = job.root / filename(title, number)
                if dest in sources:
                    continue
                if old == dest and _owned(dest, record):
                    os.replace(staged, dest)  # the new title sanitizes to the same name
                    break
                try:
                    # Publish with no-clobber semantics, including case aliases and symlinks.
                    # This link is to the *independent copy*, whose temp name goes away.
                    os.link(staged, dest)
                except FileExistsError:
                    continue
                break
    write_yaml(state, {"name": dest.name, "title": title, "sha256": digest,
                       "file": _fingerprint(st)})
    # A title change may move the finished file. Do not touch an edited/replaced old file.
    if old is not None and old != dest and _owned(old, record):
        old.unlink()
    return dest


def predates_exports(job: Job, item: str) -> bool:
    """An item of a job reported by an engine that made no finished files, unchanged since then."""
    if job.finished_state(item).is_file():
        return False
    report, meta = read_manifest(job, "S11"), read_manifest(job, "S6b", item)
    return bool(report and meta and str(meta.get("finished_at")) <= str(report.get("finished_at")))


def checked_digest(ctx: Ctx) -> str | None:
    """Digest of the current working bytes accepted by both recording render stages."""
    from ..steps import s5_render, s5v_visual

    job, item = ctx.job, ctx.item
    status = Status(job)
    if any((status.last(stage, item) or {}).get("state") != "done" for stage in ("S5", "S5v")):
        return None
    s5, visual = (check_fresh(step, ctx) for step in (s5_render.STEP, s5v_visual.STEP))
    if not s5.fresh or not visual.fresh:
        return None
    outputs = s5.manifest["outputs"]
    key = job.rel(job.render_mp4(item))
    digest = outputs.get(key)
    if not digest or visual.inputs.get(key) != digest:
        return None
    path = s5v_visual.visual_yaml(job, item)
    if job.rel(path) not in visual.manifest["outputs"]:
        return None
    verdict = read_yaml(path, default={})
    if (not isinstance(verdict, dict) or verdict.get("ok") is not True
            or (verdict.get("mp4_verification") or {}).get("status") != "passed"
            or s5_render.saved_caption_failure(job, item, outputs)):
        return None
    return digest


def current_paths(job: Job, config: dict[str, Any] | None = None) -> dict[str, str]:
    """Read-only. A copy may remain on disk after a failure, but is no longer current."""
    try:
        return _current_paths(job, config)
    except (OSError, VPError, YAMLError, ValueError, TypeError):
        return {}  # unavailable or changing evidence is not proof of a current file


def _current_paths(job: Job, config: dict[str, Any] | None) -> dict[str, str]:
    from ..steps._package import item_meta
    from . import runner

    records = {it: _record(job, it) for it in job.items() or []}
    if not any(records.values()):
        return {}
    with runner._without_progress_writes(job):
        plan = runner.plan(job, config=config, through="S6b")["steps"]
        cfg = runner._recording_route(job, runner.prepare_config(job, config, read_only=True))
        ctx = runner.make_ctx(job, cfg)
        status = Status(job)
        out = {}
        for row in plan:
            if row["stage"] != "S6b" or not row["fresh"] or any(
                    row[k] for k in ("blocked", "blocked_by_gate", "pending_inputs")):
                continue
            item = row["item"]
            record = records.get(item) or {}
            path = _path(job, record)
            digest = record.get("sha256")
            if (path is not None and digest and (status.last("S6b", item) or {}).get("state") == "done"
                    and checked_digest(ctx.for_item(item)) == digest
                    and item_meta(job, item)["title"] == record.get("title") and _owned(path, record)):
                out[item] = str(path)
        return out
