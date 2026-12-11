#!/usr/bin/env python3
"""full <job> [--intro]

The full video as in run 14.09 (approved): hook, labelled highlights, "А теперь — всё по
порядку", then the recording without the cut stretches; before every chapter a card with its
title and lead-in, and over the first seconds of the chapter its title on top of the picture
(finding of run 05.10); a closing card with the main points (if the plan has them) and the
subscribe card. The recording is stream-copied between keyframes; only cards, moments, edges up
to a keyframe, chapter-title seconds and stretches the person chose to blur or crop are rendered.
Input case/full-plan.json (checked as by full-plan-check), case/params.json, the person's
decisions in case/privacy-decisions.json for the `full-*` screen segments.
Output case/full/: full.mp4, full.srt (subtitles, not burned), chapters.txt (for the
description), cuts.md (what was cut and why), timeline.json (for verify-full).
--intro builds only the opening and the first 20 s of the first chapter: case/full/intro-sample.mp4.
"""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402
import _plan  # noqa: E402

INTRO_BODY = 20.0
ENC_BASE = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-profile:v", "high", "-level", "5.0",
            "-pix_fmt", "yuv420p", "-bf", "2", "-f", "mpegts"]
POP = r"{\fad(100,0)\fscx80\fscy80\t(0,200,\fscx100\fscy100)}"


class Timeline:
    def __init__(self, t0, fps, keys):
        self.t0, self.fps, self.keys, self.items = t0, fps, keys, []

    def frame(self, t):
        return round((t - self.t0) * self.fps)

    def clock(self, n):
        return self.t0 + n / self.fps

    def total(self):
        return sum(s["n"] for s in self.items)

    def piece(self, kind, n, **extra):
        if n > 0:
            self.items.append(dict(kind=kind, n=n, at=self.total(), **extra))

    def keep(self, a, b):
        """Re-encode only up to the next keyframe and after the last one; copy what lies between."""
        inner = [k for k in self.keys if a <= k <= b]
        if len(inner) >= 2:
            k1, k2 = inner[0], inner[-1]
            self.piece("encode", k1 - a, first=a)
            self.piece("copy", k2 - k1, first=k1)
            self.piece("encode", b - k2, first=k2)
        else:
            self.piece("encode", b - a, first=a)

    def emit(self, a, b, rule, chapter, title_until):
        """Kept source frames a..b of a chapter: privacy rule, chapter title on top, or plain copy."""
        title = chapter if a < title_until else None
        if rule:
            self.piece("encode", b - a, first=a, rule=rule, title=title, title_until=title_until)
        elif title:
            ks = [k for k in self.keys if title_until <= k < b]
            if ks:
                self.piece("encode", ks[0] - a, first=a, title=title, title_until=title_until)
                self.keep(ks[0], b)
            else:
                self.piece("encode", b - a, first=a, title=title, title_until=title_until)
        else:
            self.keep(a, b)


def split(a, b, zones):
    """Frames a..b split at privacy zones: [(x, y, rule or None)]."""
    cuts = sorted({a, b} | {z for z0, z1, _ in zones for z in (z0, z1) if a < z < b})
    out = []
    for x, y in zip(cuts, cuts[1:]):
        rule = next((r for z0, z1, r in zones if z0 <= x and y <= z1), None)
        out.append((x, y, rule))
    return out


def zone_rule(a, b, zones):
    """Rule of a moment touching a privacy zone (the whole moment follows it, the safe side)."""
    return next((r for z0, z1, r in zones if z0 < b and a < z1), None)


