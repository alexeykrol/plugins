#!/usr/bin/env python3
"""Transcribe speech in downloaded videos (OpenAI audio API) and extract preview frames.

    transcribe.py SHORTCODE [SHORTCODE ...]
    transcribe.py --all-pending

For every video of a post:
- ffmpeg extracts 3 evenly spaced frames (<video>_frame_1.jpg ..) for Claude to look at
  (done even without an OpenAI key);
- ffmpeg extracts mono 16 kHz audio, which is POSTed to /v1/audio/transcriptions (urllib, no SDK).
  Per-video result: <video>.transcript.txt; per-post result: transcript.txt.
Idempotent: existing frames and transcripts are skipped.
No key -> transcription is skipped with a note, frames are still made.

Retries: only HTTP 5xx and timeouts/connection errors, at most 3 attempts with backoff.
401/403 -> terminal (exit 3). 429 (rate limit or quota) -> stop (exit 3).
Persistent connection failure -> stop (exit 4).
"""
import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import s2m_common as c  # noqa: E402

API_URL = "https://api.openai.com/v1/audio/transcriptions"
DEFAULT_MODEL = "gpt-transcribe"
MAX_UPLOAD = 24 * 1024 * 1024
SEGMENT_SECONDS = 1200
ATTEMPTS = 3
TIMEOUT = 300


class AuthError(Exception):
    """Terminal: bad key, no access, or quota/rate limit."""


class TransportError(Exception):
    """Network keeps failing after bounded retries."""


# ---------- multipart ----------

def build_multipart(fields, files, boundary=None):
    """fields: [(name, value)]; files: [(name, filename, content_type, bytes)].
    Returns (body: bytes, content_type: str)."""
    boundary = boundary or "saved2md-" + uuid.uuid4().hex
    out = []
    for name, value in fields:
        out.append(("--%s\r\n" % boundary).encode())
        out.append(('Content-Disposition: form-data; name="%s"\r\n\r\n' % name).encode())
        out.append(str(value).encode("utf-8"))
        out.append(b"\r\n")
    for name, filename, ctype, data in files:
        out.append(("--%s\r\n" % boundary).encode())
        out.append(('Content-Disposition: form-data; name="%s"; filename="%s"\r\n'
                    % (name, filename.replace('"', "_"))).encode())
        out.append(("Content-Type: %s\r\n\r\n" % ctype).encode())
        out.append(data)
        out.append(b"\r\n")
    out.append(("--%s--\r\n" % boundary).encode())
    return b"".join(out), "multipart/form-data; boundary=%s" % boundary


def post_transcription(key, audio_path, model, language=None, sleep=time.sleep):
    data = Path(audio_path).read_bytes()
    fields = [("model", model), ("response_format", "json")]
    if language:
        fields.append(("language", language))
    body, ctype = build_multipart(fields, [("file", Path(audio_path).name, "audio/mp4", data)])
    last = None
    for attempt in range(ATTEMPTS):
        req = urllib.request.Request(API_URL, data=body, method="POST", headers={
            "Authorization": "Bearer " + key, "Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            text = payload.get("text") if isinstance(payload, dict) else None
            if not isinstance(text, str):
                raise ValueError("response has no text")
            return text
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:300]
            except Exception:  # noqa: BLE001
                pass
            if e.code in (401, 403):
                raise AuthError("OpenAI rejected the key (HTTP %d)." % e.code)
            if e.code == 429:
                raise AuthError("OpenAI rate limit or quota exhausted (HTTP 429). %s" % detail)
            if 500 <= e.code < 600:
                last = "HTTP %d" % e.code
            else:
                raise RuntimeError("OpenAI HTTP %d: %s" % (e.code, detail))
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            last = "%s: %s" % (type(e).__name__, getattr(e, "reason", e))
        if attempt < ATTEMPTS - 1:
            sleep(2 * (2 ** attempt))
    raise TransportError("OpenAI unreachable after %d attempts (%s)" % (ATTEMPTS, last))


# ---------- ffmpeg ----------

def probe(ffmpeg, video):
    """(duration_seconds, has_audio) parsed from `ffmpeg -i` output."""
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", str(video)], capture_output=True,
                       text=True, errors="replace", timeout=120)
    err = r.stderr
    dur = 0.0
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return dur, bool(re.search(r"Stream #.*Audio:", err))


def extract_frames(ffmpeg, video, duration, count=3):
    made = []
    for k in range(1, count + 1):
        out = video.with_name("%s_frame_%d.jpg" % (video.stem, k))
        if out.exists():
            made.append(out)
            continue
        t = duration * k / (count + 1) if duration > 0 else float(k - 1)
        r = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-ss", "%.2f" % t, "-i", str(video),
                            "-frames:v", "1", "-q:v", "3", "-vf", "scale='min(1080,iw)':-2",
                            str(out)], capture_output=True, text=True, timeout=120)
        if r.returncode == 0 and out.exists():
            made.append(out)
    return made


