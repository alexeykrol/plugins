"""Stage and refresh Elsa's local Claude marketplace (stdlib-only installer bootstrap)."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import ctypes
import fcntl
import filecmp
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile

PLUGIN = "ai-movie-company"
REPO = "alexeykrol/plugins"
MARKET = Path(".claude-plugin/marketplace.json")
PACKAGE = Path("claude-code") / PLUGIN
MANIFEST = Path(".claude-plugin/plugin.json")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")
MAX_BYTES = 256 * 1024 * 1024


class StoreError(Exception):
    pass


def store_path() -> Path:
    return Path.home() / ".ai_video_pipeline" / "store"


def _object(path: Path) -> dict:
    if path.is_symlink() or path.stat().st_size > 1024 * 1024:
        raise StoreError("Invalid marketplace or plugin manifest.")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise StoreError("Invalid marketplace or plugin manifest.")
    return value


def _entry(market: dict, name: str) -> dict:
    entries = market.get("plugins")
    if market.get("name") != name or not isinstance(entries, list):
        raise StoreError("The marketplace manifest does not match the expected marketplace.")
    matches = [e for e in entries if isinstance(e, dict) and e.get("name") == PLUGIN]
    if len(matches) != 1:
        raise StoreError("The marketplace must contain exactly one Elsa entry.")
    return matches[0]


def _version(manifest: dict) -> str:
    version = manifest.get("version")
    if manifest.get("name") != PLUGIN or not isinstance(version, str) or not VERSION.fullmatch(version):
        raise StoreError("The plugin manifest must name ai-movie-company and give a valid release version.")
    return version


def _relative(text: str) -> Path:
    path = PurePosixPath(text)
    if not path.parts or path.is_absolute() or ".." in path.parts or "\\" in text:
        raise StoreError("The store contains an unsafe path.")
    return Path(*path.parts)


def _copy_folder(source: Path, stage: Path, name: str) -> None:
    if source.is_symlink() or (source / MARKET.parent).is_symlink():
        raise StoreError("The store contains a link.")
    market = _object(source / MARKET)
    entry = _entry(market, name)
    rel = entry.get("source")
    if not isinstance(rel, str):
        raise StoreError("Elsa's marketplace entry must point to a local folder.")
    rel = _relative(rel)
    package = source
    for component in rel.parts:
        package /= component
        if package.is_symlink():
            raise StoreError("The store contains a link.")
    if not package.is_dir():
        raise StoreError("The marketplace does not contain a regular Elsa folder.")

    def copy_tree(old: Path, new: Path) -> None:
        new.mkdir(parents=True)
        for item in old.iterdir():
            dest = new / item.name
            if item.is_symlink():
                raise StoreError("The store contains a link.")
            if item.is_dir():
                copy_tree(item, dest)
            elif item.is_file() and item.stat().st_nlink == 1:
                shutil.copy2(item, dest)
            else:
                raise StoreError("The store contains a link or special file.")

    copy_tree(package, stage / PACKAGE)
    (stage / MARKET.parent).mkdir()
    (stage / MARKET).write_text(json.dumps(market), encoding="utf-8")


def _extract_archive(archive: Path, stage: Path) -> None:
    root = None
    selected = {MARKET, PACKAGE}
    written: set[Path] = set()
    size = 0
    with tarfile.open(archive, "r|gz") as src:
        for member in src:
            path = _relative(member.name)
            if root is None:
                root = path.parts[0]
            if path.parts[0] != root or not (member.isdir() or member.isfile()) or member.issparse():
                raise StoreError("The store archive contains a link, special file, or invalid root.")
            rel = Path(*path.parts[1:])
            if rel not in selected and not rel.is_relative_to(PACKAGE):
                continue
            target = stage / rel
            if rel in written:
                raise StoreError("The store archive contains a duplicate path.")
            written.add(rel)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                size += member.size
                if size > MAX_BYTES:
                    raise StoreError("The unpacked Elsa store is too large.")
                target.parent.mkdir(parents=True, exist_ok=True)
                with src.extractfile(member) as stream, target.open("xb") as out:
                    shutil.copyfileobj(stream, out)
                target.chmod(0o755 if member.mode & 0o111 else 0o644)


def _populate(source: str, stage: Path, name: str) -> str:
    folder = Path(source).expanduser()
    local = source != REPO and folder.is_dir()
    if local:
        _copy_folder(folder, stage, name)
    else:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*/[A-Za-z0-9][A-Za-z0-9_.-]*", source):
            raise StoreError("The marketplace source is not a folder or a GitHub owner/repository.")
        archive = stage.parent / "store.tar.gz"
        url = f"https://codeload.github.com/{source}/tar.gz/refs/heads/main"
        p = subprocess.run(["curl", "--disable", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                            "--retry", "2", "--max-time", "180", "--max-filesize", str(MAX_BYTES),
                            "-o", str(archive), url], capture_output=True, timeout=200)
        if p.returncode:
            raise StoreError("Could not download the Elsa store. Check your internet connection and try again.")
        _extract_archive(archive, stage)
        archive.unlink()
    market = _object(stage / MARKET)
    entry = _entry(market, name)
    if not local and (not isinstance(entry.get("source"), str) or _relative(entry["source"]) != PACKAGE):
        raise StoreError("The archive's Elsa entry does not point to the packaged plugin.")
    version = _version(_object(stage / PACKAGE / MANIFEST))
    if "version" in entry and entry["version"] != version:
        raise StoreError("The store and Elsa's manifest disagree about the release version.")
    launcher = stage / PACKAGE / "scripts" / "vp"
    if not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise StoreError("The Elsa store is missing its engine launcher.")
    market["plugins"] = [{**entry, "source": "./" + PACKAGE.as_posix()}]
    (stage / MARKET).write_text(json.dumps(market, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return version


def _same_tree(old: Path, new: Path) -> bool:
    for path in new.iterdir():
        previous = old / path.name
        if previous.is_symlink():
            return False
        if path.is_dir():
            if not previous.is_dir() or not _same_tree(previous, path):
                return False
        elif (not previous.is_file() or previous.stat().st_mode != path.stat().st_mode
              or not filecmp.cmp(previous, path, shallow=False)):
            return False
    return {p.name for p in old.iterdir()} == {p.name for p in new.iterdir()}


def _exchange(a: Path, b: Path) -> None:
    """Atomically exchange nonempty directories on the same volume."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rc = libc.renamex_np(os.fsencode(a), os.fsencode(b), 0x00000002)  # RENAME_SWAP
    else:
        rc = libc.renameat2(-100, os.fsencode(a), -100, os.fsencode(b), 2)  # RENAME_EXCHANGE
    if rc:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def _inode(path: Path) -> int | None:
    try:
        return path.stat(follow_symlinks=False).st_ino
    except FileNotFoundError:
        return None


