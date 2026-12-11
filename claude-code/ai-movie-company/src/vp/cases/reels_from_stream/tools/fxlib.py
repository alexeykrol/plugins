"""Infographics for reels (style v1): graphics spec -> transparent PNGs (headless Chrome) + timed overlays.

Every element is anchored to a spoken word, so it appears exactly when the word sounds.
Spec: case/graphics.json, or case/fx.txt in the text format of style v1 (fx.example.txt).
"""
import hashlib
import html
import json
import os
import re
import subprocess
from pathlib import Path

KINDS = {"emoji": 1, "rain": 1, "plate": 1, "stat": 2, "vs": 2, "cross": 1, "list": 2, "flow": 1}  # min args
LOW_Y, PANEL_H = 1080, 480
LENGTH = {"emoji": 1.6, "rain": 2.0, "plate": 2.8, "stat": 3.2, "vs": 3.6, "cross": 2.5}
LOW = {"plate", "stat", "vs", "cross", "list", "flow"}
COLORS = ["#FFD700", "#FF4D6D", "#37E2D5", "#B388FF", "#7CFF6B"]


def norm(t):
    return re.sub(r"[^0-9a-zа-я]", "", t.lower().replace("ё", "е"))


def parse_text(text):
    """fx.txt: '== rNN | main thought' then lines 'anchor words | type | args...'."""
    spec = {}
    for block in re.split(r"^== ", text, flags=re.M)[1:]:
        lines = [x for x in block.strip().split("\n") if x.strip()]
        rid, thought = (x.strip() for x in lines[0].split("|", 1))
        events = []
        for line in lines[1:]:
            parts = [x.strip() for x in line.split("|")]
            events.append((parts[0], parts[1] if len(parts) > 1 else "", parts[2:]))
        spec[rid] = {"thought": thought, "events": events}
    return spec


def parse_json(data):
    """graphics.json: {rNN: {thought, events: [{anchor, type, args: [...]}]}} (same content as fx.txt)."""
    spec = {}
    for rid, item in data.items():
        events = [(e["anchor"], e["type"], [str(a) for a in e.get("args", [])]) for e in item.get("events", [])]
        spec[rid] = {"thought": item["thought"], "events": events}
    return spec


def load(case):
    """Graphics spec of the job: case/graphics.json, else case/fx.txt. Returns (spec, file name)."""
    path = Path(case) / "graphics.json"
    if path.is_file():
        return parse_json(json.loads(path.read_text(encoding="utf-8"))), path.name
    path = Path(case) / "fx.txt"
    if path.is_file():
        return parse_text(path.read_text(encoding="utf-8")), path.name
    return None, None


def spec_problems(rid, item):
    """Format problems of one reel's spec (types and argument counts)."""
    out = []
    if not item.get("thought", "").strip():
        out.append(f"{rid}: нет главной мысли для финальной карточки")
    for anchor, kind, args in item.get("events", []):
        if kind not in KINDS:
            out.append(f"{rid}: «{anchor}» — неизвестный тип {kind!r}")
        elif len(args) < KINDS[kind]:
            out.append(f"{rid}: «{anchor}» — для {kind} нужно аргументов: {KINDS[kind]}")
        elif kind in ("list", "flow") and any("@" not in x for x in args[-1].split(";")):
            out.append(f"{rid}: «{anchor}» — пункты {kind} пишутся как «подпись@слово ; ...»")
    return out


def finder(tokens, first, last, missing):
    words = [norm(tokens[k][0]) for k in range(first, last + 1)]

    def find(anchor, after):
        want = [norm(x) for x in anchor.split() if norm(x)]
        for begin in (after, 0):
            for i in range(begin, len(words) - len(want) + 1):
                if all(words[i + n].startswith(w[:max(len(w) - 2, 4)] if len(w) > 4 else w)
                       for n, w in enumerate(want)):
                    return i
        missing.append(anchor)
        return None

    return find


