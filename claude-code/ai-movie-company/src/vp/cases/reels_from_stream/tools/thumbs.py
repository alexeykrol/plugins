#!/usr/bin/env python3
"""thumbs <job> --candidates | thumbs <job>

Three cover variants of the full video, 1280x720 under 2 MB, from real frames (ported from run
14.09 build_thumbs.py: frame + headless Chrome page over it). The person chooses one before upload.
--candidates: case/thumbs/candidates.jpg — numbered camera frames c01..c24 over the kept recording
  (case/thumbs/candidates.json maps them to the recording).
Without it: reads case/thumbs.json written by Elsa — three variants (schema in TOOLS.md) — and
  writes case/thumbs/cover-<name>.jpg and covers-sheet.jpg. Exit 1 if a cover breaks the limits.
"""
import argparse
import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402
import _plan  # noqa: E402

W, H = 1280, 720
SIZE_MAX = 2 * 1024 * 1024
COUNT = 24
LOOK = "eq=contrast=1.08:saturation=1.18:brightness=0.02,unsharp=5:5:0.6"
LAYOUTS = {"bottom": "wide", "right": "left"}

CSS = """*{margin:0;padding:0;box-sizing:border-box}body{width:1280px;height:720px;overflow:hidden;
font-family:'Arial Black',Arial,sans-serif}img{position:absolute;left:0;top:0;width:1280px;height:720px}
.shade{position:absolute;inset:0}.t{position:absolute;color:#fff;line-height:1.02;text-transform:uppercase;
-webkit-text-stroke:14px #000;paint-order:stroke fill;text-shadow:0 8px 24px rgba(0,0,0,.7)}
.y{color:#ffd700}.tag{position:absolute;background:#e5202e;color:#fff;padding:10px 24px;border-radius:12px;
text-transform:uppercase;transform:rotate(-3deg);box-shadow:0 8px 20px rgba(0,0,0,.5)}"""
# shrink every .fit block until it fits its box (the text length is Elsa's, the fit is code's)
FIT = """<script>for(const e of document.querySelectorAll('.fit')){let s=parseFloat(e.dataset.size);
const mw=parseFloat(e.dataset.w),mh=parseFloat(e.dataset.h);e.style.fontSize=s+'px';
while((e.scrollWidth>mw||e.scrollHeight>mh)&&s>24){s-=4;e.style.fontSize=s+'px';}}</script>"""


def lines(text):
    return "<br>".join(html.escape(x.strip()) for x in (text or "").split("\n") if x.strip())


def page(layout, v, frame_name):
    title, accent, tag = lines(v.get("title")), lines(v.get("accent")), html.escape(v.get("tag") or "")
    if layout == "bottom":
        body = ('<div class="shade" style="background:linear-gradient(transparent 55%,rgba(0,0,0,.85))"></div>'
                + (f'<div class="tag" style="left:34px;top:34px;font-size:50px">{tag}</div>' if tag else "")
                + '<div class="t y fit" data-size="122" data-w="1240" data-h="300" style="left:20px;width:1240px;'
                f'bottom:30px;text-align:center">{title}'
                + (f'<br><span style="color:#fff">{accent}</span>' if accent else "") + "</div>")
    else:
        body = ('<div class="shade" style="background:linear-gradient(90deg,transparent 38%,rgba(0,0,0,.82) 72%)"></div>'
                '<div class="t fit" data-size="104" data-w="700" data-h="560" style="right:44px;top:100px;'
                f'width:700px;text-align:right">{title}'
                + (f'<br><span class="y" style="font-size:1.4em">{accent}</span>' if accent else "") + "</div>"
                + (f'<div class="tag" style="right:56px;bottom:56px;font-size:40px">{tag}</div>' if tag else ""))
    return f"<!doctype html><meta charset='utf-8'><style>{CSS}</style><img src='{frame_name}'>{body}{FIT}"


def candidates(job, p, video, out):
    """Camera frames (no shared screen) at keyframes over the kept part of the recording."""
    plan_path = job / "case" / "full-plan.json"
    info = c.probe(video)
    ranges = [[0.0, info["duration"]]]
    if plan_path.is_file():
        r, errors, _ = _plan.resolve(c.read_json(plan_path, "плана"), c.cues(job), c.words(job), info["duration"])
        if r:
            ranges = r["ranges"]
    keys = [k for k in c.keyframes(video) if any(a <= k < b for a, b in ranges)]
    work = c.case_dir(job, "tmp", "thumbs")
    for old in work.glob("k-*.jpg"):
        old.unlink()
    w, h, x, y = p["screen_probe"]
    raw = work / "probe.raw"
    c.ff(["-v", "error", "-y", "-skip_frame", "nokey", "-i", str(video), "-filter_complex",
          f"[0:v]split[p][t];[p]crop={w}:{h}:{x}:{y},scale=1:1,format=gray[pp];[t]scale=430:-2[tt]",
          "-map", "[pp]", "-fps_mode", "passthrough", "-f", "rawvideo", str(raw),
          "-map", "[tt]", "-fps_mode", "passthrough", "-q:v", "4", "-start_number", "0", str(work / "k-%05d.jpg")])
    flags = raw.read_bytes()
    all_keys = c.keyframes(video)
    pool = [(t, work / f"k-{i:05d}.jpg") for i, t in enumerate(all_keys)
            if i < len(flags) and flags[i] <= 30 and t in keys and (work / f"k-{i:05d}.jpg").is_file()]
    if not pool:
        raise c.Stop("нет кадров камеры без показа экрана")
    step = max(len(pool) / COUNT, 1)
    chosen = [pool[int(k * step)] for k in range(min(COUNT, len(pool)))]
    mapping = {f"c{n:02d}": round(t, 2) for n, (t, _) in enumerate(chosen, 1)}
    listing = work / "cand.txt"
    listing.write_text("".join(f"file '{f}'\nduration 1\n" for _, f in chosen), encoding="utf-8")
    rows = (len(chosen) + 5) // 6
    cell_h = round(430 * p["frame"][1] / p["frame"][0] / 2) * 2
    ev = [f"Dialogue: 0,0:00:00.00,0:00:10.00,L,{{\\pos({(k % 6) * 436 + 8},{(k // 6) * (cell_h + 6) + 6})}}c{k + 1:02d}"
          for k in range(len(chosen))]
    ass = work / "cand.ass"
    ass.write_text(f"[Script Info]\nScriptType: v4.00+\nPlayResX: {6 * 436 - 6}\nPlayResY: {rows * (cell_h + 6) - 6}\n\n"
                   "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, "
                   "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
                   "Style: L,Arial,30,&H0000D7FF,&H00000000,&HC0000000,-1,3,5,0,7,0,0,0\n\n[Events]\n"
                   "Format: Layer, Start, End, Style, Text\n" + "\n".join(ev) + "\n", encoding="utf-8")
    plain = work / "cand.png"
    c.ff(["-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing.name,
          "-vf", f"tile=6x{rows}:padding=6:color=0x101018", "-frames:v", "1", plain.name], cwd=work)
    c.ff(["-v", "error", "-y", "-i", plain.name, "-vf", f"subtitles={ass.name}", "-frames:v", "1", "-q:v", "3",
          str(out / "candidates.jpg")], cwd=work)
    c.write_json(out / "candidates.json", mapping)
    print(f"кадры-кандидаты: {out / 'candidates.jpg'} ({len(chosen)} шт.)")
    return c.EXIT_OK