def _recover(target: Path, staging: Path) -> None:
    if not staging.exists():
        return
    journal, candidate = staging / "pending", staging / "candidate"
    if journal.is_file():
        old, new = json.loads(journal.read_text(encoding="utf-8"))
        if _inode(target) == new:
            if old is None:
                os.replace(target, candidate)
            elif _inode(candidate) == old:
                _exchange(target, candidate)
            else:
                raise StoreError("Could not find the previous Elsa store. No store was removed.")
        elif _inode(target) != old:
            raise StoreError("The Elsa store changed during an interrupted refresh. No store was removed.")
    shutil.rmtree(staging)


@contextmanager
def refresh_store(source: str, marketplace: str):
    """Yield the staged release version, then commit on success or restore on error.

    The previous directory stays on disk until the caller verifies Claude's result. A pending
    journal also restores it on the next invocation after an uncatchable interruption.
    """
    target = store_path()
    staging = target.with_name(".store-swap")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.with_name(".store.lock").open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if target.is_symlink() or staging.is_symlink() or (target.exists() and not target.is_dir()):
                raise StoreError("The Elsa store path is not a regular folder.")
            _recover(target, staging)
            candidate = staging / "candidate"
            candidate.mkdir(parents=True)
            journal = staging / "pending"
            try:
                version = _populate(source, candidate, marketplace)
                if not target.is_dir() or not _same_tree(target, candidate):
                    old = _inode(target)
                    preparing = staging / "preparing"
                    preparing.write_text(json.dumps([old, _inode(candidate)]), encoding="utf-8")
                    os.replace(preparing, journal)
                    if old is None:
                        os.replace(candidate, target)
                    else:
                        _exchange(target, candidate)
                yield version
                journal.unlink(missing_ok=True)
            finally:
                _recover(target, staging)
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
        raise StoreError("Could not prepare or restore the Elsa store (" + type(exc).__name__ + ").") from exc