CSS = """*{margin:0;padding:0;box-sizing:border-box}
html,body{background:transparent;width:%dpx;height:%dpx;overflow:hidden;
font-family:'Arial Black',Arial,'Apple Color Emoji',sans-serif;font-weight:900}
.panel{width:100%%;height:100%%;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;padding:20px}
.card{border-radius:36px;box-shadow:0 14px 30px rgba(0,0,0,.55);max-width:1000px;text-align:center}
.plate{color:#101018;padding:30px 44px;font-size:70px;line-height:1.12;transform:rotate(-2deg);border:7px solid #101018}
.plate .e{font-size:92px;display:block;margin-bottom:6px}
.stat{background:rgba(16,16,24,.92);padding:24px 50px 34px;border:8px solid}
.stat b{display:block;line-height:1.05}
.stat span{display:block;color:#fff;font-size:42px;margin-top:10px;font-family:Arial;font-weight:700}
.vs{display:flex;flex-direction:column;gap:18px;width:920px}
.vs div{border-radius:30px;padding:26px 30px;font-size:52px;color:#fff;box-shadow:0 10px 24px rgba(0,0,0,.5)}
.cross{background:#fff;color:#101018;padding:38px 50px;font-size:72px;position:relative;border:7px solid #FF1F3D}
.cross:after,.cross:before{content:'';position:absolute;left:3%%;right:3%%;top:48%%;height:16px;background:#FF1F3D;
transform:rotate(-7deg);border-radius:8px}
.cross:before{transform:rotate(7deg)}
.title{background:#101018;color:#FFD700;font-size:42px;padding:12px 34px;border-radius:24px;margin-bottom:14px}
.row{width:860px;background:rgba(255,255,255,.96);color:#101018;font-size:44px;padding:16px 28px;border-radius:24px;
margin-top:10px;border-left:22px solid;text-align:left;box-shadow:0 8px 18px rgba(0,0,0,.45)}
.hidden{visibility:hidden}
.arrow{color:#FFD700;font-size:34px;line-height:30px;text-shadow:0 3px 8px #000;margin-top:4px}
.emoji{width:100%%;height:100%%;display:flex;align-items:center;justify-content:center;font-size:170px;
font-family:'Apple Color Emoji';filter:drop-shadow(0 10px 16px rgba(0,0,0,.6))}
.drop{position:absolute;font-family:'Apple Color Emoji';filter:drop-shadow(0 6px 10px rgba(0,0,0,.5))}"""


def shot(body, w, h, folder, chrome):
    page = f"<!doctype html><meta charset=utf-8><style>{CSS % (w, h)}</style>{body}"
    name = hashlib.sha1(page.encode()).hexdigest()[:16]
    png = folder / f"{name}.png"
    if not png.exists():
        src = folder / f"{name}.html"
        src.write_text(page, encoding="utf-8")
        subprocess.run([chrome, "--headless", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                        "--default-background-color=00000000", f"--user-data-dir={folder / f'profile-{os.getpid()}'}",
                        f"--window-size={w},{h}", f"--screenshot={png}", src.as_uri()],
                       check=True, capture_output=True, timeout=90)
    return png


def e(text):
    return html.escape(text, quote=False)


def body_for(kind, args, color):
    if kind == "plate":
        icon = f"<span class=e>{args[1]}</span>" if len(args) > 1 else ""
        return f"<div class=panel><div class='card plate' style='background:{color}'>{icon}{e(args[0])}</div></div>"
    if kind == "stat":
        size = 190 if len(args[0]) <= 4 else 140 if len(args[0]) <= 7 else 78
        return (f"<div class=panel><div class='card stat' style='border-color:{color}'>"
                f"<b style='color:{color};font-size:{size}px'>{e(args[0])}</b><span>{e(args[1])}</span></div></div>")
    if kind == "vs":
        return (f"<div class=panel><div class=vs><div style='background:#B3122E'>❌ {e(args[0])}</div>"
                f"<div style='background:#12803C'>✅ {e(args[1])}</div></div></div>")
    return f"<div class=panel><div class='card cross'>{e(args[0])}</div></div>"


