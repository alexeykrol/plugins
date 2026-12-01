"""Shared helpers for saved2md scripts (stdlib only, Python 3.8+).

Data directory: $CLAUDE_PLUGIN_DATA if set, else ~/.saved2md.
It holds config.json and the private gallery-dl venv.
"""
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BROWSERS = ("firefox", "chrome", "safari", "edge", "brave", "chromium")
DEFAULTS = {
    "instagram_user": None,
    "browser": None,
    "output_dir": "~/Documents/Instagram-Saved",
    "openai_key_file": None,
    "scan_limit": 200,
    "batch_size": 50,
    "batch_pause": 20,
}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".m4v"}
FRAME_RE = re.compile(r"_frame_\d+\.jpg$")
PLACEHOLDER = "<!-- saved2md:claude-fill -->"


# ---------- locations ----------

def default_data_dir() -> Path:
    return Path("~/.saved2md").expanduser()


def data_dir() -> Path:
    env = os.environ.get("CLAUDE_PLUGIN_DATA", "").strip()
    return Path(env).expanduser() if env else default_data_dir()


def config_path() -> Path:
    return data_dir() / "config.json"


def venv_dir() -> Path:
    return data_dir() / "venv"


def venv_python() -> Path:
    return venv_dir() / "bin" / "python"


def gallery_dl_bin() -> Path:
    return venv_dir() / "bin" / "gallery-dl"


def find_tool(name: str) -> Optional[str]:
    found = shutil.which(name)
    if found:
        return found
    for d in ("/opt/homebrew/bin", "/usr/local/bin"):
        p = Path(d) / name
        if p.is_file() and os.access(str(p), os.X_OK):
            return str(p)
    return None


# ---------- config ----------

def load_config() -> Dict:
    """Read config.json; if absent in the active data dir, fall back to ~/.saved2md."""
    cfg = dict(DEFAULTS)
    for p in (config_path(), default_data_dir() / "config.json"):
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    cfg.update({k: v for k, v in data.items() if v is not None})
            except (OSError, ValueError):
                pass
            break
    return cfg


def save_config(cfg: Dict) -> Path:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(str(tmp), 0o600)
    os.replace(str(tmp), str(p))
    return p


def output_dir(cfg: Dict) -> Path:
    return Path(str(cfg.get("output_dir") or DEFAULTS["output_dir"])).expanduser()


def work_dir(cfg: Dict) -> Path:
    return output_dir(cfg) / ".saved2md"


def media_dir(cfg: Dict) -> Path:
    return work_dir(cfg) / "media"


def archive_path(cfg: Dict) -> Path:
    return work_dir(cfg) / "archive.sqlite3"


# ---------- OpenAI key (never printed) ----------

def read_key_file(path) -> Optional[str]:
    """Return OPENAI_API_KEY from a .env-style file, or None."""
    try:
        p = Path(str(path)).expanduser()
        if not p.is_file():
            return None
        for line in p.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith("export "):
                s = s[len("export "):].strip()
            if s.startswith("OPENAI_API_KEY") and "=" in s:
                name, val = s.split("=", 1)
                if name.strip() != "OPENAI_API_KEY":
                    continue
                val = val.strip().strip('"').strip("'").strip()
                if val:
                    return val
    except (OSError, UnicodeDecodeError):
        return None
    return None


def resolve_openai_key(cfg: Dict) -> Tuple[Optional[str], Optional[str]]:
    """(key, source): env OPENAI_API_KEY first, then config openai_key_file."""
    k = os.environ.get("OPENAI_API_KEY", "").strip()
    if k:
        return k, "env"
    f = cfg.get("openai_key_file")
    if f:
        k = read_key_file(f)
        if k:
            return k, "file"
    return None, None


# ---------- output ----------

def emit(tag: str, obj, stream=None) -> None:
    line = "@@%s %s" % (tag, json.dumps(obj, ensure_ascii=False))
    print(line, file=stream or sys.stdout, flush=True)


# ---------- posts on disk ----------

def post_dirs(cfg: Dict, shortcodes: Optional[List[str]] = None) -> List[Path]:
    root = media_dir(cfg)
    if not root.is_dir():
        return []
    if shortcodes:
        return [root / s for s in shortcodes if (root / s).is_dir()]
    return sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))


def sidecars(post_dir: Path) -> List[Path]:
    return sorted(p for p in post_dir.glob("*.json") if p.is_file())


def load_meta(post_dir: Path) -> Dict:
    """Metadata of a post from the first gallery-dl JSON sidecar (empty dict if none)."""
    for p in sidecars(post_dir):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            continue
    return {}


def _num_key(p: Path):
    m = re.search(r"_(\d+)(?:_frame_(\d+))?\.[A-Za-z0-9]+$", p.name)
    if m:
        return (int(m.group(1)), int(m.group(2) or 0), p.name)
    return (10 ** 6, 0, p.name)


def media_files(post_dir: Path) -> Dict[str, List[Path]]:
    images, videos, frames = [], [], []
    for p in post_dir.iterdir():
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if FRAME_RE.search(p.name):
            frames.append(p)
        elif ext in IMAGE_EXT:
            images.append(p)
        elif ext in VIDEO_EXT:
            videos.append(p)
    return {
        "images": sorted(images, key=_num_key),
        "videos": sorted(videos, key=_num_key),
        "frames": sorted(frames, key=_num_key),
    }
