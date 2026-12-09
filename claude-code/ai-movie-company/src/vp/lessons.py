"""Local Markdown lesson store and optional developer inbox mirror."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import unicodedata
from datetime import date
from itertools import count
from pathlib import Path
from typing import Sequence

from yaml import YAMLError

from .core.config import config_path
from .core.io import read_yaml
from .core.paths import vp_home

_FILENAME = re.compile(r"(\d{4}-\d{2}-\d{2})-[a-z0-9-]+\.md", re.ASCII)


def _slug(rule: str) -> str:
    normalized = "".join(c for c in unicodedata.normalize("NFKD", rule.lower())
                         if not unicodedata.combining(c))
    slug = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")[:64].rstrip("-")
    return slug or "lesson-" + hashlib.sha256(rule.encode("utf-8")).hexdigest()[:12]


def _markdown(args: argparse.Namespace, day: str) -> bytes:
    sections = [("Rule", args.rule), ("Person's words", args.words), ("Job", args.job),
                ("How it was done", args.how), ("What the engine lacked", args.missing)]
    body = "\n\n".join(f"## {title}\n\n{value}" for title, value in sections if value is not None)
    from .base import paths as base_paths
    elsa_sid = base_paths.current_elsa_session()
    extra = f"elsa_session: {elsa_sid}\n" if elsa_sid else ""
    return f"---\ndate: {day}\nkind: {args.kind}\n{extra}---\n\n{body}\n".encode("utf-8")


def _write_new(path: Path, content: bytes) -> None:
    """Publish a complete file atomically, failing if the name is already occupied."""
    fd, temporary = tempfile.mkstemp(prefix=".lesson-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
        os.link(temporary, path)
    finally:
        os.unlink(temporary)


def _inbox(home: Path) -> Path | None:
    # Read the shared config without initializing unrelated services or creating a config file.
    config = read_yaml(config_path(home), default={})
    if not isinstance(config, dict):
        raise ValueError("config.yaml must be a mapping")
    dev = config.get("dev")
    if dev is None:
        return None
    if not isinstance(dev, dict):
        raise ValueError("config.yaml dev must be a mapping")
    value = dev.get("lessons_inbox")
    if value is None:
        return None
    if not isinstance(value, str) or "\0" in value or not Path(value).is_absolute():
        raise ValueError("dev.lessons_inbox must be an absolute path")
    return Path(value)


def _entries(store: Path) -> list[tuple[str, int, Path]]:
    try:
        paths = list(store.iterdir())
    except FileNotFoundError:
        return []
    entries = []
    for path in paths:
        match = _FILENAME.fullmatch(path.name)
        if match:
            info = path.lstat()
            if stat.S_ISREG(info.st_mode):
                entries.append((match[1], info.st_mtime_ns, path))
    return sorted(entries, reverse=True)


def _add(store: Path, inbox: Path | None, args: argparse.Namespace) -> tuple[Path, bytes]:
    day = date.today().isoformat()
    content = _markdown(args, day)
    stem = f"{day}-{_slug(args.rule)}"
    store.mkdir(parents=True, exist_ok=True)
    for number in count(1):
        name = f"{stem}{'' if number == 1 else f'-{number}'}.md"
        if inbox is not None and inbox != store and os.path.lexists(inbox / name):
            continue
        path = store / name
        try:
            _write_new(path, content)
        except FileExistsError:
            continue
        return path, content


def _sync(store: Path, inbox: Path) -> int:
    if not inbox.is_dir():
        raise OSError(f"not a directory: {inbox}")
    copied = 0
    for _, _, path in _entries(store):
        target = inbox / path.name
        if os.path.lexists(target):
            continue
        try:
            _write_new(target, path.read_bytes())
        except FileExistsError:
            continue
        copied += 1
    return copied


def _since(value: str) -> str:
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected a date in YYYY-MM-DD format")


def _diagnostic(prefix: str, message: str) -> None:
    print(f"{prefix}: {' '.join(message.splitlines())}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vp lesson", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    add = sub.add_parser("add", help="save a field lesson")
    add.add_argument("--rule", required=True)
    add.add_argument("--words")
    add.add_argument("--job")
    add.add_argument("--how")
    add.add_argument("--missing")
    add.add_argument("--kind", choices=("correction", "confirmed"), default="correction")
    listing = sub.add_parser("list", help="list stored lesson files, newest first")
    listing.add_argument("--since", type=_since, help="include lessons on or after YYYY-MM-DD")
    listing.add_argument("--json", action="store_true")
    sub.add_parser("sync", help="copy missing lessons into the developer inbox")
    args = parser.parse_args(argv)
    if args.action == "add" and not args.rule.strip():
        add.error("--rule must not be blank")

    home = vp_home().resolve()
    store = home / "lessons"
    try:
        if args.action == "list":
            entries = [{"date": day, "name": path.name, "path": str(path)}
                       for day, _, path in _entries(store) if not args.since or day >= args.since]
            if args.json:
                print(json.dumps(entries, ensure_ascii=False))
            else:
                for entry in entries:
                    print(entry["path"])
            return 0

        if args.action == "sync":
            inbox = _inbox(home)
            if inbox is None:
                print("Synced 0 lessons (no developer inbox configured).")
            else:
                print(f"Synced {_sync(store, inbox)} lesson(s).")
            return 0

        inbox_error = None
        try:
            inbox = _inbox(home)
        except (OSError, ValueError, YAMLError) as exc:
            inbox, inbox_error = None, exc
        path, content = _add(store, inbox, args)
        if inbox is not None and inbox != store:
            try:
                _write_new(inbox / path.name, content)
            except OSError as exc:
                inbox_error = exc
        if inbox_error is not None:
            _diagnostic("WARNING", f"lesson saved locally; developer inbox copy failed: {inbox_error}")
        print(path)
        return 0
    except (OSError, ValueError, YAMLError) as exc:
        _diagnostic("ERROR", str(exc))
        return 2
