"""The agreed backlog of one project: wishes beyond the engine's own phases ("then a trailer too").

  projects todo list <folder> [--json]
  projects todo add  <folder> --text "..."     prints the id; the same open text reuses its id
  projects todo done <folder> <id>
  projects todo drop <folder> <id>

Stored only in `<job>/todo.json` (atomic write under `.todo.lock`). Local only: no field of it is
ever recorded in telemetry or sent over the Telegram link. Reading never fails: a file that is
broken, too big or a symlink gives an empty list marked `unreadable`, and a malformed row is
skipped. Before a write replaces such a file, its bytes are kept as `todo.broken-*.json`.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .core.errors import VPError
from .core.io import now_iso, write_json
from .core.paths import job_folder_for

FILE = "todo.json"
STATUSES = ("open", "done", "dropped")
MAX_TEXT = 200
MAX_OPEN = 50
MAX_ITEMS = 200
MAX_BYTES = 512 * 1024
_ID = re.compile(r"T([1-9][0-9]{0,8})")
_BIDI = frozenset(chr(n) for n in (*range(0x202A, 0x202F), *range(0x2066, 0x206A)))


def clean(value: Any) -> str:
    """One line: no control or direction-override characters, single spaces."""
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c
                   for c in str(value) if c not in _BIDI and unicodedata.category(c) != "Cs")
    return " ".join(text.split())


def _row(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    ident, text, status = raw.get("id"), raw.get("text"), raw.get("status")
    if not (isinstance(ident, str) and _ID.fullmatch(ident) and isinstance(text, str)
            and isinstance(status, str) and status in STATUSES):
        return None
    words = clean(text)
    if not words or len(words) > MAX_TEXT:
        return None
    stamps = {k: raw[k] for k in ("at", "changed") if isinstance(raw.get(k), str) and len(raw[k]) <= 40}
    return {"id": ident, "text": words, "status": status, **stamps}


def _read(path: Path) -> tuple[list[dict[str, Any]], int, bool]:
    """(rows, highest id ever given, the file is sound)."""
    if path.is_symlink():
        return [], 0, False
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return [], 0, True
    except OSError:
        return [], 0, False
    try:
        doc = json.loads(data) if len(data) <= MAX_BYTES else None
    except (ValueError, RecursionError):
        doc = None
    raw = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        return [], 0, False
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for one in raw:
        row = _row(one)
        if row is None or row["id"] in seen or len(rows) >= MAX_ITEMS:
            continue
        seen.add(row["id"])
        rows.append(row)
    last = doc.get("last")
    last = last if isinstance(last, int) and not isinstance(last, bool) and 0 <= last < 10**8 else 0
    return rows, max([last, *(int(r["id"][1:]) for r in rows)]), len(rows) == len(raw)


def read(folder: Path) -> dict[str, Any]:
    """{"items", "unreadable"}: `unreadable` means something in the file could not be used."""
    rows, _, sound = _read(Path(folder) / FILE)
    return {"items": rows, "unreadable": not sound}


@contextlib.contextmanager
def _locked(folder: Path) -> Iterator[None]:
    # Separate from job.lock: a wish must be recorded even while a run holds the job.
    fd = os.open(folder / ".todo.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _save(folder: Path, rows: list[dict[str, Any]], last: int, sound: bool) -> None:
    path = folder / FILE
    if not sound:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        os.replace(path, folder / f"todo.broken-{stamp}.json")
    while len(rows) > MAX_ITEMS:          # at most MAX_OPEN are open: forget the oldest closed row
        rows.remove(next(r for r in rows if r["status"] != "open"))
    write_json(path, {"last": last, "items": rows})


def add(folder: Path, text: str, at: str | None = None) -> tuple[str, bool]:
    words = clean(text)
    if not words:
        raise VPError("data", "the text is empty")
    if len(words) > MAX_TEXT:
        raise VPError("data", f"the text is longer than {MAX_TEXT} characters: say it shorter")
    with _locked(folder):
        rows, last, sound = _read(folder / FILE)
        opened = [r for r in rows if r["status"] == "open"]
        same = next((r for r in opened if r["text"] == words), None)
        if same:
            return same["id"], False
        if len(opened) >= MAX_OPEN:
            raise VPError("data", f"the project already has {MAX_OPEN} open items: close some first")
        ident = f"T{last + 1}"
        rows.append({"id": ident, "text": words, "status": "open", "at": at or now_iso()})
        _save(folder, rows, last + 1, sound)
        return ident, True


def close(folder: Path, ident: str, status: str, at: str | None = None) -> dict[str, Any]:
    ident = str(ident).strip().upper()
    with _locked(folder):
        rows, last, sound = _read(folder / FILE)
        row = next((r for r in rows if r["id"] == ident), None)
        if row is None:
            raise VPError("data", f"no item {clean(ident)[:20]} in this project's list")
        if row["status"] != status:
            row.update(status=status, changed=at or now_iso())
            _save(folder, rows, last, sound)
        return row


def job_of(path: str) -> Path:
    folder = job_folder_for(path)
    if not (folder / "request.yaml").is_file():
        raise VPError("data", f"not a job folder (no request.yaml): {folder}")
    return folder


def add_parser(sub: Any) -> None:
    td = sub.add_parser("todo", help="the agreed backlog of one project (local only)")
    act = td.add_subparsers(dest="todo", required=True)
    ls = act.add_parser("list")
    ls.add_argument("folder")
    ls.add_argument("--json", action="store_true")
    ad = act.add_parser("add")
    ad.add_argument("folder")
    ad.add_argument("--text", required=True)
    for name in ("done", "drop"):
        p = act.add_parser(name)
        p.add_argument("folder")
        p.add_argument("id")


def run(a: argparse.Namespace) -> int:
    folder = job_of(a.folder)
    try:
        if a.todo == "list":
            doc = read(folder)
            if a.json:
                print(json.dumps(doc, ensure_ascii=False))
                return 0
            for r in doc["items"]:
                print(f"{r['id']}\t{r['status']}\t{r['text']}")
            if not doc["items"]:
                print("no items")
            if doc["unreadable"]:
                print("note: part of todo.json could not be read")
        elif a.todo == "add":
            ident, created = add(folder, a.text)
            print(ident if created else f"{ident} (already in the list)")
        else:
            row = close(folder, a.id, "done" if a.todo == "done" else "dropped")
            print(f"{row['id']}\t{row['status']}\t{row['text']}")
    except OSError as e:
        raise VPError("data", f"could not use the project's list: {type(e).__name__}") from e
    return 0
