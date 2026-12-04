"""Readiness and on-demand installation of the pinned macOS video tools."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import tempfile
from typing import Any
from zipfile import BadZipFile, ZipFile

from .core.errors import EXIT_CONSENT_REQUIRED
from .safety import consent_state


# Same Apple Silicon build as install.sh shipped before the download became optional.
SOURCE = "https://ffmpeg.martin-riedl.de/download/macos/arm64/1789931890_9.0.2"
ARCHIVES = {
    "ffmpeg": "c8ed4c4e6978a03c485edbfe4e0a5dc2380f8a30bba5150531b31b094492d924",
    "ffprobe": "fcbe839537485eaee7a7a8bc5cbc0f90d53617e80943e8a5b2e31cb851197ea6",
}
FILTERS = frozenset({"subtitles", "drawtext"})
MAX_BYTES = 256 * 1024 * 1024
CHUNK = 1024 * 1024
DOWNLOAD_TIMEOUT_S = 600


class InstallError(Exception):
    pass


def _supported() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def _bin_dir() -> Path:
    return Path.home() / ".local" / "bin"


def _check(ffmpeg: str | None, ffprobe: str | None) -> tuple[bool, list[str], str | None]:
    """Require the same runnable pair and rendering filters as the old ff_ok."""
    filters: set[str] = set()
    probe_ok = False
    try:
        if ffmpeg:
            proc = subprocess.run([ffmpeg, "-hide_banner", "-filters"], check=True,
                                  capture_output=True, text=True, errors="replace", timeout=15)
            for line in proc.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2 and set(parts[0]) <= set("TSCB.|-"):
                    filters.add(parts[1])
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        if ffprobe:
            subprocess.run([ffprobe, "-hide_banner", "-version"], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
            probe_ok = True
    except (OSError, subprocess.SubprocessError):
        pass
    missing = sorted(FILTERS - filters)
    if not ffmpeg or not ffprobe:
        return False, missing, "FFmpeg and FFprobe are not both available."
    if not probe_ok:
        return False, missing, "FFprobe did not run."
    if missing:
        return False, missing, f"FFmpeg could not confirm the required filters: {', '.join(missing)}."
    return True, [], None


def status() -> dict[str, Any]:
    ffmpeg = shutil.which(os.environ.get("VP_FFMPEG", "ffmpeg"))
    ffprobe = shutil.which(os.environ.get("VP_FFPROBE", "ffprobe"))
    ready, missing, reason = _check(ffmpeg, ffprobe)
    return {"ready": ready, "supported": _supported(), "ffmpeg": ffmpeg, "ffprobe": ffprobe,
            "missing_filters": missing, "error": reason}


def _fetch(url: str, dst: Path) -> None:
    try:
        # Apple's curl is present without developer tools. Ignore .curlrc and allow HTTPS only,
        # including redirects, exactly as the former installer did for these archives.
        subprocess.run(["/usr/bin/curl", "--disable", "-fsSL", "--proto", "=https",
                        "--proto-redir", "=https", "--connect-timeout", "30", "--max-time",
                        str(DOWNLOAD_TIMEOUT_S), "--max-filesize", str(MAX_BYTES), "-o", str(dst), url],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=DOWNLOAD_TIMEOUT_S + 5)
    except (OSError, subprocess.SubprocessError) as exc:
        raise InstallError("Could not download the pinned video tools. Check the internet connection.") from exc
    if dst.stat().st_size > MAX_BYTES:
        raise InstallError("The video-tool archive exceeded its size limit.")


def _extract(archive: Path, target: Path, expected_hash: str) -> None:
    with archive.open("rb") as source:
        actual_hash = hashlib.file_digest(source, "sha256").hexdigest()
    if actual_hash != expected_hash:
        raise InstallError(f"The {target.name} download did not match its pinned SHA-256.")
    with ZipFile(archive) as zipped:
        member = zipped.getinfo(target.name)
        mode = stat.S_IFMT(member.external_attr >> 16)
        if member.is_dir() or mode not in (0, stat.S_IFREG) or not 0 < member.file_size <= MAX_BYTES:
            raise InstallError(f"The {target.name} archive does not contain the expected executable.")
        with zipped.open(member) as source, target.open("xb") as out:
            shutil.copyfileobj(source, out, CHUNK)
        target.chmod(0o755)


def _publish(staged: Path, bin_dir: Path) -> None:
    """Publish only tested executables by atomic rename, restoring prior files on failure."""
    backups: dict[str, Path] = {}
    backup_dir = staged / "previous"
    backup_dir.mkdir()
    for name in ARCHIVES:
        target = bin_dir / name
        try:
            mode = target.lstat().st_mode
        except FileNotFoundError:
            continue
        backup = backup_dir / name
        if stat.S_ISREG(mode):
            os.link(target, backup)
        elif stat.S_ISLNK(mode):
            backup.symlink_to(os.readlink(target))
        else:
            raise InstallError(f"Cannot replace {name}: its destination is not an executable file.")
        backups[name] = backup

    replaced: list[str] = []
    try:
        for name in ARCHIVES:
            os.replace(staged / name, bin_dir / name)
            replaced.append(name)
    except BaseException:
        for name in reversed(replaced):
            if name in backups:
                os.replace(backups[name], bin_dir / name)
            else:
                (bin_dir / name).unlink(missing_ok=True)
        raise


def install() -> tuple[int, dict[str, Any]]:
    if not consent_state()["accepted"]:
        return EXIT_CONSENT_REQUIRED, {"ready": False, "installed": False,
                                       "error": "REFUSED consent-required: accept the terms before installing FFmpeg."}
    out = status()
    if out["ready"]:
        return 0, {**out, "installed": False}
    if not out["supported"]:
        return 1, {**out, "installed": False,
                   "error": "The built-in FFmpeg installer supports Apple Silicon Macs only."}
    import fcntl  # macOS-only install, but status can inspect existing tools on other platforms

    bin_dir = _bin_dir()
    installed = False
    try:
        bin_dir.mkdir(parents=True, exist_ok=True)
        with (bin_dir / ".elsa-ffmpeg-install.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise InstallError("Another FFmpeg installation is already running.") from exc
            # Another installer may have finished since the first check.
            out = status()
            if out["ready"]:
                return 0, {**out, "installed": False}
            with tempfile.TemporaryDirectory(prefix=".elsa-ffmpeg-", dir=bin_dir) as tmp:
                staged = Path(tmp)
                for name, expected_hash in ARCHIVES.items():
                    archive = staged / f"{name}.zip"
                    _fetch(f"{SOURCE}/{archive.name}", archive)
                    _extract(archive, staged / name, expected_hash)
                ready, _, reason = _check(str(staged / "ffmpeg"), str(staged / "ffprobe"))
                if not ready:
                    raise InstallError(reason or "The downloaded tools did not pass their checks.")
                _publish(staged, bin_dir)
                installed = True
    except InstallError as exc:
        reason = str(exc)
    except (BadZipFile, KeyError, NotImplementedError):
        reason = "Could not unpack the pinned video tools."
    except OSError:
        reason = "Could not save the video tools in ~/.local/bin."
    else:
        out = status()
        return (0 if out["ready"] else 1), {**out, "installed": installed}
    return 1, {**out, "installed": installed, "error": reason}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="vp ffmpeg", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "install"):
        sub.add_parser(name).add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    rc, out = (0, status()) if args.command == "status" else install()
    if args.json:
        print(json.dumps(out))
    else:
        print("FFmpeg and FFprobe are ready." if out["ready"] else out["error"])
    return rc
