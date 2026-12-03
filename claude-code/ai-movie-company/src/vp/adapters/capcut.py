"""CapCut desktop draft writer: a finished clip -> a NEW CapCut project to finish by hand.

The project has a video track with the cut and a text track with one editable subtitle segment
per cue (the same kind of segments CapCut makes when you import an .srt).

FORMAT IS VERSION-BOUND. CapCut's draft format is undocumented. The writer fills
`capcut_template.json`, derived from a real CapCut 9.8.0 (macOS) project. Every field CapCut wrote
is kept, only ids, paths, times and texts are ours. If a CapCut update stops opening our drafts,
the template needs a new verified reference project.

Safety rules (owner, 2026-11-18):
  * only NEW folders are created in the CapCut drafts folder; existing projects are never
    touched, moved or deleted;
  * the project registry `root_meta_info.json` is updated only after a timestamped backup copy
    is saved under the pipeline home (`capcut/backups/`);
  * nothing is written while CapCut is running (it rewrites its registry on exit);
  * the cut is COPIED into the project (`Resources/media/`): CapCut is sandboxed and cannot read
    files outside ~/Movies that the user did not pick by hand.

Opener (owner, 2026-11-18): `--opener <video>` puts a title clip before the cut in the same
project. The opener is prepared once with ffmpeg into the project's media folder: fitted into the
cut's frame without stretching (black bars when the shapes differ), given a silent sound track
when it has none, and its last DISSOLVE_MS cross-dissolve into the first frames of the cut (baked
in: the template has no CapCut transition to copy). The cut segment then starts that far into the
cut, so the cut, its sound and the subtitles all move by (opener length - dissolve).

Separate audio tracks (K18, K23, 2026-11-18 probe): `write_draft(..., audio=[AudioClip, ...])` adds
audio tracks — one per `AudioClip.track` label in order of first appearance (voice phrases each at
its own place, the music bed on its own track). Every clip has its own gain (segment volume) and
optional volume keyframes (the music lifted in the voice pauses). The audio prototypes live in
`capcut_audio_template.json` (CapCut 9.8.0 reference project with one mp3; the keyframe shape is
not from a reference yet — see its `source.note`). Clip length is rounded UP to a whole frame, as
CapCut does. When separate audio is added the picture's own sound is muted (volume 0).

Versions (K17, owner 2026-11-20): `vp capcut <job> [--version vN]` exports one VERSION of a job as
a new TIMELINE inside the job's ONE CapCut project (created on the first export; earlier timelines
— and the person's hand edits in them — are never touched) and a record
`<job>/capcut/vN/export.json`. An existing version folder is never overwritten; the default is the
next free number. A text job (request.yaml `kind: text`, see vp.text) gets a LAYERED timeline:
every layer of `<job>/capcut/layers.json` on its own track (else the storyboard sketches, else the
render), library transitions / filters / animations by id, subtitles, voice phrases, music — see
vp.adapters.capcut_project and vp.adapters.capcut_library. Any other job gets one timeline per
finished clip. `vp capcut export` (one new project per clip) stays as it was.

CLI:  vp capcut export <job> [item ...] [--opener VIDEO] [--dissolve SEC] [--drafts DIR]
      vp capcut <job> [--version vN] [--label T] [--video FILE] [--music FILE] [--drafts DIR]
                [--json]
      vp capcut library [--json]              (library items layers.json can name)
      vp capcut check                         (is CapCut running, where are the drafts)
"""
from __future__ import annotations

import argparse
import copy
import dataclasses
import json
import math
import os
import re
import shutil
import stat
import subprocess
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from ..core.errors import VPError
from ..core.io import atomic_write, now_iso, read_yaml
from ..core.paths import Job, vp_home
from . import media
from .edit_timeline import ClipTimeline, build_clip_timeline, clip_items, fit_cues

TEMPLATE_PATH = Path(__file__).with_name("capcut_template.json")
AUDIO_TEMPLATE_PATH = Path(__file__).with_name("capcut_audio_template.json")
DEFAULT_DRAFTS = Path.home() / "Movies" / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft"
ROOT_META = "root_meta_info.json"
MADE_MARKER = ".vp-made.json"
MADE_TOOL = "ai-movie-company"
STAGING_PREFIX = ".vp-staging-"
MEDIA_DIR = "Resources/media"   # the cut is copied here (CapCut cannot read the job folder)
SUB_Y = {"reel": -0.6, "long": -0.8, "full": -0.8}   # subtitle position, canvas units (-1 = bottom)
SUB_SIZE = {"reel": 6.0, "long": 5.0, "full": 5.0}    # CapCut text size units


def drafts_root() -> Path:
    env = os.environ.get("VP_CAPCUT_DRAFTS")
    return Path(env).expanduser() if env else DEFAULT_DRAFTS


def capcut_running() -> bool:
    """True if the CapCut desktop app is running (macOS process name 'CapCut').

    Fails CLOSED: when the check itself cannot run (no pgrep, timeout) the answer is an error,
    not "not running" — writing while CapCut runs loses the new project."""
    try:
        proc = subprocess.run(["pgrep", "-x", "CapCut"], capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise VPError("data", f"cannot tell whether CapCut is running ({e.__class__.__name__}); "
                              "nothing was written. Quit CapCut and try again.") from e
    if proc.returncode not in (0, 1):          # 1 = no such process; anything else = check failed
        raise VPError("data", f"cannot tell whether CapCut is running (pgrep exit "
                              f"{proc.returncode}); nothing was written.")
    return proc.returncode == 0


TEMPLATE_APP = Path("/Applications/CapCut.app")
CAPCUT_APPS = (TEMPLATE_APP, Path.home() / "Applications" / "CapCut.app")


def _capcut_installation(apps: tuple[Path, ...] | None = None) -> tuple[Path, str] | None:
    """Find the app and its version together (VP_CAPCUT_APP overrides the location)."""
    import plistlib
    env = os.environ.get("VP_CAPCUT_APP")
    for app in ((Path(env).expanduser(),) if env else (apps or CAPCUT_APPS)):
        try:
            with open(app / "Contents" / "Info.plist", "rb") as f:
                version = plistlib.load(f).get("CFBundleShortVersionString")
                return (app.absolute(), str(version)) if version else None
        except (OSError, plistlib.InvalidFileException):
            continue
    return None


def capcut_version(apps: tuple[Path, ...] | None = None) -> str | None:
    """CapCut desktop version from its Info.plist."""
    installation = _capcut_installation(apps)
    return installation[1] if installation else None


def version_warning(installed: str | None, tpl: dict) -> str | None:
    """A warning when the installed CapCut is not the version the draft template comes from."""
    want = tpl["source"]["capcut_app_version"]
    if installed is None:
        return (f"CapCut version unknown (CapCut.app not found); the project format follows "
                f"CapCut {want}")
    if installed != want:
        return (f"installed CapCut is {installed}, the project format follows CapCut {want}. "
                "If the draft does not open, use the rendered video and report the version mismatch.")
    return None


def load_template() -> dict[str, Any]:
    return json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))


