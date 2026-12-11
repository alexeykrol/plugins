#!/usr/bin/env python3
"""reels <job> [rNN ... | all] [--sample [rNN]]

Vertical reels in style «Живой стрим» v1 (approved by the owner 2026-12-10), ported from
~/.ai_video_pipeline/styles/zhivoy-strim-v1/build_reels.py: hook card, camera or screen-share
layout, word-timed captions, graphics on spoken words, end card with the call to watch the full
video. Names and titles come from case/params.json, cut ends from case/ends.json, graphics from
case/graphics.json (or case/fx.txt), the shared-screen layout from the person's decisions in
case/privacy-decisions.json. Output case/reels/<id>.mp4 (+ .json), captions case/tmp/<id>.ass.
Stops before rendering when a graphics anchor is not among the reel's words or a decision is missing.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402
import fxlib  # noqa: E402

W, H, FPS = 1080, 1920, 25
CARD = 3.0          # hook card, silent
LEAD = 0.5          # speaker breathes before the first word
AIR = 0.6           # freeze after the last word
OUTRO = 4.5         # call to action
TOP = 250           # top of the picture under the title plate


class Reel:
    """Everything one reel needs, computed without rendering."""

    def __init__(self, rid, frag, cut, tokens, words):
        self.rid, self.frag, self.cut = rid, frag, cut
        start, last_end = cut["start_s"], cut["last_end"]
        self.first = next(k for k, t in enumerate(tokens) if t[3] > start + 0.01)
        self.last = max(k for k, t in enumerate(tokens) if t[2] < last_end - 0.01)
        if self.last < self.first:
            raise c.Stop(f"{rid}: в субтитрах нет слов между началом и концом реза")
        before = [w["end"] for w in words if w["end"] <= start + 0.001]
        first_t = min(start, tokens[self.first][2])
        self.a = max(first_t - LEAD, (before[-1] + 0.02) if before else 0.0)
        self.b = cut["end_s"]
        self.speech = round((self.b - self.a) * FPS) / FPS
        self.total = CARD + self.speech + AIR + OUTRO


def privacy_rule(rid, segments):
    """Layout rule of a reel from the person's decisions: (window rect or None, freeze, blur rects)."""
    mine = [s for s in segments if s["scope"] == rid]
    waiting = [s["id"] for s in mine if s["rule"] is None]
    if waiting:
        raise c.Stop(f"{rid}: нет решения человека по показу экрана ({', '.join(waiting)}) "
                     "в case/privacy-decisions.json")
    windows = {tuple(s["rule"]["rects"][0]) for s in mine if s["rule"]["kind"] == "window"}
    if len(windows) > 1:
        raise c.Stop(f"{rid}: разные окна для одного рилса — нужно одно окно")
    freeze = any(s["rule"]["kind"] == "window" and s["rule"]["freeze"] for s in mine)
    blur = [r for s in mine if s["rule"]["kind"] == "blur" for r in s["rule"]["rects"]]
    return (list(windows)[0] if windows else None), freeze, blur


def ass_file(reel, tokens, spec, p, path):
    title, first, last, a, speech = reel.frag["title"], reel.first, reel.last, reel.a, reel.speech
    total = reel.total
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: Cap,Arial,76,&H00FFFFFF,&H00000000,&H80000000,-1,1,7,2,5,60,60,0
Style: Top,Arial,52,&H00000000,&H0000D7FF,&H0000D7FF,-1,3,14,0,8,60,60,70
Style: Hook,Arial,100,&H00FFFFFF,&H00000000,&H80000000,-1,1,8,3,5,70,70,0
Style: Small,Arial,52,&H0000D7FF,&H00000000,&H80000000,-1,1,5,2,5,70,70,0