def build_timeline(r, p, tl, zones):
    """Pieces of the whole video; returns chapter marks [(frame on the new timeline, title)]."""
    fps = tl.fps
    for m in r["hook"]:
        a, b = tl.frame(m["from"]), tl.frame(m["to"])
        tl.piece("moment", b - a, first=a, role="hook", title=m["title"], rule=zone_rule(a, b, zones))
    count = len(r["highlights"])
    for k, m in enumerate(r["highlights"], 1):
        tl.piece("card", round(_plan.TEASER_CARD * fps), role="teaser", lines=[m["title"]],
                 small=f"лучшее из этого видео · {k} из {count}", whoosh=True)
        a, b = tl.frame(m["from"]), tl.frame(m["to"])
        tl.piece("moment", b - a, first=a, role="teaser", title=m["title"], rule=zone_rule(a, b, zones))
    tl.piece("card", round(_plan.BOUNDARY_CARD * fps), role="boundary", lines=["А ТЕПЕРЬ —", "ВСЁ ПО ПОРЯДКУ"],
             small="", whoosh=True)
    marks = [(0, "Лучшее из этого видео")]
    ranges = [(tl.frame(a), tl.frame(b)) for a, b in r["ranges"]]
    starts = [tl.frame(ch["t"]) for ch in r["chapters"]] + [tl.frame(r["end"]) + 1]
    total_ch = len(r["chapters"])
    for k, ch in enumerate(r["chapters"]):
        marks.append((tl.total(), ch["title"]))
        tl.piece("card", round(_plan.chapter_card(ch["lead_in"]) * fps), role="chapter", number=k + 1,
                 of=total_ch, lines=[ch["title"]], lead=ch["lead_in"], whoosh=True)
        lo, hi = starts[k], starts[k + 1]
        title_until = lo + round(_plan.TITLE_ON_TOP * fps)
        for a, b in ranges:
            a, b = max(a, lo), min(b, hi)
            if b <= a:
                continue
            for x, y, rule in split(a, b, zones):
                tl.emit(x, y, rule, {"number": k + 1, "title": ch["title"]}, title_until)
    if r["theses"]:
        marks.append((tl.total(), "Главное из этого видео"))
        tl.piece("card", round(_plan.THESES_CARD * fps), role="theses", lines=r["theses"], whoosh=True)
    tl.piece("card", round(_plan.OUTRO_CARD * fps), role="outro", lines=["ПОДПИШИСЬ", p["channel_line"]],
             small="смотри и короткие ролики из этого стрима", whoosh=False)
    return marks


def head(w, h):
    k = h / 1440   # sizes of run 14.09 were set for a 1440-high frame
    def px(v):
        return round(v * k)
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: Cap,Arial,{px(100)},&H00FFFFFF,&H00000000,&H80000000,-1,1,{px(8)},3,2,{px(600)},{px(600)},{px(80)}
Style: Head,Arial,{px(130)},&H00000000,&H0000D7FF,&H0000D7FF,-1,3,{px(24)},0,8,{px(200)},{px(200)},{px(80)}
Style: Badge,Arial,{px(62)},&H00000000,&H0000D7FF,&H0000D7FF,-1,3,{px(16)},0,7,{px(80)},{px(80)},{px(70)}
Style: Big,Arial,{px(150)},&H0000D7FF,&H00000000,&H80000000,-1,1,{px(8)},3,5,{px(300)},{px(300)},0
Style: Small,Arial,{px(68)},&H00FFFFFF,&H00000000,&H80000000,-1,1,{px(4)},1,5,{px(300)},{px(300)},0
Style: List,Arial,{px(76)},&H00FFFFFF,&H00000000,&H80000000,-1,1,{px(4)},1,7,{px(420)},{px(420)},0
Style: Plate,Arial,{px(60)},&H00181010,&H0000D7FF,&H0000D7FF,-1,3,{px(16)},0,7,{px(40)},{px(40)},{px(40)}