def load_export_template() -> dict[str, Any]:
    """Move the reference app's font paths to the app that will open the draft."""
    tpl = load_template()
    installation = _capcut_installation()
    if not installation or installation[0] == TEMPLATE_APP:
        return tpl
    app = installation[0]
    text = tpl["proto"]["text_material"]
    path = Path(text["font_path"])
    if path.is_relative_to(TEMPLATE_APP):
        text["font_path"] = str(app / path.relative_to(TEMPLATE_APP))
    content = json.loads(text["content"])
    for style in content.get("styles", []):
        font = style.get("font") or {}
        path = Path(font.get("path") or "")
        if path.is_relative_to(TEMPLATE_APP):
            font["path"] = str(app / path.relative_to(TEMPLATE_APP))
    text["content"] = json.dumps(content, ensure_ascii=False)
    return tpl


def load_audio_template() -> dict[str, Any]:
    return json.loads(AUDIO_TEMPLATE_PATH.read_text(encoding="utf-8"))


@dataclasses.dataclass(frozen=True)
class AudioClip:
    """One audio segment on a CapCut audio track.

    `path` is the source file (write_draft copies it into the project and points the draft at the
    copy); `at_ms` its start on the project timeline; `duration_ms` its length (already rounded up
    to a frame, see frame_ceil_ms); `volume` the segment gain (1.0 = as is); `keyframes` optional
    [(ms from the segment start, gain)] volume keyframes; `track` the track label."""
    path: Path
    at_ms: int
    duration_ms: int
    volume: float = 1.0
    track: str = "Голос"
    keyframes: tuple[tuple[int, float], ...] = ()


def frame_ceil_ms(ms: float, fps: float) -> int:
    """Length rounded UP to a whole frame, in ms (CapCut records a 2.1159 s file as 2.1333 s at
    30 fps; segments must use the same length or they overlap / leave gaps)."""
    fps = fps or 30.0
    frames = math.ceil(round(ms * fps / 1000, 6))
    return int(round(frames * 1000 / fps))


