#!/usr/bin/env python3
"""saved2md first-run setup (idempotent).

- creates a private venv in <data dir>/venv and installs pinned, hash-locked gallery-dl;
- checks that ffmpeg is installed;
- reads/writes <data dir>/config.json.

Data dir: $CLAUDE_PLUGIN_DATA if set, else ~/.saved2md.
Prints one JSON object (status). Never prints the OpenAI key.

Exit codes: 0 ok, 2 ffmpeg missing, 3 no suitable Python (3.10+), 4 venv/pip failed, 5 bad argument.
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import s2m_common as c  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
REQUIREMENTS = PLUGIN_ROOT / "requirements.txt"
MARKER = ".saved2md-requirements.sha256"
PY_CANDIDATES = (
    "python3.14", "python3.13", "python3.12", "python3.11", "python3.10",
    "/opt/homebrew/bin/python3", "/usr/local/bin/python3", "python3",
)


def _py_ok(exe: str) -> bool:
    try:
        r = subprocess.run([exe, "-c", "import sys,venv;print(sys.version_info[:2] >= (3, 10))"],
                           capture_output=True, text=True, timeout=30)
        return r.returncode == 0 and r.stdout.strip() == "True"
    except (OSError, subprocess.SubprocessError):
        return False


def find_python():
    if sys.version_info[:2] >= (3, 10):
        return sys.executable
    for cand in PY_CANDIDATES:
        exe = cand if cand.startswith("/") else shutil.which(cand)
        if exe and Path(exe).exists() and _py_ok(exe):
            return exe
    return None


def requirements_hash() -> str:
    return hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()


def venv_ready() -> bool:
    py, gdl = c.venv_python(), c.gallery_dl_bin()
    marker = c.venv_dir() / MARKER
    if not (py.exists() and gdl.exists() and marker.is_file()):
        return False
    if marker.read_text().strip() != requirements_hash():
        return False
    try:
        r = subprocess.run([str(py), "-c", "import gallery_dl"], capture_output=True, timeout=60)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def gallery_dl_version():
    try:
        r = subprocess.run([str(c.gallery_dl_bin()), "--version"], capture_output=True,
                           text=True, timeout=60)
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def ensure_venv():
    """Return (ok, info dict)."""
    if venv_ready():
        return True, {"venv": str(c.venv_dir()), "installed_now": False}
    py = find_python()
    if not py:
        return False, {"error": "no_python",
                       "message": "Python 3.10 or newer is required for gallery-dl. "
                                  "Install it (macOS: brew install python) and run setup again.",
                       "exit": 3}
    vd = c.venv_dir()
    if vd.exists():
        shutil.rmtree(str(vd))  # our own private venv: broken or outdated, rebuild it
    vd.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([py, "-m", "venv", str(vd)], capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        return False, {"error": "venv_failed", "message": (r.stderr or r.stdout)[-800:], "exit": 4}
    cmd = [str(c.venv_python()), "-m", "pip", "install", "--disable-pip-version-check",
           "--no-input", "--only-binary", ":all:", "--require-hashes", "--no-deps",
           "-r", str(REQUIREMENTS)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1200)
    if r.returncode != 0:
        return False, {"error": "pip_failed", "message": (r.stderr or r.stdout)[-1500:], "exit": 4}
    (vd / MARKER).write_text(requirements_hash() + "\n")
    return True, {"venv": str(vd), "installed_now": True, "python": py}


def apply_flags(cfg, args):
    changed = False
    if args.user is not None:
        cfg["instagram_user"] = args.user.strip().lstrip("@") or None
        changed = True
    if args.browser is not None:
        b = args.browser.strip().lower()
        if b not in c.BROWSERS:
            raise ValueError("browser must be one of: " + ", ".join(c.BROWSERS))
        cfg["browser"] = b
        changed = True
    if args.output is not None:
        cfg["output_dir"] = args.output.strip()
        changed = True
    if args.openai_key_file is not None:
        cfg["openai_key_file"] = args.openai_key_file.strip() or None
        changed = True
    if args.scan is not None:
        if args.scan < 1:
            raise ValueError("--scan must be >= 1")
        cfg["scan_limit"] = args.scan
        changed = True
    return changed


def public_config(cfg):
    key, source = c.resolve_openai_key(cfg)
    missing = [k for k in ("instagram_user", "browser") if not cfg.get(k)]
    return {
        "data_dir": str(c.data_dir()),
        "config_file": str(c.config_path()),
        "instagram_user": cfg.get("instagram_user"),
        "browser": cfg.get("browser"),
        "output_dir": str(c.output_dir(cfg)),
        "openai_key_file": cfg.get("openai_key_file"),
        "scan_limit": cfg.get("scan_limit"),
        "openai_key_found": bool(key),
        "openai_key_source": source,
        # True once anything was downloaded: only then "only new since last run" means something.
        "downloaded_before": c.archive_path(cfg).exists(),
        "missing": missing,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="saved2md setup")
    ap.add_argument("--user", help="Instagram username (whose saved posts to download)")
    ap.add_argument("--browser", help="browser logged in to Instagram: " + ", ".join(c.BROWSERS))
    ap.add_argument("--output", help="folder for Markdown files")
    ap.add_argument("--openai-key-file", help="path to a .env-style file with OPENAI_API_KEY=...")
    ap.add_argument("--scan", type=int, help="default number of most recent saves to look at")
    ap.add_argument("--show", action="store_true", help="only print the config, install nothing")
    ap.add_argument("--no-install", action="store_true", help="skip the venv step")
    args = ap.parse_args(argv)

    cfg = c.load_config()
    try:
        changed = apply_flags(cfg, args)
    except ValueError as e:
        print(json.dumps({"ok": False, "error": "bad_argument", "message": str(e)}))
        return 5
    if changed or not c.config_path().is_file():
        c.save_config({k: cfg.get(k) for k in c.DEFAULTS})

    status = {"ok": True, "config": public_config(cfg)}
    if args.show:
        status["venv_ready"] = venv_ready()
        status["ffmpeg"] = c.find_tool("ffmpeg")
        print(json.dumps(status, ensure_ascii=False, indent=2))
        return 0

    code = 0
    if not args.no_install:
        ok, info = ensure_venv()
        status["venv"] = info
        if ok:
            status["gallery_dl_version"] = gallery_dl_version()
        else:
            status["ok"] = False
            code = info.get("exit", 4)

    ffmpeg = c.find_tool("ffmpeg")
    status["ffmpeg"] = ffmpeg
    if not ffmpeg:
        status["ok"] = False
        status["ffmpeg_missing"] = ("ffmpeg is not installed. macOS: brew install ffmpeg; "
                                    "Debian/Ubuntu: sudo apt install ffmpeg. Then run setup again.")
        code = code or 2

    print(json.dumps(status, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