def _git_works() -> bool:
    git = shutil.which("git")
    if not git:
        return False
    if Path(git).resolve() == Path("/usr/bin/git"):
        selected = subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, text=True,
                                  timeout=5)
        if selected.returncode or not (Path(selected.stdout.strip()) / "usr/bin/git").is_file():
            return False
    return subprocess.run([git, "--version"], capture_output=True, timeout=10).returncode == 0


def _source(entry: dict) -> dict:
    source = entry.get("source")
    if isinstance(source, dict):
        return source
    if isinstance(source, str):
        return entry
    return {}


def _install(claude: str, source: str, name: str) -> tuple[str, str, str]:
    plugin_id = f"{PLUGIN}@{name}"

    def call(*args: str, error: str) -> str:
        p = subprocess.run([claude, "plugin", *args], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=90)
        if p.returncode:
            raise StoreError(error)
        return p.stdout

    def lookup(args: tuple, field: str, value: str) -> dict | None:
        items = json.loads(call(*args, "--json", error="Could not read Claude's plugin list."))
        if not isinstance(items, list):
            raise StoreError("Could not read Claude's plugin list.")
        return next((i for i in items if isinstance(i, dict) and i.get(field) == value), None)

    def plugin() -> dict | None:
        return lookup(("list",), "id", plugin_id)

    def verify(entry: dict | None, version: str | None = None) -> tuple[str, str]:
        if not entry or not entry.get("installPath") or not entry.get("version"):
            raise StoreError("Claude did not report an installed Elsa release.")
        launcher = Path(entry["installPath"]) / "scripts/vp"
        if not launcher.is_file() or not os.access(launcher, os.X_OK):
            raise StoreError("The plugin is not where Claude says it is.")
        if version is not None and entry["version"] != version:
            raise StoreError("Claude did not install the release from the new store.")
        return entry["installPath"], entry["version"]

    market = lookup(("marketplace", "list"), "name", name)
    existing = plugin()
    origin = _source(market or {})
    if market:
        # Older CLI list formats omit the details of the source. Claude's registry retains them.
        config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
        try:
            known = json.loads((config / "plugins/known_marketplaces.json").read_text(encoding="utf-8"))
            if isinstance(known, dict) and isinstance(known.get(name), dict):
                origin = _source(known[name]) or origin
        except FileNotFoundError:
            pass
    if market and name == "krol" and (
        (origin.get("source") == "github" and str(origin.get("repo")).lower() == REPO) or
        (origin.get("source") == "git" and str(origin.get("url")).lower() in (
            f"https://github.com/{REPO}", f"https://github.com/{REPO}.git",
        ))
    ):
        if not _git_works():
            # Real Claude help exposes add/remove, not a non-destructive source replacement.
            raise StoreError("This Mac already uses Elsa's GitHub store, and git is not available. "
                             "Claude cannot safely switch that store in place. Your plugin was not changed.")
        call("marketplace", "update", name, error="Could not refresh the plugin store.")
        verb = "update" if existing else "install"
        call(verb, plugin_id, error=f"Could not {verb} the plugin.")
        return (*verify(plugin()), verb)

    target = store_path()
    if market and (origin.get("source") != "directory" or origin.get("path") != str(target)):
        raise StoreError(f"A different marketplace already uses the name {name}. Your plugin was not changed.")

    before = _inode(target)
    with refresh_store(source, name) as version:
        if market and before == _inode(target) and existing and existing.get("version") == version:
            return (*verify(existing, version), "unchanged")
        if market:
            call("marketplace", "update", name, error="Could not refresh the plugin store.")
        else:
            call("marketplace", "add", str(target), error="Could not add the plugin store.")
        verb = "update" if existing else "install"
        call(verb, plugin_id, error=f"Could not {verb} the plugin.")
        return (*verify(plugin(), version), verb)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("claude")
    parser.add_argument("source")
    parser.add_argument("marketplace")
    args = parser.parse_args()
    try:
        print(*_install(args.claude, args.source, args.marketplace), sep="\n")
    except StoreError as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit("Could not complete Elsa's plugin setup (" + type(exc).__name__ + ").")