def _frame_ceil_us(ms: int, fps: float) -> int:
    """Length in µs rounded up to a whole frame: 2116 ms at 30 fps -> 64 frames -> 2_133_333."""
    fps = fps or 30.0
    frames = math.ceil(round(ms * fps / 1000, 6))
    return int(frames * 1_000_000 // fps)


def _volume_keyframes(atpl: dict, uid: Callable[[], str],
                      keyframes: tuple[tuple[int, float], ...]) -> list[dict[str, Any]]:
    if not keyframes:
        return []
    kl = copy.deepcopy(atpl["volume_keyframe_list"])
    kl["id"] = uid()
    for t_ms, gain in keyframes:
        k = copy.deepcopy(atpl["volume_keyframe"])
        k.update(id=uid(), time_offset=_us(t_ms), values=[float(round(gain, 4))])
        kl["keyframe_list"].append(k)
    return [kl]


def audio_tracks(audio: list[AudioClip], fps: float, mats: dict, uid: Callable[[], str],
                 atpl: dict, start_us: Callable[[int], int] | None = None) -> list[dict[str, Any]]:
    """CapCut audio tracks for `audio` (pure apart from appending to `mats`).

    `start_us(at_ms)` places a clip on the timeline (default ms * 1000; the layered export snaps
    to a whole frame floored, CapCut's own rule K2)."""
    start_us = start_us or _us
    labels: list[str] = []
    for c in audio:
        if c.track not in labels:
            labels.append(c.track)
    tracks = []
    for ti, label in enumerate(labels):
        track = dict(copy.deepcopy(atpl["audio_track"]), id=uid(), segments=[], name=label,
                     is_default_name=False)
        for c in sorted((c for c in audio if c.track == label), key=lambda c: c.at_ms):
            d = _frame_ceil_us(c.duration_ms, fps)
            m = copy.deepcopy(atpl["audio_material"])
            m.update(id=uid(), name=c.path.stem, path=str(c.path), duration=d,
                     music_id=str(uuid.uuid4()))
            mats.setdefault("audios", []).append(m)
            seg = copy.deepcopy(atpl["audio_segment"])
            seg.update(id=uid(), material_id=m["id"], volume=float(c.volume),
                       last_nonzero_volume=float(c.volume) or 1.0,
                       source_timerange={"start": 0, "duration": d},
                       target_timerange={"start": start_us(c.at_ms), "duration": d},
                       render_index=0, track_render_index=1 + ti,
                       common_keyframes=_volume_keyframes(atpl, uid, c.keyframes),
                       extra_material_refs=_extras(atpl["audio_extra"], mats, uid))
            track["segments"].append(seg)
        tracks.append(track)
    return tracks


def music_keyframes(voice_ms: list[tuple[int, int]], total_ms: int, base: float, lift: float,
                    ramp_ms: int = 250, pad_ms: int = 133,
                    min_pause_ms: int = 700) -> tuple[tuple[int, float], ...]:
    """Volume keyframes that raise the music in the pauses of the voice (K23).

    `voice_ms` = [(start, end)] of the voice on the music segment's time axis (the music starts
    at 0 and lasts total_ms). A pause is a stretch without voice (voice windows widened by
    pad_ms, as the baked mix did with 4 frames) at least min_pause_ms long; in it the gain ramps
    from `base` to `base * lift` over ramp_ms and back before the next line. Returns
    ((ms, gain), ...) sorted, or () when there is no pause (the segment volume alone applies)."""
    windows = sorted((max(0, s - pad_ms), min(total_ms, e + pad_ms)) for s, e in voice_ms if e > s)
    merged: list[list[int]] = []
    for s, e in windows:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    pauses, cur = [], 0
    for s, e in merged:
        if s > cur:
            pauses.append((cur, s))
        cur = max(cur, e)
    if cur < total_ms:
        pauses.append((cur, total_ms))
    hi = base * lift
    out: list[tuple[int, float]] = []
    for s, e in pauses:
        if e - s < min_pause_ms:
            continue
        ramp = min(ramp_ms, (e - s) // 3)
        first, last = s == 0, e == total_ms
        pts = ([(s, hi)] if first else [(s, base), (s + ramp, hi)]) + \
              ([(e, hi)] if last else [(e - ramp, hi), (e, base)])
        out += pts
    if not out:
        return ()
    if out[0][0] > 0:
        out.insert(0, (0, base))
    if out[-1][0] < total_ms:
        out.append((total_ms, base))
    dedup: list[tuple[int, float]] = []
    for t, g in out:
        if dedup and dedup[-1][0] == t:
            dedup[-1] = (t, g)
        else:
            dedup.append((t, round(g, 4)))
    return tuple(dedup)


def _uid() -> str:
    return str(uuid.uuid4()).upper()


def _us(ms: int) -> int:
    return int(ms) * 1000


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _extras(protos: list, materials: dict, uid: Callable[[], str]) -> list[str]:
    refs = []
    for kind, proto in protos:
        obj = copy.deepcopy(proto)
        obj["id"] = uid()
        materials.setdefault(kind, []).append(obj)
        refs.append(obj["id"])
    return refs


DISSOLVE_MS = 800      # opener -> cut cross-dissolve (owner: "~0.5-1 s")


@dataclasses.dataclass(frozen=True)
class Opener:
    """A prepared opener clip: same frame size as the cut, has sound, dissolve baked in."""
    path: Path
    duration_ms: int        # length on the timeline, dissolve included
    overlap_ms: int         # head of the cut already shown inside the dissolve
    width: int
    height: int
    notes: tuple[str, ...] = ()

    @property
    def shift_ms(self) -> int:
        """Where the cut's time 0 lands on the project timeline."""
        return self.duration_ms - self.overlap_ms


def total_ms(tl: ClipTimeline, opener: Opener | None = None) -> int:
    return tl.duration_ms + (opener.shift_ms if opener else 0)


def timeline_cues(tl: ClipTimeline, opener: Opener | None = None) -> list:
    """Subtitles on the project timeline: moved with the cut when an opener comes first."""
    if not opener:
        return list(tl.cues)
    return fit_cues(tl.cues, -opener.shift_ms, total_ms(tl, opener))


def _video_segment(p: dict, mats: dict, uid: Callable[[], str], path: Path, width: int,
                   height: int, has_audio: bool, media_ms: int, src_start_ms: int,
                   length_ms: int, at_ms: int) -> dict[str, Any]:
    vmat = copy.deepcopy(p["video_material"])
    vmat.update(id=uid(), path=str(path), material_name=path.name, duration=_us(media_ms),
                width=width, height=height, has_audio=has_audio)
    mats["videos"].append(vmat)
    vseg = copy.deepcopy(p["video_segment"])
    vseg.update(id=uid(), material_id=vmat["id"],
                source_timerange={"start": _us(src_start_ms), "duration": _us(length_ms)},
                target_timerange={"start": _us(at_ms), "duration": _us(length_ms)},
                extra_material_refs=_extras(p["video_extra"], mats, uid))
    return vseg


def build_draft_info(tl: ClipTimeline, tpl: dict, timeline_id: str,
                     uid: Callable[[], str] = _uid, opener: Opener | None = None,
                     audio: list[AudioClip] | None = None,
                     audio_tpl: dict | None = None) -> dict[str, Any]:
    """The draft_info.json document for a timeline (pure: no file system access).

    `audio`: separate audio clips (paths = where they sit inside the project); adds audio tracks
    after the video and text tracks and mutes the picture's own sound."""
    p = tpl["proto"]
    info = copy.deepcopy(tpl["draft_info"])
    mats = info["materials"]
    dur = _us(total_ms(tl, opener))
    info.update(id=timeline_id, duration=dur, fps=float(round(tl.fps, 3)) or 30.0)
    info["canvas_config"] = dict(info.get("canvas_config") or {}, ratio="original",
                                 width=tl.canvas_w, height=tl.canvas_h, background=None)

    vsegs = []
    if opener:
        vsegs.append(_video_segment(p, mats, uid, opener.path, opener.width, opener.height, True,
                                    opener.duration_ms, 0, opener.duration_ms, 0))
    skip = opener.overlap_ms if opener else 0
    vsegs.append(_video_segment(p, mats, uid, tl.video_path, tl.width, tl.height, tl.has_audio,
                                tl.duration_ms, skip, tl.duration_ms - skip,
                                opener.duration_ms if opener else 0))
    vtrack = dict(copy.deepcopy(p["video_track"]), id=uid(), segments=vsegs)

    style_tpl = json.loads(p["text_material"]["content"])
    group = f"import_{int(time.time() * 1000)}"
    tsegs = []
    base_index = p["text_segment"].get("render_index", 14000)
    for n, cue in enumerate(timeline_cues(tl, opener)):
        style = copy.deepcopy(style_tpl)
        style["text"] = cue.text
        for s in style.get("styles", []):
            s["range"] = [0, _utf16_len(cue.text)]
            s["size"] = SUB_SIZE.get(tl.kind, 5.0)
        tmat = copy.deepcopy(p["text_material"])
        tmat.update(id=uid(), content=json.dumps(style, ensure_ascii=False), group_id=group,
                    font_size=SUB_SIZE.get(tl.kind, 5.0))
        mats["texts"].append(tmat)
        seg = copy.deepcopy(p["text_segment"])
        seg.update(id=uid(), material_id=tmat["id"], render_index=base_index + n,
                   target_timerange={"start": _us(cue.start_ms),
                                     "duration": _us(cue.end_ms - cue.start_ms)},
                   extra_material_refs=_extras(p["text_extra"], mats, uid))
        seg["clip"] = copy.deepcopy(seg["clip"])
        seg["clip"]["transform"] = {"x": 0.0, "y": SUB_Y.get(tl.kind, -0.8)}
        tsegs.append(seg)
    info["tracks"] = [vtrack]
    if tsegs:
        info["tracks"].append(dict(copy.deepcopy(p["text_track"]), id=uid(), segments=tsegs))
    if audio:
        for vs in vsegs:            # the separate tracks carry the sound
            vs["volume"] = 0.0
        info["tracks"] += audio_tracks(list(audio), tl.fps or 30.0, mats, uid,
                                       audio_tpl or load_audio_template())
    return info


def build_meta(tl: ClipTimeline, tpl: dict, name: str, folder: Path, draft_id: str,
               now_us: int, size_of: Path | list[Path] | None = None,
               opener: Opener | None = None, audio: list[AudioClip] | None = None,
               audio_tpl: dict | None = None) -> dict[str, Any]:
    meta = copy.deepcopy(tpl["draft_meta_info"])
    probe_paths = size_of if isinstance(size_of, list) else [size_of or tl.video_path]
    size = sum(pp.stat().st_size for pp in probe_paths if pp.exists())
    meta.update(draft_cover="draft_cover.jpg", draft_fold_path=str(folder),
                draft_root_path=str(folder.parent), draft_id=draft_id, draft_name=name,
                tm_draft_create=now_us, tm_draft_modified=now_us,
                tm_duration=_us(total_ms(tl, opener)), draft_timeline_materials_size_=size)
    if tpl.get("meta_video_entry"):
        pieces = [(tl.video_path, tl.duration_ms, tl.width, tl.height)]
        if opener:
            pieces.insert(0, (opener.path, opener.duration_ms, opener.width, opener.height))
        entries = []
        for path, ms, w, h in pieces:
            e = copy.deepcopy(tpl["meta_video_entry"])
            e.update(id=str(uuid.uuid4()), file_Path=str(path), extra_info=path.name,
                     duration=_us(ms), width=w, height=h,
                     create_time=now_us // 1_000_000, import_time=now_us // 1_000_000,
                     import_time_ms=now_us, roughcut_time_range={"duration": _us(ms), "start": 0})
            entries.append(e)
        for g in meta.get("draft_materials", []):
            if g.get("type") == 0:
                g["value"] = entries
    if audio:
        atpl = audio_tpl or load_audio_template()
        aentries = []
        for c in audio:
            e = copy.deepcopy(atpl["meta_audio_entry"])
            e.update(id=str(uuid.uuid4()), file_Path=str(c.path), extra_info=c.path.stem,
                     duration=_frame_ceil_us(c.duration_ms, tl.fps or 30.0),
                     import_time=now_us // 1_000_000)
            aentries.append(e)
        groups = meta.setdefault("draft_materials", [])
        g = next((g for g in groups if g.get("type") == 1), None)
        if g is None:
            groups.append({"type": 1, "value": aentries})
        else:
            g["value"] = aentries
    return meta


def fit_box(src_w: int, src_h: int, box_w: int, box_h: int) -> tuple[int, int, int, int]:
    """Fit (src_w, src_h) inside the box keeping its shape: (w, h, x, y), even sizes, centred."""
    k = min(box_w / src_w, box_h / src_h)
    w = min(box_w, max(2, int(src_w * k) // 2 * 2))
    h = min(box_h, max(2, int(src_h * k) // 2 * 2))
    return w, h, (box_w - w) // 2 // 2 * 2, (box_h - h) // 2 // 2 * 2


def _on_frames(ms: float, fps: float) -> int:
    """ms rounded down to a whole frame."""
    fps = fps or 25.0
    return int(int(ms * fps / 1000 + 1e-6) * 1000 / fps)


def opener_plan(src: dict, tl: ClipTimeline, dissolve_ms: int = DISSOLVE_MS) -> dict[str, Any]:
    """What to do with an opener (pure). `src` = media.probe() of the opener file."""
    if not src.get("width") or not src.get("height"):
        raise VPError("data", "the opener has no picture (no video stream)")
    fps = tl.fps or 25.0
    dur = _on_frames(src["duration_ms"], fps)
    if dur < 200:
        raise VPError("data", f"the opener is too short ({src['duration_ms']} ms)")
    d = _on_frames(max(0, min(dissolve_ms, dur // 2, tl.duration_ms // 2)), fps)
    w, h, x, y = fit_box(src["width"], src["height"], tl.width, tl.height)
    notes = []
    same_shape = abs(src["width"] * tl.height - src["height"] * tl.width) <= max(tl.width, tl.height)
    if same_shape:
        if (src["width"], src["height"]) != (tl.width, tl.height):
            notes.append(f"opener {src['width']}x{src['height']} scaled to the cut's frame "
                         f"{tl.width}x{tl.height}")
    else:
        bars = "top and bottom" if y else "left and right"
        notes.append(f"opener {src['width']}x{src['height']} fitted into the cut's frame "
                     f"{tl.width}x{tl.height} without stretching: {w}x{h}, black bars {bars}")
    if not src.get("has_audio"):
        notes.append("opener has no sound: a silent track was added")
    notes.append(f"{d / 1000:g} s cross-dissolve into the cut (baked into the opener clip)"
                 if d else "hard cut into the clip (no dissolve)")
    return {"duration_ms": dur, "overlap_ms": d, "box": (w, h, x, y), "fps": fps,
            "has_audio": bool(src.get("has_audio")), "notes": tuple(notes)}


def opener_ffmpeg_args(src: Path, tl: ClipTimeline, plan: dict) -> list[str]:
    """ffmpeg arguments (without the output path) that build the prepared opener."""
    w, h, x, y = plan["box"]
    fps, dur, d = plan["fps"], plan["duration_ms"] / 1000, plan["overlap_ms"] / 1000
    afmt = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
    args = ["-i", str(src), "-i", str(tl.video_path),
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    f = [f"[0:v]scale={w}:{h},setsar=1,pad={tl.width}:{tl.height}:{x}:{y}:black,"
         f"format=yuv420p,trim=duration={dur},setpts=PTS-STARTPTS,fps={fps}[ov]",
         f"[{0 if plan['has_audio'] else 2}:a]{afmt},apad,atrim=duration={dur},"
         f"asetpts=PTS-STARTPTS[oa]"]
    if d:
        f += [f"[1:v]trim=duration={d},setpts=PTS-STARTPTS,scale={tl.width}:{tl.height},setsar=1,"
              f"fps={fps},format=yuv420p[cv]",
              f"[ov][cv]xfade=transition=fade:duration={d}:offset={dur - d},"
              f"tpad=stop_mode=clone:stop=2[v]",      # xfade drops the last frame; -t trims
              f"[{1 if tl.has_audio else 2}:a]{afmt},atrim=duration={d},asetpts=PTS-STARTPTS[ca]",
              f"[oa][ca]acrossfade=d={d}[a]"]
        vout, aout = "[v]", "[a]"
    else:
        vout, aout = "[ov]", "[oa]"
    return [*args, "-filter_complex", ";".join(f), "-map", vout, "-map", aout,
            "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-movflags", "+faststart"]


def _video_ms(path: Path) -> int | None:
    """Length of the picture stream alone (ffprobe), or None."""
    try:
        proc = subprocess.run([media.FFPROBE, "-v", "error", "-select_streams", "v:0",
                               "-show_entries", "stream=duration", "-of", "csv=p=0", str(path)],
                              capture_output=True, text=True, timeout=60)
        return int(round(float(proc.stdout.strip()) * 1000))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def prepare_opener(src: str | Path, tl: ClipTimeline, out: Path,
                   dissolve_ms: int = DISSOLVE_MS) -> Opener:
    src = Path(src).expanduser().resolve()
    plan = opener_plan(media.probe(src), tl, dissolve_ms)
    media._render_to(out, opener_ffmpeg_args(src, tl, plan), timeout_s=1800)
    got = media.probe(out)
    # the picture can end a frame before the sound: the segment must not outrun the picture
    length = min(plan["duration_ms"], _on_frames(_video_ms(out) or got["duration_ms"], plan["fps"]))
    return Opener(path=out, duration_ms=length, overlap_ms=plan["overlap_ms"],
                  width=got["width"] or tl.width, height=got["height"] or tl.height,
                  notes=plan["notes"])


def build_root_entry(tpl: dict, meta: dict) -> dict[str, Any]:
    e = copy.deepcopy(tpl["root_entry"])
    folder = meta["draft_fold_path"]
    e.update(draft_cover=f"{folder}/draft_cover.jpg", draft_fold_path=folder,
             draft_id=meta["draft_id"], draft_json_file=f"{folder}/draft_info.json",
             draft_name=meta["draft_name"], draft_root_path=meta["draft_root_path"],
             tm_draft_create=meta["tm_draft_create"], tm_draft_modified=meta["tm_draft_modified"],
             tm_duration=meta["tm_duration"],
             draft_timeline_materials_size=meta["draft_timeline_materials_size_"])
    return e


def build_project_json(tpl: dict, timeline_id: str, now_us: int) -> dict[str, Any]:
    pj = copy.deepcopy(tpl["timelines_project"])
    pj.update(id=_uid(), main_timeline_id=timeline_id, create_time=now_us, update_time=now_us)
    pj["timelines"] = [dict(pj["timelines"][0], id=timeline_id, create_time=now_us,
                            update_time=now_us)]
    return pj


def safe_name(s: str) -> str:
    s = re.sub(r"[/\\:\x00-\x1f]+", " ", s).strip().strip(".")
    return re.sub(r"\s+", " ", s)[:80] or "draft"


def unique_folder(root: Path, name: str) -> Path:
    cand, n = root / name, 2
    while cand.exists():
        cand, n = root / f"{name} {n}", n + 1
    return cand


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _cover(tl: ClipTimeline, out: Path) -> None:
    """A frame of the cut as draft_cover.jpg; a missing cover is not fatal for CapCut."""
    at = max(0, min(tl.duration_ms // 2, tl.duration_ms - 100))
    try:
        media.run_ffmpeg(["-ss", f"{at / 1000:.3f}", "-i", str(tl.video_path), "-frames:v", "1",
                          "-vf", "scale=-2:480", "-q:v", "4", str(out)], timeout_s=120)
    except VPError:
        pass


def _read_registry(root: Path) -> dict[str, Any] | None:
    registry = root / ROOT_META
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except OSError as e:
        raise VPError("data", f"cannot read CapCut registry: {registry}") from e
    except (ValueError, RecursionError) as e:
        raise VPError("data", f"invalid CapCut registry: {registry}") from e
    if not isinstance(data, dict) or not isinstance(data.get("all_draft_store"), list):
        raise VPError("data", f"invalid CapCut registry: {registry}")
    return data


def register(root: Path, entry: dict, backup_dir: Path) -> Path | None:
    """Put `entry` first in root_meta_info.json. Saves a timestamped backup first.

    Returns the backup path (None if there was no registry yet)."""
    reg = root / ROOT_META
    backup = None
    data = _read_registry(root)
    if data is not None:
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f"root_meta_info.{time.strftime('%Y%m%d-%H%M%S')}.json"
        n = 2
        while backup.exists():
            backup = backup_dir / f"root_meta_info.{time.strftime('%Y%m%d-%H%M%S')}-{n}.json"
            n += 1
        shutil.copy2(reg, backup)
    else:
        data = {"all_draft_store": [], "draft_ids": 0, "root_path": str(root)}
    store = data["all_draft_store"]
    store.insert(0, entry)
    data["draft_ids"] = int(data.get("draft_ids") or 0) + 1
    data.setdefault("root_path", str(root))
    atomic_write(reg, _dump(data))
    return backup


def _read_made_marker(folder: Path) -> dict[str, Any] | None:
    path = folder / MADE_MARKER
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return None
        marker = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(marker, dict) or marker.get("tool") != MADE_TOOL:
        return None
    if not isinstance(marker.get("clip_id"), str) or not marker["clip_id"]:
        return None
    for field in ("job_id", "version"):
        if field not in marker or (marker[field] is not None and
                                   (not isinstance(marker[field], str) or not marker[field])):
            return None
    try:
        created_at = datetime.fromisoformat(marker["created_at"])
    except (KeyError, TypeError, ValueError):
        return None
    if created_at.utcoffset() != timedelta(0):
        return None
    return {key: marker[key] for key in ("tool", "job_id", "clip_id", "version", "created_at")}


def check_drafts(drafts_root: str | Path) -> dict[str, list[dict[str, Any]]]:
    """Inspect one drafts root, returning unregistered, stale_staging and missing_registered lists.

    Every staging directory is listed with seconds since its last directory modification.
    A missing registry is empty. Legacy rows without a stored folder path are skipped.
    """
    root = Path(drafts_root).expanduser().absolute()
    registry = _read_registry(root)
    entries = registry["all_draft_store"] if registry is not None else []

    registered = set()
    missing = []
    for entry in entries:
        stored = entry.get("draft_fold_path") if isinstance(entry, dict) else None
        if not isinstance(stored, str) or not stored.strip() or "\x00" in stored:
            continue
        folder = Path(stored)
        if not folder.is_absolute():
            # Exports using a relative root include that root in the stored folder path.
            stored_root = entry.get("draft_root_path")
            if isinstance(stored_root, str) and stored_root and folder.is_relative_to(stored_root):
                folder = folder.relative_to(stored_root)
            folder = root / folder
        try:
            info = folder.stat()
        except (FileNotFoundError, NotADirectoryError):
            info = None
        if info is not None and stat.S_ISDIR(info.st_mode):
            registered.add((info.st_dev, info.st_ino))
        else:
            missing.append({"folder": str(folder), "draft_id": entry.get("draft_id"),
                            "draft_name": entry.get("draft_name")})

    unregistered, staging = [], []
    now = time.time()
    for folder in sorted(root.iterdir()):
        try:
            info = folder.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode):
            continue
        if folder.name.startswith(STAGING_PREFIX):
            staging.append({"folder": str(folder), "age_seconds": max(0.0, now - info.st_mtime)})
        elif (info.st_dev, info.st_ino) not in registered:
            marker = _read_made_marker(folder)
            if marker is not None:
                unregistered.append({"folder": str(folder), "marker": marker})
    return {"unregistered": unregistered, "stale_staging": staging, "missing_registered": missing}


def write_draft(tl: ClipTimeline, name: str, root: Path | None = None,
                running: Callable[[], bool] = capcut_running,
                backup_dir: Path | None = None, cover: bool = True,
                opener_src: str | Path | None = None,
                dissolve_ms: int = DISSOLVE_MS,
                audio: list[AudioClip] | None = None, *, job_id: str | None = None,
                version: str | None = None) -> dict[str, Any]:
    """Create one new CapCut project folder for `tl` and register it. Never overwrites.

    `audio`: separate audio clips (source paths); each file is copied into the project's media
    folder and the draft gets audio tracks (see build_draft_info).
    Jobless or unversioned exports record null for the corresponding provenance field.
    """
    root = Path(root) if root else drafts_root()
    if running():
        raise VPError("data", "CapCut is running. Quit CapCut (Cmd+Q) and run the export again: "
                              "CapCut rewrites its project list on exit and would drop the new draft.")
    if not root.is_dir():
        raise VPError("data", f"CapCut drafts folder not found: {root}. Is CapCut desktop installed "
                              "and opened at least once? (or set VP_CAPCUT_DRAFTS)")
    _read_registry(root)  # Fail before creating anything when the draft cannot be registered.
    tpl = load_export_template()
    folder = unique_folder(root, safe_name(name))
    now_us = int(time.time() * 1_000_000)
    timeline_id, draft_id = _uid(), _uid()
    # CapCut is sandboxed: it reads ~/Movies (its drafts live there) and files the user picked by
    # hand, nothing else — a path into the job folder shows "File not accessible". So the cut is
    # copied into the project folder and the draft points at the copy.
    media_rel = Path(MEDIA_DIR) / f"{safe_name(tl.item)}_{tl.video_path.name}"
    opener_rel = Path(MEDIA_DIR) / f"{safe_name(tl.item)}_opener.mp4"
    src_tl = tl
    tl = dataclasses.replace(tl, video_path=folder / media_rel)
    project = build_project_json(tpl, timeline_id, now_us)
    opener = None
    audio = list(audio or [])
    for c in audio:
        if not Path(c.path).is_file():
            raise VPError("data", f"audio file not found: {c.path}")
    audio_rel = [Path(MEDIA_DIR) / f"audio_{n + 1:02d}_{safe_name(Path(c.path).name)}"
                 for n, c in enumerate(audio)]
    in_project = [dataclasses.replace(c, path=folder / rel) for c, rel in zip(audio, audio_rel)]

    stage = root / f"{STAGING_PREFIX}{uuid.uuid4().hex[:8]}"
    stage.mkdir()
    try:
        (stage / media_rel).parent.mkdir(parents=True)
        shutil.copy2(src_tl.video_path, stage / media_rel)
        sizes = [stage / media_rel]
        for c, rel in zip(audio, audio_rel):
            shutil.copy2(c.path, stage / rel)
            sizes.append(stage / rel)
        if opener_src:
            staged = prepare_opener(opener_src, src_tl, stage / opener_rel, dissolve_ms)
            opener = dataclasses.replace(staged, path=folder / opener_rel)
            sizes.append(stage / opener_rel)
        info = build_draft_info(tl, tpl, timeline_id, opener=opener, audio=in_project or None)
        meta = build_meta(tl, tpl, folder.name, folder, draft_id, now_us, size_of=sizes,
                          opener=opener, audio=in_project or None)
        tdir = stage / "Timelines" / timeline_id
        tdir.mkdir(parents=True)
        (stage / "draft_info.json").write_text(_dump(info), encoding="utf-8")
        (tdir / "draft_info.json").write_text(_dump(info), encoding="utf-8")
        (stage / "draft_meta_info.json").write_text(_dump(meta), encoding="utf-8")
        (stage / "Timelines" / "project.json").write_text(_dump(project), encoding="utf-8")
        if cover:
            _cover(dataclasses.replace(tl, video_path=stage / media_rel), stage / "draft_cover.jpg")
            if (stage / "draft_cover.jpg").exists():
                shutil.copy2(stage / "draft_cover.jpg", tdir / "draft_cover.jpg")
        marker = {"tool": MADE_TOOL, "job_id": job_id, "clip_id": tl.item,
                  "version": version, "created_at": now_iso()}
        (stage / MADE_MARKER).write_text(_dump(marker), encoding="utf-8")
        if folder.exists():          # appeared meanwhile: never write into an existing folder
            raise VPError("data", f"folder appeared while exporting: {folder}")
        os.rename(stage, folder)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    backup = register(root, build_root_entry(tpl, meta),
                      backup_dir or vp_home() / "capcut" / "backups")
    return {"item": tl.item, "folder": str(folder), "name": folder.name,
            "assets_folder": str(folder / MEDIA_DIR),
            "cues": len(timeline_cues(tl, opener)), "duration_ms": total_ms(tl, opener),
            "canvas": f"{tl.canvas_w}x{tl.canvas_h}",
            "opener": None if not opener else {"duration_ms": opener.duration_ms,
                                               "dissolve_ms": opener.overlap_ms,
                                               "cut_starts_at_ms": opener.shift_ms,
                                               "notes": list(opener.notes)},
            "audio_clips": len(audio),
            "audio_tracks": [t.get("name") for t in info["tracks"] if t.get("type") == "audio"],
            "registry_backup": str(backup) if backup else None}


VERSION_RE = re.compile(r"v?(\d+)")


def versions(job_root: str | Path) -> list[int]:
    """Version numbers already taken in <job>/capcut/ (any vN folder, finished or not)."""
    d = Path(job_root) / "capcut"
    if not d.is_dir():
        return []
    return sorted(int(m.group(1)) for p in d.iterdir()
                  if p.is_dir() and (m := re.fullmatch(r"v(\d+)", p.name)))


def next_version(job_root: str | Path) -> str:
    taken = versions(job_root)
    return f"v{(max(taken) + 1) if taken else 1}"


def parse_version(v: str) -> str:
    m = VERSION_RE.fullmatch(str(v).strip().lower())
    if not m or int(m.group(1)) < 1:
        raise VPError("data", f"bad version {v!r}: use v1, v2, …")
    return f"v{int(m.group(1))}"


def _clip_build(tl: ClipTimeline, name: str, audio: list[AudioClip] | None = None):
    """A TimelineBuild of one finished picture (a recording's cut, or a text job's picture when a
    caller supplies it) + subtitles (+ separate audio)."""
    from .capcut_project import TimelineBuild
    audio = list(audio or [])
    for c in audio:
        if not Path(c.path).is_file():
            raise VPError("data", f"audio file not found: {c.path}")
    media_list = [(tl.video_path, f"{safe_name(tl.item)}_{tl.video_path.name}")] + \
        [(Path(c.path), f"audio_{n + 1:02d}_{Path(c.path).name}") for n, c in enumerate(audio)]

    def build(final: Path, rels: list[Path]) -> dict[str, Any]:
        t = dataclasses.replace(tl, video_path=final / rels[0])
        aud = [dataclasses.replace(c, path=final / r) for c, r in zip(audio, rels[1:])]
        info = build_draft_info(t, load_export_template(), _uid(), audio=aud or None)
        for n, track in enumerate(info["tracks"]):          # rule K2/L3: the track's position
            for s in track["segments"]:
                s["track_render_index"] = n
        return info

    return TimelineBuild(name=name, media=media_list, build=build, cover_from=tl.video_path)


def _cover_file(src: Path, out: Path) -> None:
    """draft_cover.jpg from the middle of a video; a missing cover is not fatal for CapCut."""
    try:
        ms = media.probe(src).get("duration_ms") or 0
    except VPError:
        ms = 0
    at = max(0, ms // 2)
    try:
        media.run_ffmpeg(["-ss", f"{at / 1000:.3f}", "-i", str(src), "-frames:v", "1",
                          "-vf", "scale=-2:480", "-q:v", "4", str(out)], timeout_s=120)
    except VPError:
        pass


def export_version(job_root: str | Path, version: str | None = None, *,
                   video: str | Path | None = None, music: str | Path | None = None,
                   root: Path | None = None, running: Callable[[], bool] = capcut_running,
                   backup_dir: Path | None = None, parts: Callable[..., Any] | None = None,
                   label: str | None = None, probe: Callable[[Path], dict] | None = None,
                   make_still: Callable[..., Any] | None = None,
                   make_bed: Callable[..., Any] | None = None,
                   cover: Callable[[Path, Path], None] | None = _cover_file,
                   **volumes: float) -> dict[str, Any]:
    """Export one version of a job as a new TIMELINE in the job's one CapCut project (K17, M3).

    The project is created on the first export and found again by <job>/capcut/project.json (or
    its marker); later versions add a timeline and never touch the earlier ones. A text job's
    timeline is layered (vp.adapters.capcut_project): <job>/capcut/layers.json, else the sketches,
    else the render; `parts` (legacy hook) or `video` put one finished picture instead. A
    recording job gets one timeline per finished clip.

    <job>/capcut/vN/ is reserved first (an existing version is never overwritten), then the
    timeline is written, then <job>/capcut/vN/export.json records what went in. On any failure the
    reserved folder is removed and the project is left as it was."""
    from . import capcut_project
    from ..asks import VERSION_REMINDER
    job_root = Path(job_root).expanduser().resolve()
    if not (job_root / "request.yaml").is_file():
        raise VPError("data", f"no job in {job_root} (request.yaml missing)")
    v = parse_version(version) if version else next_version(job_root)
    vdir = job_root / "capcut" / v
    if vdir.exists():
        raise VPError("data", f"version {v} already exists ({vdir}); versions are never "
                              f"overwritten — the next free one is {next_version(job_root)}")
    if running():
        raise VPError("data", "CapCut is running. Quit CapCut (Cmd+Q) and run the export again: "
                              "CapCut rewrites its project files on exit and would drop the new timeline.")
    from .. import text as textjob
    is_text = textjob.is_text_job(job_root)
    vdir.mkdir(parents=True, exist_ok=False)
    try:
        title = (read_yaml(job_root / "request.yaml", default={}) or {}).get("title") \
            or job_root.name
        warning = version_warning(capcut_version(), load_template())
        if is_text:
            if parts:
                tl, audio, inputs = parts(job_root, v, vdir, video=video, music=music, **volumes)
                builds = [_clip_build(tl, v + (f" — {label}" if label else ""), audio)]
                inputs = dict(inputs, layers="picture")
            else:
                b, inputs = capcut_project.text_version(
                    job_root, v, vdir, video=Path(video) if video else None,
                    music=Path(music) if music else None, probe=probe, make_bed=make_bed,
                    make_still=make_still, label=label, **volumes)
                builds = [b]
        else:
            if video or music:
                raise VPError("data", "--video/--music apply to text jobs only")
            items = clip_items(job_root)
            if not items:
                raise VPError("data", "no finished clip (clips/<id>/cut.mp4) to export")
            builds = [_clip_build(build_clip_timeline(job_root, i), f"{v} — {i}") for i in items]
            inputs = {"clips": items}
        res = capcut_project.write_version(
            builds, job_root=job_root, job_id=Job(job_root).job_id, title=str(title),
            root=Path(root) if root else drafts_root(), running=running, backup_dir=backup_dir,
            cover=cover, baseline_dir=vdir / capcut_project.WRITTEN_DIR)
        warnings = [w for w in [warning, res.get("note")] + list(inputs.get("plan_warnings") or [])
                    if w]
        record = {"version": v, "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                  "kind": "text" if is_text else "recording",
                  "project": {"folder": res["folder"], "name": res["name"],
                              "created": res["created"],
                              "assets_folder": str(Path(res["folder"]) / MEDIA_DIR),
                              "main_timeline_id": res["main_timeline_id"]},
                  "timelines": res["timelines"],
                  # one row per timeline, same keys as before (older readers)
                  "drafts": [{"name": f"{res['name']} / {t['name']}", "folder": res["folder"],
                              "timeline_id": t["id"], "duration_ms": t["duration_us"] // 1000,
                              "subtitles": next((x["segments"] for x in t["tracks"]
                                                 if x["name"] == "Субтитры"
                                                 or (x["type"] == "text" and x["name"] in ("", None))),
                                                0),
                              "audio_tracks": [x["name"] for x in t["tracks"] if x["type"] == "audio"],
                              "audio_clips": sum(x["segments"] for x in t["tracks"]
                                                 if x["type"] == "audio")}
                             for t in res["timelines"]],
                  "inputs": inputs, "warning": warning, "warnings": warnings}
        atomic_write(vdir / "export.json", json.dumps(record, ensure_ascii=False, indent=1) + "\n")
    except BaseException:
        shutil.rmtree(vdir, ignore_errors=True)
        raise
    from ..projects import safe_touch
    safe_touch(job_root)
    return {**record, "folder": str(vdir), "asks_reminder": VERSION_REMINDER}


def export_job(job_root: str | Path, items: list[str] | None = None, root: Path | None = None,
               running: Callable[[], bool] = capcut_running,
               backup_dir: Path | None = None, opener: str | Path | None = None,
               dissolve_ms: int = DISSOLVE_MS, name_suffix: str = "", *,
               version: str | None = None) -> list[dict[str, Any]]:
    job_root = Path(job_root).expanduser().resolve()
    if opener and not Path(opener).expanduser().is_file():
        raise VPError("data", f"opener file not found: {opener}")
    available = clip_items(job_root)
    items = items or available
    missing = [i for i in items if i not in available]
    if missing:
        raise VPError("data", f"no finished clip (clips/<id>/cut.mp4) for: {', '.join(missing)}; "
                              f"available: {', '.join(available) or 'none'}")
    if not items:
        raise VPError("data", "no finished clip (clips/<id>/cut.mp4) to export")
    if running():
        raise VPError("data", "CapCut is running. Quit CapCut (Cmd+Q) and run the export again.")
    warning = version_warning(capcut_version(), load_template())
    job_id = Job(job_root).job_id
    out = []
    for item in items:
        tl = build_clip_timeline(job_root, item)
        name = f"{job_root.name} {item}" + (" opener" if opener else "") + name_suffix
        out.append(write_draft(tl, name, root=root, running=running, backup_dir=backup_dir,
                               opener_src=opener, dissolve_ms=dissolve_ms, job_id=job_id,
                               version=version))
        out[-1]["warning"] = warning
    return out


def version_main(argv: list[str]) -> int:
    """vp capcut <job> [--version vN] ...: one new version = a new timeline in the job's project."""
    ap = argparse.ArgumentParser(prog="vp capcut <job>",
                                 description="export a new VERSION of a job as a new timeline in "
                                             "the job's one CapCut project (separate tracks per "
                                             "layer; earlier timelines are never touched)")
    ap.add_argument("job")
    ap.add_argument("--version", help="vN (default: the next free version); never overwrites")
    ap.add_argument("--label", help="timeline name after the version, e.g. «сток по слоям»")
    ap.add_argument("--video", help="text job: put this one finished picture on the picture track "
                                    "instead of the layers (capcut/layers.json, else sketches)")
    ap.add_argument("--music", help="text job: the music file (default the newest in music/)")
    ap.add_argument("--voice-volume", type=float)
    ap.add_argument("--music-volume", type=float)
    ap.add_argument("--music-lift", type=float, help="music gain multiplier in the voice pauses")
    ap.add_argument("--drafts", help="CapCut drafts folder (default: the CapCut desktop one)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    vols = {k: getattr(a, k) for k in ("voice_volume", "music_volume", "music_lift")
            if getattr(a, k) is not None}
    from .. import runsignal
    with runsignal.step(a.job, "capcut_export"):       # run signal: route, step, outcome only
        res = export_version(a.job, a.version, video=a.video, music=a.music, label=a.label,
                             root=Path(a.drafts).expanduser() if a.drafts else None, **vols)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    pr = res["project"]
    print(f"{'CREATED PROJECT' if pr['created'] else 'PROJECT'}\t{pr['name']}\t{pr['folder']}")
    if pr.get("assets_folder"):
        print(f"assets: {pr['assets_folder']}")
    for t in res["timelines"]:
        tracks = "; ".join(f"{x['name'] or x['type']} ({x['segments']})" for x in t["tracks"])
        print(f"ADDED TIMELINE {res['version']}\t{t['name']}\ttracks: {tracks}")
    for w in res.get("warnings") or []:
        print(f"  WARNING: {w}")
    print(f"version record: {res['folder']}/export.json")
    if res.get("asks_reminder"):
        print(res["asks_reminder"])
    print("Open CapCut: the project's timeline list shows the new version next to the earlier ones.")
    return 0


def library_main(argv: list[str]) -> int:
    """vp capcut library [--json]: library items the exporter can reference by name."""
    from . import capcut_library
    ap = argparse.ArgumentParser(prog="vp capcut library",
                                 description="CapCut library items usable in capcut/layers.json")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rows = capcut_library.library_listing()
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0
    for r in rows:
        d = f"\t{r['default_s']:g} s" if r.get("default_s") else ""
        print(f"{r['kind']}\t{r['name']}\t{r['status']}{d}")
    return 0


def main(argv: list[str]) -> int:
    if argv and argv[0] == "version":
        return version_main(argv[1:])
    if argv and argv[0] == "library":
        return library_main(argv[1:])
    if argv and argv[0] == "diff":
        from . import capcut_diff
        return capcut_diff.main(argv[1:])
    if argv and argv[0] not in ("export", "check") and not argv[0].startswith("-"):
        return version_main(argv)
    ap = argparse.ArgumentParser(
        prog="vp capcut", description="CapCut desktop draft export",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="versions with separate tracks, ONE CapCut project per job, each version a new "
               "timeline in it (text jobs: every layer of capcut/layers.json on its own track, "
               "subtitles, voice phrases on their places, music lifted in the pauses):\n"
               "  vp capcut <job> [--version vN] [--label T] [--video FILE] [--music FILE]\n"
               "                  [--voice-volume X] [--music-volume X] [--music-lift X]\n"
               "                  [--drafts DIR] [--json]\n"
               "  (same as: vp capcut version <job> ...; each version -> <job>/capcut/vN/, "
               "never overwritten)\n"
               "  vp capcut library [--json]   library items layers.json can name")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version", add_help=False,
                   help="new version of a job = new timeline in its project, separate tracks: "
                        "vp capcut <job> [--version vN] — see `vp capcut version --help`")
    sub.add_parser("library", add_help=False, help="library items usable in capcut/layers.json")
    sub.add_parser("diff", add_help=False, help="compare a written version with its saved CapCut edit")
    e = sub.add_parser("export", help="make a new CapCut project per finished clip")
    e.add_argument("job")
    e.add_argument("items", nargs="*", help="clip ids (default: all finished clips)")
    e.add_argument("--drafts", help="CapCut drafts folder (default: the CapCut desktop one)")
    e.add_argument("--opener", help="a title/opener video to put before the clip")
    e.add_argument("--dissolve", type=float, default=DISSOLVE_MS / 1000,
                   help="opener -> clip cross-dissolve, seconds (0 = hard cut; default %(default)s)")
    e.add_argument("--json", action="store_true")
    c = sub.add_parser("check", help="is CapCut running; where its drafts live")
    c.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        try:
            is_running: bool | None = capcut_running()
        except VPError:
            is_running = None
        installed = capcut_version()
        drafts = drafts_root()
        # `installed`: is CapCut on this Mac at all — asked at the START of the text route, so
        # a missing CapCut is said before the work, not as an error at the last step
        res = {"running": is_running, "installed": installed is not None,
               "installed_version": installed,
               "drafts": str(drafts),
               "drafts_exists": drafts.is_dir(),
               "format": load_template()["source"]}
        if res["drafts_exists"]:
            try:
                res["orphans"] = check_drafts(drafts)   # read-only: nothing is changed
            except VPError as e:
                res["orphans_error"] = e.msg
            except OSError as e:
                res["orphans_error"] = f"cannot inspect CapCut drafts ({e.__class__.__name__})"
        res["ready"] = res["installed"] and "orphans" in res
        if a.json:
            print(json.dumps(res, ensure_ascii=False))
            return 0
        print(f"CapCut ready: {res['ready']}\nCapCut running: {res['running']}\ndrafts: {res['drafts']} "
              f"({'found' if res['drafts_exists'] else 'missing'})\n"
              f"draft format: CapCut {res['format']['capcut_app_version']}; installed: "
              f"{res['installed_version'] or 'not found'}")
        orphans = res.get("orphans") or {}
        for key, label in (("unregistered", "our project not in CapCut's list"),
                           ("stale_staging", "unfinished export folder"),
                           ("missing_registered", "listed in CapCut, folder missing")):
            for o in orphans.get(key, []):
                print(f"{label}: {o['folder']}")
        if res.get("orphans_error"):
            print(f"drafts check: {res['orphans_error']}")
        return 0
    from .. import runsignal
    with runsignal.step(a.job, "capcut_export"):       # run signal: route, step, outcome only
        res = export_job(a.job, a.items or None,
                         root=Path(a.drafts).expanduser() if a.drafts else None,
                         opener=a.opener, dissolve_ms=int(round(max(0.0, a.dissolve) * 1000)))
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        for r in res:
            print(f"CREATED {r['name']}\t{r['folder']}\t{r['cues']} subtitles\t{r['canvas']}")
            print(f"assets: {r['assets_folder']}")
            if r.get("warning"):
                print(f"  WARNING: {r['warning']}")
            if r.get("opener"):
                o = r["opener"]
                print(f"  opener: {o['duration_ms'] / 1000:g} s, the clip starts at "
                      f"{o['cut_starts_at_ms'] / 1000:g} s (subtitles moved with it)")
                for n in o["notes"]:
                    print(f"  - {n}")
        print("Open CapCut: the new projects are at the top of the project list.")
    return 0