[Events]
Format: Layer, Start, End, Style, Text
"""


def captions(tokens, a, length):
    """Burned word captions of a moment (run 14.09): groups of up to 5 words, spoken one yellow."""
    mine = [k for k in range(len(tokens)) if tokens[k][2] >= a - 0.02 and tokens[k][3] <= a + length + 0.05]
    if not mine:
        return []
    groups, cur = [], []
    for k in mine:
        if cur and (len(cur) >= 5 or len(" ".join(tokens[x][0] for x in cur + [k])) > 34
                    or tokens[k][2] - tokens[cur[-1]][3] > 0.6 or tokens[cur[-1]][0][-1] in ".?!…"):
            groups.append(cur)
            cur = []
        cur.append(k)
    groups.append(cur)
    out = []
    for g, group in enumerate(groups):
        group_end = tokens[group[-1]][3] + 0.25
        if g + 1 < len(groups):
            group_end = min(group_end, tokens[groups[g + 1][0]][2])
        for m, k in enumerate(group):
            x = tokens[k][2]
            y = tokens[group[m + 1]][2] if m + 1 < len(group) else min(group_end, a + length)
            line = " ".join(r"{\c&H00D7FF&}" + c.ass_text(tokens[i][0]) + r"{\c&HFFFFFF&}" if i == k
                            else c.ass_text(tokens[i][0]) for i in group)
            if y > x:
                out.append(("Cap", x - a, y - a, line))
    return out


def card_events(s, length, w, h):
    cx, k = w // 2, h / 1440
    ev = []
    if s["role"] == "theses":
        ev.append(("Big", 0, length, rf"{{\pos({cx},{round(230 * k)})}}ГЛАВНОЕ ИЗ ЭТОГО ВИДЕО"))
        for n, line in enumerate(s["lines"]):
            ev.append(("List", 0.4 + n * 0.9, length, rf"{{\pos({round(420 * k)},{round((450 + n * 180) * k)})\fad(250,0)}}"
                       + f"{n + 1}.  {c.ass_text(line)}"))
    elif s["role"] == "chapter":
        ev.append(("Small", 0, length, rf"{{\pos({cx},{round(330 * k)})\c&H00D7FF&\fad(200,0)}}"
                   + f"Глава {s['number']} из {s['of']}"))
        ev.append(("Big", 0, length, rf"{{\pos({cx},{round(620 * k)})}}" + POP + c.wrap(c.ass_text(s["lines"][0]), 32)))
        ev.append(("Small", 0.3, length, rf"{{\pos({cx},{round(1020 * k)})\fad(300,0)}}" + c.wrap(c.ass_text(s["lead"]), 60)))
    else:
        ev.append(("Big", 0, length, POP + r"\N".join(c.ass_text(x) for x in s["lines"])))
        if s.get("small"):
            ev.append(("Small", 0, length, rf"{{\pos({cx},{round(1080 * k)})}}" + c.ass_text(s["small"])))
    return ev


def privacy_filter(rule, w, h, fps):
    """Filter text for a stretch the person chose to blur or reduce to a window."""
    if rule["kind"] == "blur":
        return c.blur_chain("0:v", "pv", rule["rects"], "z")
    x, y, rw, rh = rule["rects"][0]
    hold = f",trim=end_frame=1,loop=loop=-1:size=1,setpts=N/{fps}/TB" if rule["freeze"] else ""
    return (f"[0:v]crop={rw}:{rh}:{x}:{y}{hold},scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x101018,setsar=1[pv]")


def render(tl, tokens, video, p, work):
    w, h = p["frame"]
    fps = tl.fps
    enc = ENC_BASE[:ENC_BASE.index("-f")] + ["-r", str(int(fps))] + ENC_BASE[ENC_BASE.index("-f"):]
    hd = head(w, h)
    files = []
    for i, s in enumerate(tl.items):
        out = work / f"{i:04d}.ts"
        n, length = s["n"], s["n"] / fps
        if s["kind"] == "copy":
            c.ff(["-v", "error", "-y", "-ss", f"{tl.clock(s['first']) + 0.001:.3f}", "-i", str(video), "-an",
                  "-c:v", "copy", "-frames:v", str(n), "-bsf:v", "h264_mp4toannexb", "-f", "mpegts", str(out)])
        else:
            events = []
            if s["kind"] == "moment":
                if s["role"] == "hook":
                    events.append(("Head", 0, length, POP + c.ass_text(s["title"])))
                else:
                    events.append(("Badge", 0, length, "★ ЛУЧШЕЕ ИЗ ЭТОГО ВИДЕО"))
                events += captions(tokens, tl.clock(s["first"]), length)
            elif s["kind"] == "card":
                events = card_events(s, length, w, h)
            elif s.get("title"):
                until = min((s["title_until"] - s["first"]) / fps, length)
                events.append(("Plate", 0, until, r"{\fad(250,250)}" + f"{s['title']['number']}. "
                               + c.ass_text(s["title"]["title"])))
            ass = work / f"{i:04d}.ass"
            ass.write_text(hd + "".join(f"Dialogue: 1,{c.stamp(a)},{c.stamp(b)},{st},{t}\n" for st, a, b, t in events),
                           encoding="utf-8")
            if s["kind"] == "card":
                c.ff(["-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x101018:s={w}x{h}:r={fps:g}",
                      "-vf", f"subtitles={ass.name}", "-frames:v", str(n), *enc, out.name], cwd=work)
            else:
                pre = privacy_filter(s["rule"], w, h, fps) + ";" if s.get("rule") else ""
                src = "pv" if pre else "0:v"
                graph = f"{pre}[{src}]fps={fps:g},setpts=PTS-STARTPTS,subtitles={ass.name}[v]"
                c.ff(["-v", "error", "-y", "-ss", f"{tl.clock(s['first']) - 0.01:.3f}", "-i", str(video),
                      "-filter_complex", graph, "-map", "[v]", "-frames:v", str(n), *enc, out.name], cwd=work)
        got = c.fp(["-v", "error", "-select_streams", "v", "-count_packets", "-show_entries",
                    "stream=nb_read_packets", "-of", "csv=p=0", str(out)], text=True)
        got = int(got.split()[0].strip(","))
        if got != n:
            raise c.Stop(f"кусок {i} ({s['kind']}): {got} кадров вместо {n}")
        files.append(f"file '{out.name}'\nduration {length:.4f}\n")
    (work / "list.txt").write_text("".join(files), encoding="utf-8")
    silent = work / "video.mp4"
    c.ff(["-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", silent.name], cwd=work)

    # one continuous sound track with exactly the same lengths as the picture pieces
    spans = []
    for s in tl.items:
        if s["kind"] == "card":
            spans.append((None, s["n"], s["whoosh"]))
        elif (spans and spans[-1][0] is not None and s["kind"] != "moment" and spans[-1][2] == "body"
              and spans[-1][0] + spans[-1][1] == s["first"]):
            spans[-1] = (spans[-1][0], spans[-1][1] + s["n"], "body")
        else:
            spans.append((s["first"], s["n"], "moment" if s["kind"] == "moment" else "body"))
    inputs, chains, labels, index = [], [], [], 0
    for i, (first, n, extra) in enumerate(spans):
        length = n / fps
        if first is None:
            if extra:
                chains.append(f"anoisesrc=color=pink:r=48000:a=0.5:d=0.8,highpass=f=400,lowpass=f=3500,"
                              f"afade=t=in:d=0.25:curve=exp,afade=t=out:st=0.28:d=0.25,volume=0.22,"
                              f"apad=whole_dur={length:.4f},atrim=duration={length:.4f},"
                              f"aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
            else:
                chains.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={length:.4f}[a{i}]")
        else:
            inputs += ["-ss", f"{tl.clock(first):.3f}", "-t", f"{length:.3f}", "-vn", "-i", str(video)]
            chains.append(f"[{index}:a]atrim=duration={length:.4f},asetpts=PTS-STARTPTS,aresample=48000,"
                          f"aformat=sample_fmts=fltp:channel_layouts=stereo,apad=whole_dur={length:.4f},"
                          f"atrim=duration={length:.4f},afade=t=in:d=0.02,afade=t=out:st={max(length - 0.025, 0):.3f}:d=0.025[a{i}]")
            index += 1
        labels.append(f"[a{i}]")
    graph = (";".join(chains) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=0:a=1,"
             "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,asetpts=N/SR/TB[au]")
    sound = work / "sound.m4a"
    c.ff(["-v", "error", "-y", *inputs, "-filter_complex", graph, "-map", "[au]",
          "-c:a", "aac", "-b:a", "192k", sound.name], cwd=work)
    return silent, sound


def subtitles(tl, tokens):
    """Subtitles of the whole video on the new timeline, from the same words (run 14.09)."""
    said = []
    for s in tl.items:
        if s["kind"] == "card":
            continue
        a, b = tl.clock(s["first"]), tl.clock(s["first"] + s["n"])
        shift = s["at"] / tl.fps - a
        said += [(t[2] + shift, min(t[3], b) + shift, t[0]) for t in tokens if a - 0.02 <= t[2] < b - 0.02]
    cues, cur = [], []
    for item in said:
        if cur and (len(" ".join(x for _, _, x in cur + [item])) > 80 or item[0] - cur[-1][1] > 0.8
                    or item[1] - cur[0][0] > 6 or (cur[-1][2][-1] in ".?!…" and len(cur) > 3)):
            cues.append(cur)
            cur = []
        cur.append(item)
    if cur:
        cues.append(cur)
    return "".join(f"{k}\n{c.srt_time(q[0][0])} --> {c.srt_time(q[-1][1])}\n{' '.join(x for _, _, x in q)}\n\n"
                   for k, q in enumerate(cues, 1))


def main(argv):
    ap = argparse.ArgumentParser(prog="full")
    ap.add_argument("job")
    ap.add_argument("--intro", action="store_true", help="только образец вступления")
    args = ap.parse_args(argv)
    job = c.job_dir(args.job)
    p = c.params(job)
    video = c.recording(job)
    info = c.probe(video)
    words = c.words(job)
    tokens = c.tokens(job, words)
    plan = c.read_json(job / "case" / "full-plan.json", "плана полного видео")
    r, errors, _ = _plan.resolve(plan, c.cues(job), words, info["duration"])
    if errors:
        raise c.Stop("план не проходит full-plan-check: " + "; ".join(errors), c.EXIT_CHECK)
    segments = c.privacy(job, p["frame"])
    waiting = c.undecided(segments, "full")
    if waiting:
        raise c.Stop(f"нет решения человека по показу экрана: {', '.join(waiting)} (case/privacy-decisions.json)")
    fps = p.get("fps", info["fps"])
    tl = Timeline(info["start"], fps, [round((k - info["start"]) * fps) for k in c.keyframes(video)])
    zones = [(tl.frame(s["start"]), tl.frame(s["end"]), s["rule"]) for s in segments
             if s["scope"] == "full" and s["rule"]["kind"] != "keep"]
    marks = build_timeline(r, p, tl, zones)
    out_dir = c.case_dir(job, "full")
    if args.intro:
        target = next(s["at"] + s["n"] for s in tl.items if s.get("role") == "chapter") + round(INTRO_BODY * fps)
        items = []
        for s in tl.items:
            if s["at"] >= target:
                break
            items.append(dict(s, n=min(s["n"], target - s["at"])))
        tl.items = items
    work = out_dir / ("parts-intro" if args.intro else "parts")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    silent, sound = render(tl, tokens, video, p, work)
    final = out_dir / ("intro-sample.mp4" if args.intro else "full.mp4")
    c.ff(["-v", "error", "-y", "-i", str(silent), "-i", str(sound), "-map", "0:v", "-map", "1:a", "-c", "copy",
          "-movflags", "+faststart", str(final)])
    kinds = {k: sum(s["n"] for s in tl.items if s["kind"] == k) / fps for k in ("copy", "encode", "moment", "card")}
    print(f"{final.name}: {c.clock(tl.total() / fps)}; скопировано {kinds['copy']:.0f} с, перекодированы края, "
          f"титры глав и закрытые зоны {kinds['encode']:.0f} с, моменты {kinds['moment']:.0f} с, карточки {kinds['card']:.0f} с")
    if args.intro:
        return c.EXIT_OK
    c.write_json(out_dir / "timeline.json", {"fps": fps, "t0": info["start"], "items": [
        {k: v for k, v in s.items() if k != "rule"} | {"filtered": bool(s.get("rule"))} for s in tl.items]})
    (out_dir / "full.srt").write_text(subtitles(tl, tokens), encoding="utf-8")
    (out_dir / "chapters.txt").write_text("".join(f"{c.clock(n / fps)} {title}\n" for n, title in marks),
                                          encoding="utf-8")
    rows = [f"| 0:00–{c.clock(r['start'])} | {r['start']:.0f} с | до начала разговора |"]
    rows += [f"| {c.clock(x['from'])}–{c.clock(x['to'])} | {x['to'] - x['from']:.0f} с | {x['why']} |" for x in r["cuts"]]
    rows.append(f"| {c.clock(r['end'])}–конец | {max(info['duration'] - r['end'], 0):.0f} с | после конца разговора |")
    (out_dir / "cuts.md").write_text("# Что вырезано из полного видео\n\nЛюбой кусок можно вернуть: исходная запись "
                                     "не менялась.\n\n| Время в записи | Сколько | Что там |\n|---|---|---|\n"
                                     + "\n".join(rows) + "\n", encoding="utf-8")
    for x in r["cuts"]:
        left = [w["word"] for w in words if w["end"] <= x["from"] + 0.01][-4:]
        right = [w["word"] for w in words if w["start"] >= x["to"] - 0.01][:4]
        print(f"вырез «{x['why']}»: …{' '.join(left)} ✂ {' '.join(right)}…")
    print(f"главы:\n" + (out_dir / "chapters.txt").read_text(encoding="utf-8").rstrip())
    return c.EXIT_OK


if __name__ == "__main__":
    c.run_main(main)