def plan(rid, spec, tokens, first, last, a, card, speech, folder, chrome=None):
    """Return overlays [{png, start, end, x, y, anim}] on the reel timeline and the anchors not found.
    With chrome=None nothing is drawn (png=None): used to check anchors before any rendering."""
    missing, out, after, side = [], [], 0, 0
    if chrome:
        folder.mkdir(parents=True, exist_ok=True)

    def shot_(body, w, h, f):
        return shot(body, w, h, f, chrome) if chrome else None

    find = finder(tokens, first, last, missing)
    limit = card + speech

    def when(i):
        return card + tokens[first + i][2] - a

    for n, (anchor, kind, args) in enumerate(spec["events"]):
        i = find(anchor, after)
        if i is None:
            continue
        after = i
        t0, color = max(when(i) - 0.08, card), COLORS[n % len(COLORS)]
        if kind == "emoji":
            png = shot_(f"<div class=emoji>{args[0]}</div>", 260, 260, folder)
            out.append(dict(png=png, start=t0, end=t0 + LENGTH[kind], x=10 if side % 2 == 0 else 810,
                            y=290 + 60 * (side % 3), anim="wiggle", zone="top"))
            side += 1
        elif kind == "rain":
            spots = [(70, 80, 120), (820, 30, 150), (430, 300, 90), (930, 420, 100), (40, 520, 140),
                     (260, 20, 100), (640, 160, 110), (150, 330, 80), (760, 560, 120), (470, 640, 100)]
            drops = "".join(f"<div class=drop style='left:{x}px;top:{y}px;font-size:{int(s * 1.45)}px'>{args[0]}</div>"
                            for x, y, s in spots)
            png = shot_(drops, 1080, 800, folder)
            out.append(dict(png=png, start=t0, end=t0 + LENGTH[kind], x=0, y=0, anim="fall", zone="rain"))
        elif kind in ("list", "flow"):
            raw = args[-1].split(";")
            items, times, pos = [], [], i
            for item in raw:
                label, key = (x.strip() for x in item.rsplit("@", 1))
                j = find(key, pos)
                pos = j if j is not None else pos
                items.append(label)
                times.append(max(when(pos) - 0.08, times[-1] + 0.5 if times else t0))
            after = pos
            title = f"<div class=title>{e(args[0])}</div>" if kind == "list" else ""
            for k in range(len(items)):
                rows = []
                for m, label in enumerate(items):
                    hide = " hidden" if m > k else ""
                    if kind == "flow" and m:
                        rows.append(f"<div class='arrow{hide}'>▼</div>")
                    rows.append(f"<div class='row{hide}' style='border-color:{COLORS[m % len(COLORS)]}'>{e(label)}</div>")
                png = shot_(f"<div class=panel>{title}{''.join(rows)}</div>", 1080, 640, folder)
                end = times[k + 1] if k + 1 < len(items) else times[k] + 2.6
                out.append(dict(png=png, start=times[k], end=end, x=0, y=LOW_Y + PANEL_H - 640,
                                anim="fade" if k == 0 else "none", zone="low", group=n))
        else:
            png = shot_(body_for(kind, args, color), 1080, PANEL_H, folder)
            out.append(dict(png=png, start=t0, end=t0 + LENGTH[kind], x=0, y=LOW_Y, anim="slide", zone="low", group=n))
    # one card at a time in the lower zone; nothing outlives the speech
    low = [o for o in out if o["zone"] == "low"]
    for current, nxt in zip(low, low[1:]):
        current["end"] = min(current["end"], nxt["start"])
    for o in out:
        o["end"] = min(o["end"], limit)
    return [o for o in out if o["end"] - o["start"] > 0.3], missing


def graph(overlays, base_label, first_input):
    """ffmpeg inputs and filter chain putting overlays on [base_label]; returns (inputs, chain, out_label)."""
    inputs, chain, label = [], [], base_label
    for k, o in enumerate(overlays):
        s, d = o["start"], o["end"] - o["start"]
        inputs += ["-loop", "1", "-framerate", "25", "-t", f"{d:.3f}", "-i", str(o["png"])]
        pre = "format=rgba"
        x, y = f"{o['x']}", f"{o['y']}"
        if o["anim"] == "wiggle":
            pre += ",rotate=a='0.22*sin(t*11)':c=none:ow=iw:oh=ih,fade=t=in:d=0.12:alpha=1"
            y = f"{o['y']}+90*pow(max(0,1-(t-{s:.3f})/0.25),2)"
        elif o["anim"] == "slide":
            pre += f",fade=t=in:d=0.15:alpha=1,fade=t=out:st={max(d - 0.15, 0):.3f}:d=0.15:alpha=1"
            x = f"{o['x']}+{1 if k % 2 else -1}*700*pow(max(0,1-(t-{s:.3f})/0.28),3)"
            y = f"{o['y']}+7*sin((t-{s:.3f})*4)"
        elif o["anim"] == "fade":
            pre += ",fade=t=in:d=0.2:alpha=1"
        elif o["anim"] == "fall":
            pre += f",fade=t=in:d=0.15:alpha=1,fade=t=out:st={max(d - 0.4, 0):.3f}:d=0.4:alpha=1"
            y = f"150+(t-{s:.3f})*420"
        out = f"fx{k}"
        chain.append(f"[{first_input + k}:v]{pre},setpts=PTS+{s:.3f}/TB[p{k}]")
        chain.append(f"[{label}][p{k}]overlay=x='{x}':y='{y}':eof_action=pass:"
                     f"enable='between(t,{s:.3f},{o['end'] - 0.001:.3f})'[{out}]")
        label = out
    return inputs, ";".join(chain), label
