"""Shared helpers of the case `reels-from-stream` tools (stdlib only).

A job is the folder `.../<recording>/Elsa`; its parent holds exactly one `*_cut.mp4`.
Work files go to `<job>/case/`. Exit codes of every tool: 0 ok, 1 check failed, 2 cannot run.
"""
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

EXIT_OK, EXIT_CHECK, EXIT_ERROR = 0, 1, 2
# Filler sounds, tested on the raw word without punctuation (recognisers write "Э-э-э,", "М-м").
FILLER_RE = re.compile(r"^(э+|м+|эм|ам|мэ)$")


class Stop(Exception):
    """A plain-language reason to stop; the tool prints it and exits with `code`."""

    def __init__(self, message, code=EXIT_ERROR):
        super().__init__(message)
        self.code = code


def run_main(main):
    """Run a tool's main(argv) and turn Stop into a printed line and an exit code."""
    try:
        code = main(sys.argv[1:])
    except Stop as stop:
        print(f"СТОП: {stop}", flush=True)
        code = stop.code
    sys.exit(code or 0)


# ---------------------------------------------------------------- job and files

def job_dir(arg):
    job = Path(arg).expanduser().resolve()
    if not job.is_dir():
        raise Stop(f"папка задания не найдена: {arg}")
    return job


def case_dir(job, *parts):
    path = job.joinpath("case", *parts)
    path.mkdir(parents=True, exist_ok=True)
    return path


def recording(job):
    found = sorted(job.parent.glob("*_cut.mp4"))
    if len(found) != 1:
        raise Stop(f"рядом с папкой задания должна быть ровно одна запись *_cut.mp4, найдено {len(found)}")
    return found[0]


def read_json(path, what):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Stop(f"нет файла {what}: {path}")
    except ValueError as exc:
        raise Stop(f"файл {what} не читается как JSON: {exc}")


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def words(job):
    """Measured words of the recording: [{word, start, end}] in seconds."""
    data = read_json(job / "_cut.json", "времён слов (_cut.json)")
    out = [w for s in data.get("segments", []) for w in s.get("words", [])]
    if not out:
        raise Stop("в _cut.json нет слов с временами")
    return out


# ---------------------------------------------------------------- text helpers

def norm(text):
    return re.sub(r"[^0-9a-zа-я]", "", text.lower().replace("ё", "е"))


def is_filler(raw):
    n = re.sub(r"[^a-zа-яё]", "", raw.lower())
    return not n or bool(FILLER_RE.match(n))


def seconds(text):
    h, m, s = text.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s.replace(",", "."))


