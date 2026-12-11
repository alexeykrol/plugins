#!/usr/bin/env python3
"""privacy <job> [--step S] [--full-step S] [--no-full]

Finds where a shared screen is visible: frames sampled every --step seconds over each reel range
(case/ends.json, else fragments.yaml) and every --full-step seconds over the whole recording (for
the full video). Writes contact sheets case/privacy/*.jpg, a frame with a pixel grid per segment
(to name a window or a blur zone), case/privacy.json (segments) and case/privacy-decisions.json
({segment id: null}) for the person's decisions. It never masks or crops anything by itself
(owner, 2026-12-10: the case warns, the person decides).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402

THUMB_W = 860        # one cell of a contact sheet
COLS, ROWS = 3, 4    # cells per sheet
GRID = 100           # grid step in pixels of the recording


def sample(video, a, d, step, probe_crop, folder, prefix, keyframes_only):
    """Sample frames: returns [(time, shared, jpg path)]."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"{prefix}-*.jpg"):
        old.unlink()
    w, h, x, y = probe_crop
    raw = folder / f"{prefix}.raw"
    args = ["-v", "error", "-y"]
    if keyframes_only:
        args += ["-skip_frame", "nokey"]
    args += ["-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", str(video), "-filter_complex",
             f"[0:v]fps=1/{step},split[p][t];[p]crop={w}:{h}:{x}:{y},scale=1:1,format=gray[pp];"
             f"[t]scale={THUMB_W}:-2[tt]",
             "-map", "[pp]", "-f", "rawvideo", str(raw),
             "-map", "[tt]", "-q:v", "4", "-start_number", "0", str(folder / f"{prefix}-%05d.jpg")]
    c.ff(args)
    flags = [v > 30 for v in raw.read_bytes()]
    raw.unlink()
    out = []
    for k, flag in enumerate(flags):
        jpg = folder / f"{prefix}-{k:05d}.jpg"
        if jpg.is_file():
            out.append((round(a + k * step, 2), flag, jpg))
    return out


def segments(samples, step, lo, hi):
    """Runs of shared-screen samples; a single clean sample inside a run does not split it."""
    runs, cur, gap = [], [], 0
    for item in samples:
        if item[1]:
            cur.append(item)
            gap = 0
        elif cur:
            gap += 1
            if gap > 1:
                runs.append(cur)
                cur, gap = [], 0
    if cur:
        runs.append(cur)
    out = []
    for run in runs:
        shared = [s for s in run if s[1]]
        out.append({"start": round(max(lo, shared[0][0] - step / 2), 2),
                    "end": round(min(hi, shared[-1][0] + step / 2), 2), "frames": run})
    return out


