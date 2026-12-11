#!/usr/bin/env python3
"""verify-reels <job> [rNN ...]

Checks every built reel against the recording over the WHOLE reel (style v1 verify_reels.py
looked at the first 40 s of speech only): holes in the sound track, sound position, picture
position, burned captions against the reel's own sound, and the end of the cut against
case/ends.json. Tolerances of style v1: holes 0, sound and picture <= 0.08 s, captions <= 0.15 s.
Exit 1 when any reel fails; the failing ids are printed for a rebuild.
"""
import array
import math
import operator
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402

SOUND_MAX, PICTURE_MAX, CAPTION_MAX = 0.08, 0.08, 0.15
PICTURE_WEAK = 0.4      # below this correlation the picture has too little motion to judge
CAPTION_TAIL = 0.25     # captions stay a quarter second after the last word of a group, on purpose
REEL_PICTURE = "crop=1080:1326:0:250,"   # speaker area of the camera layout in the reel


def sound(path, start, length):
    raw = c.ff(["-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(path),
                "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"])
    pcm = array.array("h", raw[:len(raw) // 2 * 2])
    return [math.log10(1 + sum(map(abs, pcm[i:i + 80])) / 80) for i in range(0, len(pcm) - 79, 80)]


def motion(path, start, length, crop):
    raw = c.ff(["-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(path),
                "-an", "-vf", f"fps=25,{crop}scale=48:48,format=gray", "-f", "rawvideo", "-"])
    n = 48 * 48
    frames = [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)]
    return [sum(abs(x - y) for x, y in zip(f, g)) / n for f, g in zip(frames, frames[1:])]


def lag(a, b, span):
    """b is the reference; returns (shift of a against b in samples, correlation).
    Same search as style v1; sums of the overlaps come from prefix sums."""
    pa, pa2, pb, pb2 = [0.0], [0.0], [0.0], [0.0]
    for x in a:
        pa.append(pa[-1] + x)
        pa2.append(pa2[-1] + x * x)
    for y in b:
        pb.append(pb[-1] + y)
        pb2.append(pb2[-1] + y * y)
    best = (-2.0, 0)
    for d in range(-span, span + 1):
        i0, j0 = max(d, 0), max(-d, 0)
        n = min(len(a) - i0, len(b) - j0)
        if n < 2:
            continue
        sx, sy = pa[i0 + n] - pa[i0], pb[j0 + n] - pb[j0]
        sxx, syy = pa2[i0 + n] - pa2[i0], pb2[j0 + n] - pb2[j0]
        sxy = sum(map(operator.mul, a[i0:i0 + n], b[j0:j0 + n]))
        num = sxy - sx * sy / n
        den = math.sqrt(max(sxx - sx * sx / n, 0) * max(syy - sy * sy / n, 0)) or 1
        if num / den > best[0]:
            best = (num / den, d)
    return best[1], best[0]


def holes(path):
    out = c.fp(["-v", "error", "-select_streams", "a", "-show_entries", "packet=duration_time",
                "-of", "csv=p=0", str(path)], text=True)
    return sum(1 for line in out.split() if float(line.strip(",") or 0) > 0.05)


def caption_mask(ass_path, length):
    mask = [0.0] * int(length * 100)
    caps = []
    for line in ass_path.read_text(encoding="utf-8").splitlines():
        if ",Cap," in line:
            caps.append([sum(float(x) * m for x, m in zip(t.split(":"), (3600, 60, 1))) for t in line.split(",")[1:3]])
    for n, (start, end) in enumerate(caps):
        if n + 1 == len(caps) or caps[n + 1][0] - end > 0.02:
            end -= CAPTION_TAIL
        for i in range(int(start * 100), min(int(end * 100), len(mask))):
            mask[i] = 1.0
    return mask


def check_end(meta, cut):
    """The reel's sound ends where case/ends.json says: last word whole, next word not in."""
    if cut is None:
        return "нет конца в case/ends.json"
    end = meta["a"] + meta["speech"]
    if end < cut["last_end"] - 0.001:
        return f"звук обрывается на {end:.3f}, раньше конца последнего слова {cut['last_end']:.3f}"
    if cut.get("next_start") is not None and end > cut["next_start"] + 0.04:
        return f"звук идёт до {end:.3f}, заходит в следующее слово ({cut['next_start']:.3f})"
    return None


def main(argv):
    if not argv:
        raise c.Stop("нужно: verify-reels <job> [rNN ...]")
    job = c.job_dir(argv[0])
    p = c.params(job)
    video = c.recording(job)
    reels = job / "case" / "reels"
    cuts = c.read_json(job / "case" / "ends.json", "точных концов")
    ids = argv[1:] or sorted(x.stem for x in reels.glob("r*.mp4"))
    if not ids:
        raise c.Stop("в case/reels нет рилсов")
    vw, vh, vx, vy = p["verify_crop"]
    bad = []
    for rid in ids:
        meta = c.read_json(reels / f"{rid}.json", f"описания рилса {rid}")
        a, speech, card = meta["a"], meta["speech"], meta.get("card", 3.0)
        path = reels / f"{rid}.mp4"
        mine = sound(path, 0, card + speech)
        s_lag, s_corr = lag(mine, [0.0] * int(card * 100) + sound(video, a, speech), 500)
        v_lag, v_corr = lag(motion(path, card, speech, REEL_PICTURE),
                            motion(video, a, speech, f"crop={vw}:{vh}:{vx}:{vy},"), 100)
        c_lag, c_corr = lag(mine, caption_mask(job / "case" / "tmp" / f"{rid}.ass", card + speech), 500)
        h = holes(path)
        end_problem = check_end(meta, cuts.get(rid))
        ok = (h == 0 and abs(c_lag / 100) <= CAPTION_MAX and abs(s_lag / 100) <= SOUND_MAX
              and (abs(v_lag / 25) <= PICTURE_MAX or v_corr < PICTURE_WEAK) and end_problem is None)
        if not ok:
            bad.append(rid)
        print(f"{rid}: {speech:.1f} с речи, дыры {h}, звук {s_lag / 100:+.2f} с ({s_corr:.2f}), "
              f"картинка {v_lag / 25:+.2f} с ({v_corr:.2f}), титры {c_lag / 100:+.2f} с ({c_corr:.2f}), "
              f"конец {end_problem or 'ок'} — {'OK' if ok else 'ПЕРЕСОБРАТЬ'}", flush=True)
    print(f"проверено {len(ids)}, пересобрать: {', '.join(bad) if bad else 'нет'}")
    return c.EXIT_CHECK if bad else c.EXIT_OK


if __name__ == "__main__":
    c.run_main(main)