[Events]
Format: Layer, Start, End, Style, Text
"""
    ev = []

    def add(start, end, style, text, layer=1):
        ev.append(f"Dialogue: {layer},{c.stamp(start)},{c.stamp(end)},{style},{text}")

    pop = r"{\fad(120,0)\fscx85\fscy85\t(0,180,\fscx100\fscy100)}"
    add(0, CARD, "Hook", r"{\pos(540,900)}" + pop + c.wrap(c.ass_text(title), 17))
    add(0, CARD, "Small", r"{\pos(540,1350)}" + c.ass_text(p["speaker_name"]))
    add(CARD, CARD + speech + AIR, "Top", c.wrap(c.ass_text(title), 30), 0)
    # captions: groups of up to 4 words, the spoken one highlighted
    groups, cur = [], []
    for k in range(first, last + 1):
        t = tokens[k]
        if cur and (len(cur) >= 4 or len(" ".join(tokens[x][0] for x in cur + [k])) > 24
                    or t[2] - tokens[cur[-1]][3] > 0.6 or tokens[cur[-1]][0][-1] in ".?!…"):
            groups.append(cur)
            cur = []
        cur.append(k)
    groups.append(cur)
    base = CARD - a
    for g, group in enumerate(groups):
        group_end = tokens[group[-1]][3] + 0.25
        if g + 1 < len(groups):
            group_end = min(group_end, tokens[groups[g + 1][0]][2])
        for n, k in enumerate(group):
            s = tokens[k][2]
            e = tokens[group[n + 1]][2] if n + 1 < len(group) else group_end
            parts = []
            for x in group:
                word = c.ass_text(tokens[x][0])
                parts.append(r"{\c&H00D7FF&}" + word + r"{\c&HFFFFFF&}" if x == k else word)
            lines, length = [[]], 0
            for x, part in zip(group, parts):
                if lines[-1] and length + len(tokens[x][0]) > 18:
                    lines.append([])
                    length = 0
                lines[-1].append(part)
                length += len(tokens[x][0]) + 1
            if e > s:
                add(base + s, base + e, "Cap", r"{\pos(540,1700)}" + r"\N".join(" ".join(x) for x in lines))
    cta = CARD + speech + AIR
    add(cta, total, "Small", r"{\pos(540,430)\c&HFFFFFF&\fs62\fad(200,0)}" + c.wrap(c.ass_text(spec["thought"]), 26))
    add(cta, total, "Hook", r"{\pos(540,820)}" + pop + r"Посмотри\Nполное видео")
    add(cta, total, "Small", r"{\pos(540,1180)}" + c.wrap(c.ass_text(p["full_title"]), 26))
    add(cta, total, "Small", r"{\pos(540,1420)\c&HFFFFFF&}" + c.ass_text(p["channel_line"]))
    path.write_text(head + "\n".join(ev) + "\n", encoding="utf-8")


def build(reel, tokens, spec, p, segments, video, chrome, out_dir, tmp):
    rid, a, b, speech, total = reel.rid, reel.a, reel.b, reel.speech, reel.total
    fw, fh = p["frame"]
    window, freeze, blur = privacy_rule(rid, segments)
    if window:
        # a reel with its own screen window is screen share from start to end (run 05.10):
        # a dark page must not be taken for the camera view
        spans = [(0.0, b - a)]
    else:
        spans = c.spans(c.screen_flags(video, a, b - a, 4, p["screen_probe"]), 4)
    share = "+".join(f"between(t,{s:.2f},{e - 0.001:.2f})" for s, e in spans) or "0"
    ass = tmp / f"{rid}.ass"
    ass_file(reel, tokens, spec, p, ass)
    cw, ch, cx, cy = p["camera_crop"]
    sw, sh, sx, sy = p["speaker_crop"]
    cam_h = round(W * ch / cw / 2) * 2
    if window:
        kx, ky, kw, kh = window
        spk_w = 760
        spk_h = round(spk_w * sh / sw / 2) * 2
        scr_h = round(W * kh / kw / 2) * 2
        spk_x, spk_y = (W - spk_w) // 2, 235
        scr_y = spk_y + spk_h + 8
        screen_crop = f"crop={kw}:{kh}:{kx}:{ky},"
    else:
        spk_w = W
        spk_h = round(W * sh / sw / 2) * 2
        scr_h = round(W * fh / fw / 2) * 2
        spk_x, spk_y = 0, TOP
        scr_y = TOP + spk_h + 20
        screen_crop = ""
    # "freeze": the screen stays on its first frame (a private window pops up later)
    hold = f",trim=end_frame=1,loop=loop=-1:size=1,setpts=N/{FPS}/TB" if freeze else ""
    cta = CARD + speech + AIR
    overlays, missing = fxlib.plan(rid, spec, tokens, reel.first, reel.last, a, CARD, speech, tmp / "png", chrome)
    if missing:
        raise c.Stop(f"{rid}: привязки графики не найдены в словах: {missing}")
    fx_inputs, fx_chain, fx_out = fxlib.graph(overlays, "vfx", 1)
    graph = (
        f"[0:v]fps={FPS},setpts=PTS-STARTPTS,split=4[c0][c1][c2][c3raw];"
        + c.blur_chain("c3raw", "c3", blur, "pb") + ";" +
        f"[c0]crop={cw}:{ch}:{cx}:{cy},scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        f"boxblur=12:2,eq=brightness=-0.18,scale={W}:{H}[bg];"
        # camera layout; every other 7 s a slight punch-in so the shot is not static
        f"[c1]crop={cw}:{ch}:{cx}:{cy},scale={W}:{cam_h},split[n][z0];"
        f"[z0]crop=iw/1.12:ih/1.12:(iw-ow)/2:(ih-oh)/3,scale={W}:{cam_h}[z];"
        f"[n][z]overlay=0:0:enable='gte(mod(t,14),7)'[cam];"
        f"[bg][cam]overlay=0:{TOP}[a];"
        # screen share: speaker large on top, the shared screen (or only the chosen window) below
        f"[c2]crop={sw}:{sh}:{sx}:{sy},scale={spk_w}:{spk_h}[spk];"
        f"[c3]{screen_crop}scale={W}:{scr_h}:flags=lanczos{hold}[scr];"
        f"color=c=0x101018:s={W}x{H}:r={FPS}[dark];"
        f"[dark][spk]overlay={spk_x}:{spk_y}:shortest=1[d1];[d1][scr]overlay=0:{scr_y}:shortest=1[b];"
        f"[a][b]overlay=0:0:enable='{share}':shortest=1,trim=duration={speech:.3f},"
        f"tpad=start_mode=clone:start_duration={CARD}:stop_mode=clone:stop_duration={AIR + OUTRO},"
        f"drawbox=x=0:y=0:w=iw:h=ih:color=black@0.62:t=fill:enable='lt(t,{CARD})',"
        f"drawbox=x=0:y=0:w=iw:h=ih:color=black@0.88:t=fill:enable='gte(t,{cta:.3f})'[vfx];"
        + (fx_chain + ";" if fx_chain else "") +
        f"color=c=0xFFD700:s={W}x14:r={FPS}[bar];"
        f"[{fx_out}][bar]overlay=x='-w+w*t/{total:.3f}':y={H}-14:shortest=1,subtitles='{ass.name}',"
        f"fade=t=out:st={total - 0.4:.3f}:d=0.4,format=yuv420p[v];"
        # real silence samples before and after: a delay filter left a timestamp hole that players skip
        f"[0:a]atrim=duration={speech:.3f},asetpts=PTS-STARTPTS,loudnorm=I=-14:TP=-1.5:LRA=11,"
        f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
        f"apad=whole_dur={speech:.3f},atrim=duration={speech:.3f},"
        f"afade=t=in:d=0.05,afade=t=out:st={speech - 0.03:.3f}:d=0.03[sp];"
        f"anullsrc=r=48000:cl=stereo,atrim=duration={CARD}[s0];"
        f"anullsrc=r=48000:cl=stereo,atrim=duration={AIR + OUTRO}[s1];"
        f"[s0][sp][s1]concat=n=3:v=0:a=1,asetpts=N/SR/TB[au]"
    )
    out = out_dir / f"{rid}.mp4"
    c.ff(["-v", "error", "-y", "-ss", f"{a:.3f}", "-t", f"{speech:.3f}", "-i", str(video),
          *fx_inputs, "-filter_complex", graph, "-map", "[v]", "-map", "[au]", "-t", f"{total:.3f}",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "160k",
          "-ac", "2", "-movflags", "+faststart", str(out)], cwd=tmp)
    c.write_json(out_dir / f"{rid}.json", {
        "a": a, "speech": speech, "total": total, "card": CARD, "end_s": b, "last_end": reel.cut["last_end"],
        "layout": "window" if window else "auto", "window": list(window) if window else None,
        "freeze": freeze, "blur": [list(r) for r in blur]})
    print(f"{rid}: {total:.1f} с, графики {len(overlays)}, экран {sum(e - s for s, e in spans):.0f} с"
          f"{' (окно ' + ','.join(map(str, window)) + ')' if window else ''}, "
          f"первое «{tokens[reel.first][0]}», последнее «{tokens[reel.last][0]}», запись {a:.2f}–{b:.2f}")


def main(argv):
    ap = argparse.ArgumentParser(prog="reels")
    ap.add_argument("job")
    ap.add_argument("ids", nargs="*", help="rNN ... или all (по умолчанию все)")
    ap.add_argument("--sample", nargs="?", const="", default=None, help="образец: один рилс (первый или указанный)")
    args = ap.parse_args(argv)
    job = c.job_dir(args.job)
    p = c.params(job)
    video = c.recording(job)
    words = c.words(job)
    tokens = c.tokens(job, words)
    frags = c.fragments(job)
    cuts = c.read_json(job / "case" / "ends.json", "точных концов (case/ends.json) — запустите ends")
    spec, spec_name = fxlib.load(job / "case")
    if spec is None:
        raise c.Stop("нет раскадровки графики: case/graphics.json (или case/fx.txt)")
    order = sorted(frags, key=lambda r: frags[r]["start_ms"])
    if args.sample is not None:
        ids = [args.sample] if args.sample else order[:1]
    elif not args.ids or args.ids == ["all"]:
        ids = sorted(frags)
    else:
        ids = args.ids
    problems = []
    for rid in ids:
        if rid not in frags:
            problems.append(f"{rid}: нет в fragments.yaml")
        elif rid not in cuts:
            problems.append(f"{rid}: нет точного конца в case/ends.json")
        elif rid not in spec:
            problems.append(f"{rid}: нет раскадровки в {spec_name}")
        else:
            problems += fxlib.spec_problems(rid, spec[rid])
    if problems:
        raise c.Stop("; ".join(problems), c.EXIT_CHECK)
    reels = {rid: Reel(rid, frags[rid], cuts[rid], tokens, words) for rid in ids}
    # every anchor must sound in its reel; otherwise stop before anything is rendered
    for rid, reel in reels.items():
        _, missing = fxlib.plan(rid, spec[rid], tokens, reel.first, reel.last, reel.a, CARD, reel.speech, None)
        if missing:
            problems.append(f"{rid}: не найдены в словах {missing}")
        if reel.speech > 180:
            problems.append(f"{rid}: речь {reel.speech:.0f} с — дольше 3 минут")
    if problems:
        raise c.Stop("; ".join(problems), c.EXIT_CHECK)
    segments = c.privacy(job, p["frame"])
    for rid in ids:
        privacy_rule(rid, segments)
    chrome = c.chrome()
    out_dir, tmp = c.case_dir(job, "reels"), c.case_dir(job, "tmp")
    for rid in ids:
        build(reels[rid], tokens, spec[rid], p, segments, video, chrome, out_dir, tmp)
    print(f"готово рилсов: {len(ids)} в {out_dir}")
    return c.EXIT_OK


if __name__ == "__main__":
    c.run_main(main)