def sheet(frames, path, work, frame):
    """Contact sheet of up to COLS*ROWS frames with their times."""
    listing = work / (path.stem + ".txt")
    listing.write_text("".join(f"file '{f[2]}'\nduration 1\n" for f in frames), encoding="utf-8")
    plain = work / (path.stem + ".plain.png")
    c.ff(["-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
          "-vf", f"tile={COLS}x{ROWS}:padding=8:color=0x101018", "-frames:v", "1", str(plain)])
    cell_h = round(THUMB_W * frame[1] / frame[0] / 2) * 2
    sw, sh = COLS * THUMB_W + (COLS - 1) * 8, ROWS * cell_h + (ROWS - 1) * 8
    ev = []
    for k, f in enumerate(frames):
        x, y = (k % COLS) * (THUMB_W + 8) + 10, (k // COLS) * (cell_h + 8) + 8
        mark = "экран" if f[1] else "камера"
        ev.append(f"Dialogue: 0,0:00:00.00,0:00:10.00,L,{{\\pos({x},{y})}}{c.clock(f[0])} · {mark}")
    ass = work / (path.stem + ".ass")
    ass.write_text(f"[Script Info]\nScriptType: v4.00+\nPlayResX: {sw}\nPlayResY: {sh}\n\n[V4+ Styles]\n"
                   "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, "
                   "Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
                   "Style: L,Arial,34,&H0000D7FF,&H00000000,&HC0000000,-1,3,6,0,7,0,0,0\n\n[Events]\n"
                   "Format: Layer, Start, End, Style, Text\n" + "\n".join(ev) + "\n", encoding="utf-8")
    c.ff(["-v", "error", "-y", "-i", plain.name, "-vf", f"subtitles={ass.name}", "-frames:v", "1", "-q:v", "3",
          str(path)], cwd=work)
    plain.unlink()


def grid_frame(video, t, path, frame, work):
    """Half-size frame with a grid every GRID pixels of the recording, labelled in recording pixels."""
    fw, fh = frame
    hw, hh = fw // 2, fh // 2
    ev = []
    for x in range(0, fw, GRID * 2):
        ev.append(f"Dialogue: 0,0:00:00.00,0:00:10.00,L,{{\\pos({x // 2 + 3},3)}}{x}")
    for y in range(GRID * 2, fh, GRID * 2):
        ev.append(f"Dialogue: 0,0:00:00.00,0:00:10.00,L,{{\\pos(3,{y // 2 + 3})}}{y}")
    ass = work / (path.stem + ".ass")
    ass.write_text(f"[Script Info]\nScriptType: v4.00+\nPlayResX: {hw}\nPlayResY: {hh}\n\n[V4+ Styles]\n"
                   "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, "
                   "Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
                   "Style: L,Arial,20,&H0000FFFF,&H00000000,&HC0000000,-1,3,3,0,7,0,0,0\n\n[Events]\n"
                   "Format: Layer, Start, End, Style, Text\n" + "\n".join(ev) + "\n", encoding="utf-8")
    c.ff(["-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
          "-vf", f"scale={hw}:{hh},drawgrid=w={GRID // 2}:h={GRID // 2}:t=1:color=yellow@0.35,subtitles={ass.name}",
          "-q:v", "3", str(path)], cwd=work)


def main(argv):
    ap = argparse.ArgumentParser(prog="privacy")
    ap.add_argument("job")
    ap.add_argument("--step", type=float, default=3.0, help="шаг кадров внутри рилсов, с")
    ap.add_argument("--full-step", type=float, default=10.0, help="шаг кадров по всей записи, с")
    ap.add_argument("--no-full", action="store_true", help="не проверять всю запись (только рилсы)")
    args = ap.parse_args(argv)
    job = c.job_dir(args.job)
    p = c.params(job)
    video = c.recording(job)
    info = c.probe(video)
    out_dir = c.case_dir(job, "privacy")
    work = c.case_dir(job, "tmp", "privacy")
    ends_path = job / "case" / "ends.json"
    if ends_path.is_file():
        ranges = {rid: (v["start_s"], v["end_s"]) for rid, v in c.read_json(ends_path, "концов").items()}
    else:
        ranges = {rid: (f["start_ms"] / 1000, f["end_ms"] / 1000) for rid, f in c.fragments(job).items()}
    scopes = [(rid, a, b, args.step, False) for rid, (a, b) in sorted(ranges.items())]
    if not args.no_full:
        keys = c.keyframes(video)
        gaps = sorted(y - x for x, y in zip(keys, keys[1:])) or [999]
        fast = gaps[len(gaps) // 2] <= args.full_step + 0.01
        scopes.append(("full", 0.0, info["duration"], args.full_step, fast))
    found = []
    for scope, a, b, step, fast in scopes:
        samples = sample(video, a, b - a, step, p["screen_probe"], work / scope, scope, fast)
        for n, seg in enumerate(segments(samples, step, a, b), 1):
            sid = f"{scope}-s{n:02d}"
            frames = seg["frames"]
            sheets = []
            for k in range(0, len(frames), COLS * ROWS):
                name = f"{sid}-{k // (COLS * ROWS) + 1}.jpg"
                sheet(frames[k:k + COLS * ROWS], out_dir / name, work, p["frame"])
                sheets.append(f"case/privacy/{name}")
            mid = [f for f in frames if f[1]][len([f for f in frames if f[1]]) // 2]
            grid_frame(video, mid[0], out_dir / f"{sid}-grid.jpg", p["frame"], work)
            found.append({"id": sid, "scope": scope, "start": seg["start"], "end": seg["end"],
                          "samples": len(frames), "sheets": sheets, "grid": f"case/privacy/{sid}-grid.jpg"})
        print(f"{scope}: {c.clock(a)}–{c.clock(b)}, кадров {len(samples)}, кусков с экраном "
              f"{sum(1 for s in found if s['scope'] == scope)}")
    c.write_json(job / "case" / "privacy.json", {
        "version": 1, "frame": p["frame"], "step": args.step, "full_step": None if args.no_full else args.full_step,
        "decisions": "case/privacy-decisions.json: {id: 'keep' | 'window x,y,w,h [freeze]' | 'blur x,y,w,h [...]'}",
        "segments": found})
    dec_path = job / "case" / "privacy-decisions.json"
    old = c.read_json(dec_path, "решений по экрану") if dec_path.is_file() else {}
    ids = [s["id"] for s in found]
    for sid, value in old.items():
        if sid not in ids and value:
            print(f"внимание: решение для {sid} ({value}) больше не относится ни к одному куску")
    decisions = {sid: old.get(sid) for sid in ids}
    c.write_json(dec_path, decisions)
    waiting = [sid for sid, v in decisions.items() if not v]
    for s in found:
        state = decisions[s["id"]] or "ждёт решения человека"
        print(f"  {s['id']}: {c.clock(s['start'])}–{c.clock(s['end'])}, листы {', '.join(s['sheets'])} — {state}")
    print(f"показ экрана: кусков {len(found)}, ждут решения {len(waiting)}. Сам инструмент ничего не скрывает.")
    return c.EXIT_OK


if __name__ == "__main__":
    c.run_main(main)
