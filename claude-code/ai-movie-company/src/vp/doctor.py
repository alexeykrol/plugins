"""`doctor` — is this machine ready to run the pipeline? Read-only except a probe file in VP_HOME.

First line: the plugin's release line (`INFO plugin: 0.8.8 alpha · build 57 · 2026-11-23 22:40
UTC`, vp.buildinfo) — which build this report is about.
Checks: Python version, virtualenv, dependencies importable, ffmpeg/ffprobe (+ the `subtitles`
filter from libass and `drawtext` with a usable font), VP_HOME writable, config sanity
(publisher, notifier, judge).
YouTube credential files are validated locally without printing their contents. For secret
environment variables only "set / not set" is shown. No YouTube sign-in or API call is made.

Also the add-ons for the design look (Node, Chrome Headless Shell, the Remotion project, the
Remotion plugin for Claude — `vp extras`): a missing one is WARN with the fix in plain words.

Output: one line per check `OK|INFO|WARN|FAIL <name>: <detail>`; exit 0 without FAIL, 2 with a
FAIL. INFO is a plain fact (e.g. add-ons not made for this computer), never a problem.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from .claude_cli import find_claude
from .core.config import config_path, load_config
from .core.errors import VPError
from .core.paths import vp_home

MIN_PY = (3, 12)
REQUIRED_MODULES = ("yaml",)
YOUTUBE_MODULES = ("googleapiclient", "google_auth_oauthlib", "google.oauth2", "httplib2")
VIDEO_ENCODERS = ("libx264", "h264_videotoolbox", "hevc_videotoolbox")
FFMPEG_FIX = " — check `vp ffmpeg status` and ask before running `vp ffmpeg install`"


def _module_ok(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _ffmpeg_filters(ffmpeg: str) -> set[str]:
    try:
        p = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True,
                           timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    out = set()
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and len(parts[0]) <= 4 and set(parts[0]) <= set("TSC.|"):
            out.add(parts[1])
    return out


def _ffmpeg_encoders(ffmpeg: str) -> list[str] | None:
    try:
        p = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True,
                           timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    video = set()
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and len(parts[0]) == 6 and parts[0].startswith("V"):
            video.add(parts[1])
    return [encoder for encoder in VIDEO_ENCODERS if encoder in video]


def _render_checks(cfg: dict[str, Any]) -> list[tuple[str, str, str]]:
    from .adapters.media import VIDEO_ENC
    from .adapters.render_remotion import DEFAULT_GL_BACKEND, effective_renderer, render_gl

    setting, backend = render_gl(cfg)
    resolved = backend or f"{DEFAULT_GL_BACKEND} via Remotion default"
    if effective_renderer(cfg)[0] == "remotion":
        effective = f"{resolved} (before any render-time fallback)"
    else:
        effective = f"unused (ffmpeg renderer, Remotion would select {resolved})"
    return [
        ("INFO", "render video encoder", VIDEO_ENC[VIDEO_ENC.index("-c:v") + 1]),
        ("INFO", "render.gl", setting),
        ("INFO", "render.gl_effective", effective),
    ]


def _font_check(ffmpeg: str, cfg: dict[str, Any]) -> tuple[str, str, str]:
    from .adapters.render import _filter_quote, brand_settings, find_font

    name = "drawtext font"
    explicit = brand_settings(cfg).get("font_file")
    try:
        # A missing configured file must not appear to pass via the default font.
        path = Path(explicit).expanduser() if explicit is not None else Path(find_font())
        label = "configured font" if explicit is not None else "default font"
        if not path.is_file():
            return ("FAIL", name, f"{label} is not a file: {path} — check config brand.font_file")
        filtergraph = f"drawtext=fontfile={_filter_quote(str(path))}:text=Ag"
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "debug", "-f", "lavfi",
             "-i", "color=s=64x64:r=1", "-vf", filtergraph, "-frames:v", "1", "-f", "null", "-"],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, TypeError, ValueError, VPError, subprocess.TimeoutExpired) as e:
        detail = e.msg if isinstance(e, VPError) else type(e).__name__
        return ("FAIL", name, f"could not check font ({detail}) — check config brand.font_file")
    # Fontconfig-enabled FFmpeg can render successfully using a different face.
    fallback = any("drawtext" in line and 'Using "' in line for line in (proc.stderr or "").splitlines())
    if proc.returncode or fallback:
        return ("FAIL", name, f"{label} did not render without substitution: {path} — check config brand.font_file")
    return ("OK", name, f"{label} rendered by drawtext: {path}")


def checks(home: Path | None = None) -> list[tuple[str, str, str]]:
    """[(level, name, detail)], level OK|INFO|WARN|FAIL."""
    res: list[tuple[str, str, str]] = []
    add = lambda lvl, name, detail: res.append((lvl, name, detail))  # noqa: E731

    from . import buildinfo
    add("INFO", "plugin", buildinfo.label())
    v = sys.version_info
    add("OK" if (v.major, v.minor) >= MIN_PY else "FAIL", "python",
        f"{v.major}.{v.minor}.{v.micro} at {sys.executable} (need >= {MIN_PY[0]}.{MIN_PY[1]})")
    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    venv = os.environ.get("VP_VENV") or (sys.prefix if in_venv else "")
    add("OK" if in_venv else "WARN", "venv", venv or "not running in a virtualenv")

    for m in REQUIRED_MODULES:
        add("OK" if _module_ok(m) else "FAIL", f"module {m}", "importable" if _module_ok(m) else "missing")

    ffmpeg = os.environ.get("VP_FFMPEG", "ffmpeg")
    ffprobe = os.environ.get("VP_FFPROBE", "ffprobe")
    fpath, ppath = shutil.which(ffmpeg), shutil.which(ffprobe)
    add("OK" if fpath else "FAIL", "ffmpeg", fpath or "not found" + FFMPEG_FIX)
    add("OK" if ppath else "FAIL", "ffprobe", ppath or "not found (installed with ffmpeg)" + FFMPEG_FIX)
    encoders = _ffmpeg_encoders(fpath) if fpath else None
    if encoders is None:
        add("WARN", "ffmpeg video encoders", "could not list encoders")
    else:
        add("INFO", "ffmpeg video encoders", ", ".join(encoders) or "none of the tracked encoders")
    filters = _ffmpeg_filters(fpath) if fpath else set()
    if fpath:
        for f, why in (("subtitles", "burned-in subtitles (ffmpeg built with libass)"),
                       ("drawtext", "cards and thumbnails (ffmpeg built with libfreetype)")):
            add("OK" if f in filters else "FAIL", f"ffmpeg filter {f}",
                "present — " + why if f in filters else "missing — needed for " + why + FFMPEG_FIX)

    h = Path(home) if home else vp_home()
    try:
        h.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".doctor.", dir=h)
        os.close(fd)
        os.unlink(tmp)
        add("OK", "VP_HOME", f"{h} writable")
    except OSError as e:
        add("FAIL", "VP_HOME", f"{h} not writable ({type(e).__name__})")
        return res

    try:
        cfg = load_config(h)
    except Exception as e:  # noqa: BLE001 — report, do not crash
        add("FAIL", "config", f"{config_path(h)}: {e}")
        return res
    add("OK", "config", str(config_path(h)))
    if fpath and "drawtext" in filters:
        res.append(_font_check(fpath, cfg))
    res.extend(_render_checks(cfg))
    res.extend(_publisher_checks(cfg))
    res.extend(_notifier_checks(cfg))
    res.extend(_judge_checks(cfg))
    res.extend(_design_checks(cfg))
    return res


def _design_checks(cfg: dict[str, Any], plugin: dict[str, Any] | None = None) -> list[tuple[str, str, str]]:
    """The optional add-ons for the design look: Node, Chrome, the Remotion
    project, the Remotion plugin for Claude. A missing one is WARN, never FAIL: without it the videos
    are made in the plain look. Every WARN carries the fix in plain words (ru + en)."""
    from . import extras
    from .adapters.render_remotion import find_browser, find_node, remotion_settings, workspace_ready
    rs = remotion_settings(cfg)
    home = cfg.get("vp_home")
    node, chrome = find_node(rs.get("node_bin"), home), find_browser(rs.get("browser_executable"), home)
    ws = workspace_ready(cfg)
    pl = plugin if plugin is not None else extras.claude_plugin_state()
    fix = f" — {extras.FIX_RU} / {extras.FIX_EN}"
    plain = " (until then the videos keep the plain look)"
    ok, why = extras.platform_ok()
    if not ok and not (node and chrome):
        return [("INFO", "add-ons", str(why))]
    return [
        ("OK", "add-on node", node) if node else
        ("WARN", "add-on node", "Node.js not found — needed for animated captions and drawn cards"
                                + plain + fix),
        ("OK", "add-on chrome", chrome) if chrome else
        ("WARN", "add-on chrome", "no Chrome to draw the video in" + plain + fix),
        ("OK", "add-on remotion project", "installed") if ws else
        ("WARN", "add-on remotion project", "the drawing tools are not installed yet" + plain + fix),
        ("OK", "add-on remotion plugin", f"{pl.get('id')} (Remotion skills for Claude)")
        if pl.get("installed") else
        ("WARN", "add-on remotion plugin", "the Remotion plugin for Claude is not installed"
         + (f" (could not check: {pl.get('why')})" if not pl.get("checked", True) else "") + fix),
    ]


def _publisher_checks(cfg: dict[str, Any]) -> list[tuple[str, str, str]]:
    kind = cfg.get("publisher")
    if kind == "fake":
        return [("OK", "publisher", "fake — REHEARSAL: nothing is uploaded to YouTube (set "
                                    "publisher: youtube in config.yaml for real private uploads)")]
    if kind != "youtube":
        return [("FAIL", "publisher", f"unknown publisher {kind!r} (youtube | fake)")]
    from .adapters.publisher import PublisherError
    from .adapters.youtube import _read_client, read_token
    from .adapters.youtube_signin import login_expiry_warning, saved_login_expiry

    out = [("INFO", "publisher", "youtube (private drafts; not checked online — run `vp youtube status`)")]
    missing = [m for m in YOUTUBE_MODULES if not _module_ok(m)]
    out.append(("FAIL" if missing else "OK", "youtube modules",
                "missing: " + ", ".join(missing) if missing else "importable"))
    yt = cfg.get("youtube") or {}
    client = yt.get("client_secrets_path")
    if client:
        _, _, problem = _read_client(client)
        out.append(("FAIL", "youtube.client_secrets_path", problem) if problem else
                   ("INFO", "youtube.client_secrets_path", "own Desktop client; not checked online"))
    else:
        out.append(("INFO", "youtube sign-in", "Elsa sign-in service; not checked online"))
    token = yt.get("token_path")
    try:
        path, data, _ = read_token(token)
    except PublisherError as e:
        out.append(("FAIL", "youtube.token_path", e.msg))
        path = Path(str(token)).expanduser() if token else None
    else:
        out.append(("INFO", "youtube.token_path", "saved login looks valid locally; not checked online"))
        if (end := saved_login_expiry(data)) and (warning := login_expiry_warning(end)):
            out.append(("WARN", "youtube login expiry", warning))
    if path is not None:
        out.extend(_login_problem(cfg, path))
    out.append(("INFO", "youtube.channel_id", "set; not checked online") if yt.get("channel_id") else
               ("FAIL", "youtube.channel_id", "not set — run `vp youtube authorize` (browser login), "
                "then `vp youtube status`"))
    return out


def _login_problem(cfg: dict[str, Any], token: Path) -> list[tuple[str, str, str]]:
    """The last login problem seen by `vp youtube authorize|status` (access_denied, expired or
    revoked token), unless the token file was written again after it. Offline: no API call."""
    from .adapters.youtube import explain_auth_problem, read_connection
    from .core.io import parse_iso
    state = read_connection(cfg.get("vp_home"))
    problem = (state or {}).get("problem")
    if not problem:
        return []
    try:
        seen = parse_iso(str(state.get("at"))).timestamp()
    except (ValueError, TypeError):
        seen = 0.0
    if token.is_file() and token.stat().st_mtime > seen:
        return []
    return [("FAIL", "youtube login", explain_auth_problem(str(problem), cfg.get("youtube") or {}))]


def _notifier_checks(cfg: dict[str, Any]) -> list[tuple[str, str, str]]:
    kind = cfg.get("notifier")
    if kind in ("session", "file"):
        return [("OK", "notifier", f"{kind}")]
    if kind != "telegram":
        return [("FAIL", "notifier", f"unknown notifier {kind!r}")]
    tg = cfg.get("telegram") or {}
    out = [("INFO", "notifier", "telegram — not checked online")]
    for key in ("token_env", "chat_id_env"):
        name = tg.get(key)
        ok = bool(name and os.environ.get(str(name)))
        out.append(("INFO" if ok else "FAIL", f"telegram.{key}",
                    f"env {name} " + ("set; not checked online" if ok else "not set")))
    return out


def _judge_checks(cfg: dict[str, Any]) -> list[tuple[str, str, str]]:
    kind = cfg.get("judge")
    src = "env VP_JUDGE" if os.environ.get("VP_JUDGE") else "config"
    if kind == "manual":
        return [("OK", "judge", f"manual ({src}): the Claude session performs judgment tasks")]
    if kind == "fake":
        return [("WARN", "judge", f"fake ({src}): canned answers, tests only")]
    if kind == "claude_cli":
        exe = find_claude()
        return [("INFO" if exe else "FAIL", "judge",
                 f"claude_cli ({src}): " + (f"{exe} (found, not run)" if exe else "`claude` not found"))]
    return [("FAIL", "judge", f"unknown judge {kind!r}")]


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="vp doctor", description="check the machine and config")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    res = checks()
    if a.json:
        import json
        print(json.dumps([{"level": l, "check": n, "detail": d} for l, n, d in res],
                         ensure_ascii=False, indent=2))
    else:
        for lvl, name, detail in res:
            print(f"{lvl:<4} {name}: {detail}")
    fails = sum(1 for r in res if r[0] == "FAIL")
    if not a.json:
        print(f"doctor: {'ready' if not fails else str(fails) + ' problem(s)'}")
    # --json is a read-out: the levels carry the answer, so the call itself does not "fail" in the
    # person's dialog (clean-Mac test 2026-12-04, C1: a fresh Mac without FFmpeg showed "failed").
    return 2 if fails and not a.json else 0