def extract_audio(ffmpeg, video, tmpdir):
    """Mono 16 kHz AAC (m4a); split into segments if larger than the upload limit."""
    out = Path(tmpdir) / (video.stem + ".m4a")
    r = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1",
                        "-ar", "16000", "-c:a", "aac", "-b:a", "32k", str(out)],
                       capture_output=True, text=True, timeout=1800)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError("ffmpeg audio extraction failed: %s" % r.stderr[-300:])
    if out.stat().st_size <= MAX_UPLOAD:
        return [out]
    pattern = str(Path(tmpdir) / (video.stem + "_part%03d.m4a"))
    r = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(out), "-f", "segment",
                        "-segment_time", str(SEGMENT_SECONDS), "-c", "copy", pattern],
                       capture_output=True, text=True, timeout=1800)
    parts = sorted(Path(tmpdir).glob(video.stem + "_part*.m4a"))
    if r.returncode != 0 or not parts:
        raise RuntimeError("ffmpeg could not split long audio: %s" % r.stderr[-300:])
    return parts


def paragraphize(text):
    sents = re.split(r"(?<=[.!?。！？])\s+", text.strip())
    paras = [" ".join(sents[i:i + 5]) for i in range(0, len(sents), 5)]
    return "\n\n".join(p for p in paras if p.strip())


# ---------- per post ----------

def post_transcript_path(post_dir):
    return post_dir / "transcript.txt"


def compose_post_transcript(post_dir, videos):
    """Write transcript.txt once every video has its own transcript. Returns True if written."""
    parts = []
    for v in videos:
        t = v.with_name(v.name + ".transcript.txt")
        if not t.exists():
            return False
        parts.append(t.read_text(encoding="utf-8").strip())
    if len(videos) == 1:
        text = parts[0]
    else:
        text = "\n\n".join("### Video %d\n\n%s" % (i, p or "_No speech_")
                           for i, p in enumerate(parts, 1))
        if not any(parts):
            text = ""
    post_transcript_path(post_dir).write_text(text + ("\n" if text else ""), encoding="utf-8")
    return True


def process_post(post_dir, ffmpeg, key, model, language, result):
    videos = c.media_files(post_dir)["videos"]
    if not videos:
        return
    for v in videos:
        duration, has_audio = probe(ffmpeg, v)
        result["frames"] += len(extract_frames(ffmpeg, v, duration))
        tfile = v.with_name(v.name + ".transcript.txt")
        if tfile.exists():
            continue
        if not has_audio:
            tfile.write_text("", encoding="utf-8")
            continue
        if not key:
            continue
        with tempfile.TemporaryDirectory(prefix="saved2md-") as tmp:
            chunks = extract_audio(ffmpeg, v, tmp)
            texts = [post_transcription(key, ch, model, language) for ch in chunks]
        text = paragraphize(" ".join(t.strip() for t in texts if t))
        tfile.write_text(text + ("\n" if text else ""), encoding="utf-8")
    if compose_post_transcript(post_dir, videos):
        body = post_transcript_path(post_dir).read_text(encoding="utf-8").strip()
        (result["transcribed"] if body else result["no_speech"]).append(post_dir.name)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Transcribe videos of downloaded posts")
    ap.add_argument("shortcodes", nargs="*")
    ap.add_argument("--all-pending", action="store_true",
                    help="every downloaded post with video but no transcript.txt")
    ap.add_argument("--model", default=os.environ.get("SAVED2MD_TRANSCRIBE_MODEL", DEFAULT_MODEL))
    ap.add_argument("--language", help="ISO-639-1 hint, e.g. en, ru (optional)")
    args = ap.parse_args(argv)

    cfg = c.load_config()
    ffmpeg = c.find_tool("ffmpeg")
    if not ffmpeg:
        c.emit("DONE", {"status": "failed", "error": "ffmpeg is not installed (brew install ffmpeg)"})
        return 2
    if not args.shortcodes and not args.all_pending:
        ap.error("give shortcodes or --all-pending")
    dirs = c.post_dirs(cfg, args.shortcodes or None)
    if args.all_pending:
        dirs = [d for d in dirs if c.media_files(d)["videos"]
                and not post_transcript_path(d).exists()]
    key, _source = c.resolve_openai_key(cfg)

    result = {"status": "ok", "transcribed": [], "no_speech": [], "skipped_existing": 0,
              "frames": 0, "no_key": key is None, "errors": []}
    if key is None:
        result["note"] = ("No OpenAI key found: speech was not transcribed. Set OPENAI_API_KEY or "
                          "point setup.py --openai-key-file to a file with OPENAI_API_KEY=...")
    code = 0
    for i, d in enumerate(dirs, 1):
        if post_transcript_path(d).exists() and all(
                v.with_name("%s_frame_3.jpg" % v.stem).exists() for v in c.media_files(d)["videos"]):
            result["skipped_existing"] += 1
            continue
        c.emit("PROGRESS", {"event": "post", "shortcode": d.name, "i": i, "of": len(dirs)})
        try:
            process_post(d, ffmpeg, key, args.model, args.language, result)
        except AuthError as e:
            result["status"], result["error"] = "failed", str(e)
            code = 3
            break
        except TransportError as e:
            result["status"], result["error"] = "failed", str(e)
            code = 4
            break
        except Exception as e:  # noqa: BLE001 — one bad video must not stop the rest
            result["errors"].append({"shortcode": d.name, "error": str(e)[:300]})
    c.emit("DONE", result)
    return code


if __name__ == "__main__":
    sys.exit(main())
