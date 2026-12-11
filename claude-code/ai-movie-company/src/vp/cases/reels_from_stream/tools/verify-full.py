#!/usr/bin/env python3
"""verify-full <job>

Checks case/full/full.mp4 against the recording piece by piece (ported from run 14.09
verify_full.py). Picture: first, middle and last frame of every piece from the recording (middle
band only: titles sit at the top and the bottom; pieces the person chose to blur or crop are
skipped). Sound: where each piece's sound really comes from in the recording, one window per
piece and one more per further five minutes. Also: holes in the sound track, total frames.
Exit 1 on any suspicious piece.
"""
import array
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402

HZ, RATE = 100, 8000
PICTURE_MAX = 4.0        # mean difference of 255 in the middle band
SOUND_LAG_MAX = 6        # samples of 1/HZ s
SOUND_CORR_MIN = 0.7


def frame(path, t):
    return c.ff(["-v", "error", "-ss", f"{max(t - 0.01, 0):.3f}", "-i", str(path), "-frames:v", "1",
                 "-vf", "crop=iw:ih*0.55:0:ih*0.2,scale=430:100,format=gray", "-f", "rawvideo", "-"])


def envelope(path, start, length):
    raw = c.ff(["-v", "error", "-ss", f"{max(start, 0):.3f}", "-t", f"{length:.3f}", "-i", str(path),
                "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"])
    pcm = array.array("h", raw[:len(raw) // 2 * 2])
    step = RATE // HZ
    return [math.log10(1 + sum(abs(x) for x in pcm[i:i + step]) / step) for i in range(0, len(pcm) - step + 1, step)]


def corr(a, b):
    n = min(len(a), len(b))
    if n < 2:
        return 0.0
    a, b = a[:n], b[:n]
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) or 1
    return num / den


def main(argv):
    if not argv:
        raise c.Stop("нужно: verify-full <job>")
    job = c.job_dir(argv[0])
    video = c.recording(job)
    final = job / "case" / "full" / "full.mp4"
    if not final.is_file():
        raise c.Stop("нет case/full/full.mp4 — запустите full")
    data = c.read_json(job / "case" / "full" / "timeline.json", "раскладки полного видео")
    fps, t0, items = data["fps"], data["t0"], data["items"]
    worst_picture, bad_picture, frames_checked = 0.0, [], 0
    worst_lag, weakest, bad_sound, spots = 0.0, 1.0, [], 0
    for i, s in enumerate(items):
        if s["kind"] == "card":
            continue
        n, first, at = s["n"], s["first"], s["at"]
        if not s.get("filtered"):
            for k in sorted({0, n // 2, n - 1}):
                x = frame(final, (at + k) / fps)
                y = frame(video, t0 + (first + k) / fps)
                if len(x) != len(y) or not x:
                    bad_picture.append((i, s["kind"], k, "нет кадра"))
                    continue
                diff = sum(abs(p - q) for p, q in zip(x, y)) / len(x)
                frames_checked += 1
                worst_picture = max(worst_picture, diff)
                if diff > PICTURE_MAX:
                    bad_picture.append((i, s["kind"], k, round(diff, 1)))
        length = n / fps
        win = min(length - 0.1, 12.0)
        if win < 2.5:
            continue
        count = 1 + int(length // 300)
        for m in range(count):
            offset = (length - win) * (m + 0.5) / count
            got = envelope(final, at / fps + offset, win)
            src = envelope(video, t0 + first / fps + offset - 1.0, win + 2.0)
            best = max((corr(src[100 + lag:], got[:len(src) - 100 - lag]), lag) for lag in range(-100, 101, 2))
            spots += 1
            weakest = min(weakest, best[0])
            worst_lag = max(worst_lag, abs(best[1]) / HZ)
            if abs(best[1]) > SOUND_LAG_MAX or best[0] < SOUND_CORR_MIN:
                bad_sound.append((i, s["kind"], c.clock(at / fps + offset), best[1] / HZ, round(best[0], 2)))
    times = [float(t.strip(",")) for t in c.fp(["-v", "error", "-select_streams", "a", "-show_entries",
                                                "packet=pts_time", "-of", "csv=p=0", str(final)], text=True).split()]
    holes = sum(b - a > 0.05 for a, b in zip(times, times[1:]))
    expected = sum(s["n"] for s in items)
    got = int(c.fp(["-v", "error", "-select_streams", "v", "-count_packets", "-show_entries",
                    "stream=nb_read_packets", "-of", "csv=p=0", str(final)], text=True).split()[0].strip(","))
    filtered = sum(1 for s in items if s.get("filtered"))
    print(f"КАРТИНКА: кадров {frames_checked}, худшее расхождение {worst_picture:.1f} из 255, подозрительные "
          f"{bad_picture or 'нет'} (закрытых человеком кусков без сверки картинки: {filtered})")
    print(f"ЗВУК: мест {spots}, худший сдвиг {worst_lag:.2f} с, слабейшее совпадение {weakest:.2f}, "
          f"подозрительные {bad_sound or 'нет'}")
    print(f"ДЫРЫ В ЗВУКЕ: {holes}")
    print(f"КАДРОВ: в раскладке {expected}, в файле {got}")
    ok = not bad_picture and not bad_sound and holes == 0 and expected == got
    print("полное видео сверено с записью" if ok else "ЕСТЬ РАСХОЖДЕНИЯ")
    return c.EXIT_OK if ok else c.EXIT_CHECK


if __name__ == "__main__":
    c.run_main(main)