def stamp(t):
    """ASS time."""
    cs = int(round(max(t, 0) * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def srt_time(t):
    ms = int(round(max(t, 0) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def clock(t):
    """0:00 / 1:02:03 as YouTube writes chapter marks."""
    s = int(t)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def wrap(text, width):
    lines = [""]
    for w in text.split():
        if lines[-1] and len(lines[-1]) + 1 + len(w) > width:
            lines.append(w)
        else:
            lines[-1] = f"{lines[-1]} {w}".strip()
    return r"\N".join(lines)


def ass_text(text):
    """Text safe inside an ASS event (no override blocks from the input)."""
    return text.replace("{", "(").replace("}", ")").replace("\n", " ")


# ---------------------------------------------------------------- subtitles and alignment

def cues(job):
    """Proofread subtitles: [{n, start, end, text}] in file order."""
    path = job / "subtitles.srt"
    if not path.is_file():
        raise Stop("нет subtitles.srt (вычитанные субтитры движка)")
    out = []
    for block in path.read_text(encoding="utf-8").replace("\r", "").strip().split("\n\n"):
        lines = block.strip().split("\n")
        if len(lines) < 2 or " --> " not in lines[1]:
            continue
        a, b = (seconds(x) for x in lines[1].split(" --> "))
        out.append({"n": int(lines[0]), "start": a, "end": b, "text": " ".join(lines[2:])})
    return out


def tokens(job, measured):
    """Proofread tokens with times: [[text, cue, start, end]], aligned to measured words.

    Ported from style v1 build_reels.py: exact matches take the measured time; corrected
    words are spread evenly between measured neighbours.
    """
    out = []
    for cue in cues(job):
        for t in cue["text"].split():
            if norm(t):
                out.append([t, cue["n"], None, None])
            elif out:
                out[-1][0] += " " + t
    if not out:
        raise Stop("в subtitles.srt нет текста")
    matcher = difflib.SequenceMatcher(None, [norm(t[0]) for t in out], [norm(w["word"]) for w in measured],
                                      autojunk=False)
    for i, j, n in matcher.get_matching_blocks():
        for k in range(n):
            out[i + k][2], out[i + k][3] = measured[j + k]["start"], measured[j + k]["end"]
    i = 0
    while i < len(out):
        if out[i][2] is None:
            j = i
            while j < len(out) and out[j][2] is None:
                j += 1
            a = out[i - 1][3] if i else 0.0
            b = out[j][2] if j < len(out) else a + 0.3 * (j - i)
            step = max(b - a, 0.05) / (j - i)
            for k in range(i, j):
                out[k][2], out[k][3] = a + step * (k - i), a + step * (k - i + 1)
            i = j
        else:
            i += 1
    return out


# ---------------------------------------------------------------- fragments.yaml (restricted reader)

def _scalar(lines):
    """Join a YAML scalar that may span indented lines (plain, 'single' or "double" quoted)."""
    text = " ".join(x.strip() for x in lines).strip()
    if text.startswith("'") and text.endswith("'") and len(text) >= 2:
        return text[1:-1].replace("''", "'")
    if text.startswith('"') and text.endswith('"') and len(text) >= 2:
        return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if text in ("null", "~"):
        return None
    return text


def parse_fragments(text):
    """Fragments of `fragments.yaml` written by the engine: {id: {type, start_ms, end_ms, first_cue,
    last_cue, title, text}}. Only the flat two-space fields of each `- id:` item are read."""
    out = {}
    for chunk in re.split(r"\n- id: ", "\n" + text)[1:]:
        lines = chunk.split("\n")
        rid = _scalar([lines[0]])
        fields, key, buf = {}, None, []
        for line in lines[1:]:
            m = re.match(r"^  ([a-z_]+):(.*)$", line)
            if m:
                if key:
                    fields[key] = _scalar(buf)
                key, buf = m.group(1), [m.group(2)]
            elif key and line.startswith("    "):
                buf.append(line)
            elif line and not line.startswith(" "):
                break
        if key:
            fields[key] = _scalar(buf)
        out[rid] = fields
    return out


def fragments(job):
    path = job / "fragments.yaml"
    if not path.is_file():
        raise Stop("нет fragments.yaml: сначала просмотр фрагментов человеком")
    out = {}
    for rid, f in parse_fragments(path.read_text(encoding="utf-8")).items():
        if (f.get("type") or "reel") != "reel":
            continue
        try:
            out[rid] = {"id": rid, "start_ms": int(f["start_ms"]), "end_ms": int(f["end_ms"]),
                        "first_cue": int(f["first_cue"]), "last_cue": int(f["last_cue"]),
                        "title": f.get("title") or "", "text": f.get("text") or ""}
        except (KeyError, TypeError, ValueError):
            raise Stop(f"фрагмент {rid} в fragments.yaml без start_ms/end_ms/first_cue/last_cue")
    if not out:
        raise Stop("в fragments.yaml нет рилсов")
    return out


# ---------------------------------------------------------------- programs

def program(name):
    env = {"ffmpeg": "VP_FFMPEG", "ffprobe": "VP_FFPROBE"}[name]
    path = os.environ.get(env) or shutil.which(name)
    if not path:
        raise Stop(f"не найден {name}: поставьте FFmpeg или укажите путь в {env}")
    return path


def ff(args, **kw):
    """Run ffmpeg; on failure stop with its last error lines."""
    return _run([program("ffmpeg"), "-hide_banner", *args], **kw)


def fp(args, **kw):
    return _run([program("ffprobe"), *args], **kw)


def _run(cmd, capture=True, cwd=None, text=False):
    res = subprocess.run(cmd, capture_output=capture, cwd=cwd, text=text)
    if res.returncode != 0:
        err = res.stderr if isinstance(res.stderr, str) else (res.stderr or b"").decode("utf-8", "replace")
        tail = " | ".join(err.strip().splitlines()[-3:])
        raise Stop(f"{Path(cmd[0]).name} завершился с ошибкой: {tail}")
    return res.stdout


CHROME_PLACES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
]


def chrome():
    """Google Chrome for drawing cards: VP_CHROME, standard macOS places, then PATH."""
    places = [os.environ.get("VP_CHROME", "")] + CHROME_PLACES
    for p in places:
        if p and Path(p).expanduser().is_file():
            return str(Path(p).expanduser())
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if shutil.which(name):
            return shutil.which(name)
    raise Stop("не найден Google Chrome (рисует графику и обложки): поставьте его или укажите путь в VP_CHROME")


def probe(video):
    """Frame size, fps, duration and the first video timestamp of a file."""
    out = fp(["-v", "error", "-select_streams", "v:0", "-show_entries",
              "stream=width,height,r_frame_rate,start_time:format=duration", "-of", "json", str(video)], text=True)
    data = json.loads(out)
    s = data["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return {"width": int(s["width"]), "height": int(s["height"]), "fps": round(int(num) / int(den), 3),
            "start": float(s.get("start_time") or 0), "duration": float(data["format"]["duration"])}


def duration(path):
    out = fp(["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], text=True)
    return float(out.strip())


def keyframes(video):
    out = fp(["-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0",
              str(video)], text=True)
    return sorted(float(p.split(",")[0]) for p in out.split() if ",K" in p)


# ---------------------------------------------------------------- params

PARAMS_FILE = "params.json"


def params(job):
    p = read_json(job / "case" / PARAMS_FILE, "параметров (case/params.json) — запустите params")
    for key in ("speaker_name", "channel_name", "channel_line", "full_title", "frame", "camera_crop",
                "speaker_crop", "screen_probe", "verify_crop", "thumb_crops", "series_playlist"):
        if key not in p:
            raise Stop(f"в case/params.json нет поля {key}: запустите params заново")
    return p


# ---------------------------------------------------------------- screen share and privacy

def screen_flags(video, a, d, fps, probe_crop):
    """True per sample where the screen is shared: the left edge of the frame is not black
    (detector of style v1). Samples at `fps` from `a` for `d` seconds."""
    w, h, x, y = probe_crop
    raw = ff(["-v", "error", "-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", str(video),
              "-vf", f"fps={fps},crop={w}:{h}:{x}:{y},scale=1:1,format=gray", "-f", "rawvideo", "-"])
    return [v > 30 for v in raw]


def spans(flags, rate):
    """Runs of True as (start, end) seconds, relative to the first sample."""
    out, start = [], None
    for k, flag in enumerate(list(flags) + [False]):
        if flag and start is None:
            start = k / rate
        elif not flag and start is not None:
            out.append((start, k / rate))
            start = None
    return out


DECISION_RE = re.compile(r"^(keep|window|blur)\b(.*)$")


def parse_decision(text, frame):
    """'keep' | 'window x,y,w,h [freeze]' | 'blur x,y,w,h [x,y,w,h ...]' -> dict; raises Stop."""
    if not isinstance(text, str) or not DECISION_RE.match(text.strip()):
        raise Stop(f"решение «{text}» не понято: нужно keep | window x,y,w,h | blur x,y,w,h")
    kind, rest = DECISION_RE.match(text.strip()).groups()
    if kind == "keep":
        if rest.strip():
            raise Stop(f"решение «{text}»: после keep ничего не пишется")
        return {"kind": "keep"}
    parts = rest.split()
    freeze = kind == "window" and parts and parts[-1] == "freeze"
    if freeze:
        parts = parts[:-1]
    rects = []
    for part in parts:
        try:
            x, y, w, h = (int(v) for v in part.split(","))
        except ValueError:
            raise Stop(f"решение «{text}»: прямоугольник «{part}» нужен как x,y,w,h в пикселях записи")
        x, y, w, h = x // 2 * 2, y // 2 * 2, w // 2 * 2, h // 2 * 2
        if w < 16 or h < 16 or x < 0 or y < 0 or x + w > frame[0] or y + h > frame[1]:
            raise Stop(f"решение «{text}»: прямоугольник {part} вне кадра {frame[0]}x{frame[1]}")
        rects.append((x, y, w, h))
    if not rects or (kind == "window" and len(rects) != 1):
        raise Stop(f"решение «{text}»: window — ровно один прямоугольник, blur — один или несколько")
    return {"kind": kind, "rects": rects, "freeze": bool(freeze)}


def privacy(job, frame):
    """Segments of privacy.json (the finder) with the person's decisions from
    privacy-decisions.json ({segment id: decision or null}); `rule` is None while undecided."""
    data = read_json(job / "case" / "privacy.json", "проверки экрана (case/privacy.json) — запустите privacy")
    extra_path = job / "case" / "privacy-decisions.json"
    extra = read_json(extra_path, "решений по экрану (case/privacy-decisions.json)") if extra_path.is_file() else {}
    if not isinstance(extra, dict):
        raise Stop("case/privacy-decisions.json: нужен объект {id куска: решение}")
    out = []
    for seg in data.get("segments", []):
        decision = extra.get(seg["id"])
        out.append(dict(seg, decision=decision, rule=parse_decision(decision, frame) if decision else None))
    return out


def undecided(segments, scope):
    return [s["id"] for s in segments if s["scope"] == scope and s["rule"] is None]


def blur_chain(label_in, label_out, rects, tag):
    """ffmpeg filter text blurring rectangles of [label_in] into [label_out]."""
    if not rects:
        return f"[{label_in}]null[{label_out}]"
    chain, cur = [f"[{label_in}]split={len(rects) + 1}[{tag}b0]" + "".join(f"[{tag}s{k}]" for k in range(len(rects)))], f"{tag}b0"
    for k, (x, y, w, h) in enumerate(rects):
        nxt = label_out if k + 1 == len(rects) else f"{tag}b{k + 1}"
        chain.append(f"[{tag}s{k}]crop={w}:{h}:{x}:{y},boxblur=24:4[{tag}r{k}]")
        chain.append(f"[{cur}][{tag}r{k}]overlay={x}:{y}[{nxt}]")
        cur = nxt
    return ";".join(chain)