def check_spec(spec, mapping):
    """Problems of case/thumbs.json (empty list = fine)."""
    out = []
    variants = spec.get("variants") if isinstance(spec, dict) else None
    if not isinstance(variants, list) or len(variants) != 3:
        return ["нужно ровно три варианта обложки (variants)"]
    names = [v.get("name") for v in variants if isinstance(v, dict)]
    if len(set(names)) != 3 or any(not isinstance(n, str) or not n.isalnum() for n in names):
        out.append("у вариантов должны быть разные короткие имена (a, b, c)")
    for v in variants:
        if not isinstance(v, dict):
            out.append("вариант должен быть объектом")
            continue
        if v.get("frame") not in mapping:
            out.append(f"{v.get('name')}: кадр {v.get('frame')!r} не из candidates.json")
        if v.get("layout") not in LAYOUTS:
            out.append(f"{v.get('name')}: layout — bottom или right")
        if not isinstance(v.get("title"), str) or not v["title"].strip():
            out.append(f"{v.get('name')}: нет текста title")
    return out


def main(argv):
    ap = argparse.ArgumentParser(prog="thumbs")
    ap.add_argument("job")
    ap.add_argument("--candidates", action="store_true")
    args = ap.parse_args(argv)
    job = c.job_dir(args.job)
    p = c.params(job)
    video = c.recording(job)
    out = c.case_dir(job, "thumbs")
    if args.candidates:
        return candidates(job, p, video, out)
    mapping = c.read_json(out / "candidates.json", "кадров-кандидатов — запустите thumbs --candidates")
    spec = c.read_json(job / "case" / "thumbs.json", "вариантов обложек (case/thumbs.json)")
    problems = check_spec(spec, mapping)
    if problems:
        raise c.Stop("; ".join(problems), c.EXIT_CHECK)
    chrome = c.chrome()
    bad, made = [], []
    for v in spec["variants"]:
        name = f"cover-{v['name']}"
        cw, ch, cx, cy = p["thumb_crops"][LAYOUTS[v["layout"]]]
        back = out / f"{name}-frame.png"
        c.ff(["-v", "error", "-y", "-ss", f"{mapping[v['frame']]:.2f}", "-i", str(video), "-frames:v", "1",
              "-vf", f"crop={cw}:{ch}:{cx}:{cy},scale={W}:{H}:flags=lanczos,{LOOK}", str(back)])
        src = out / f"{name}.html"
        src.write_text(page(v["layout"], v, back.name), encoding="utf-8")
        png = out / f"{name}.png"
        c._run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={W},{H}",
                "--force-device-scale-factor=1", f"--user-data-dir={c.case_dir(job, 'tmp', 'chrome')}",
                f"--screenshot={png}", src.as_uri()])
        jpg = out / f"{name}.jpg"
        c.ff(["-v", "error", "-y", "-i", str(png), "-vf", f"scale={W}:{H}", "-q:v", "2", str(jpg)])
        dims = c.fp(["-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                     "-of", "csv=p=0:s=x", str(jpg)], text=True).strip()
        info = dict(zip(("width", "height"), (int(x) for x in dims.split("x"))))
        size = jpg.stat().st_size
        ok = (info["width"], info["height"]) == (W, H) and size < SIZE_MAX
        if not ok:
            bad.append(name)
        made.append(jpg)
        print(f"{jpg.name}: {info['width']}x{info['height']}, {size / 1024:.0f} КБ — {'ок' if ok else 'НЕ ГОДИТСЯ'}")
    sheet = out / "covers-sheet.jpg"
    c.ff(["-v", "error", "-y", *[a for m in made for a in ("-i", str(m))], "-filter_complex",
          "".join(f"[{k}:v]scale=640:360[s{k}];" for k in range(3)) + "[s0][s1][s2]hstack=inputs=3",
          "-frames:v", "1", "-q:v", "3", str(sheet)])
    print(f"три обложки на одном листе: {sheet}")
    return c.EXIT_CHECK if bad else c.EXIT_OK


if __name__ == "__main__":
    c.run_main(main)
