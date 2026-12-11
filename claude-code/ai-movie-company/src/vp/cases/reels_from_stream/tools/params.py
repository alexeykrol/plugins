#!/usr/bin/env python3
"""params <job> [--speaker ..] [--channel ..] [--full-title ..] ...

Writes and checks <job>/case/params.json: names and titles of the channel profile, the frame size
of the recording and the crops of style v1. The case is declared only for a 3440x1440 frame; the
approved crops of style v1 are the defaults for that size.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402

# Crops are [w, h, x, y] in pixels of the recording, as in style v1.
DEFAULTS = {
    (3440, 1440): {
        "camera_crop": [1100, 1351, 1224, 43],    # medium shot of the camera view
        "speaker_crop": [700, 560, 2460, 860],    # speaker thumbnail during screen share
        "screen_probe": [300, 900, 60, 260],      # left edge: not black = screen is shared
        "verify_crop": [2400, 1350, 590, 40],     # speaker area compared by verify-reels
        # covers: "wide" from run 14.09; "left" puts the speaker (camera crop centre 1774) on the
        # left third so the text on the right does not cover the face
        "thumb_crops": {"wide": [2260, 1270, 600, 45], "left": [1920, 1080, 1236, 130]},
    },
}
TEXT_FIELDS = ("speaker_name", "channel_name", "full_title")


def crop_arg(text):
    try:
        w, h, x, y = (int(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("нужно w,h,x,y")
    return [w, h, x, y]


def check(p):
    """Problems of a params dict (empty list = fine)."""
    out = []
    for key in TEXT_FIELDS + ("channel_line", "series_playlist", "hot_playlist"):
        if not isinstance(p.get(key), str) or not p[key].strip():
            out.append(f"не задано {key}")
        elif any(ch in p[key] for ch in "<>"):
            out.append(f"{key}: символы < > YouTube не принимает")
    if not isinstance(p.get("speaker_aliases"), list):
        out.append("speaker_aliases должен быть списком")
    fw, fh = p.get("frame", [0, 0])
    crops = [(k, p.get(k)) for k in ("camera_crop", "speaker_crop", "screen_probe", "verify_crop")]
    crops += [(f"thumb_crops.{k}", v) for k, v in (p.get("thumb_crops") or {}).items()]
    for key, crop in crops:
        if not (isinstance(crop, list) and len(crop) == 4 and all(isinstance(v, int) for v in crop)):
            out.append(f"{key}: нужно [w, h, x, y]")
            continue
        w, h, x, y = crop
        if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > fw or y + h > fh:
            out.append(f"{key}: рамка {crop} выходит за кадр {fw}x{fh}")
    return out


def main(argv):
    ap = argparse.ArgumentParser(prog="params")
    ap.add_argument("job")
    ap.add_argument("--speaker", help="имя ведущего, как на карточке рилса")
    ap.add_argument("--alias", action="append", help="другое написание имени (для тегов и проверки текстов)")
    ap.add_argument("--channel", help="название канала")
    ap.add_argument("--channel-line", help="строка финальной карточки, например «на канале Анны Ивановой»")
    ap.add_argument("--full-title", help="название полного видео на финальной карточке рилса")
    ap.add_argument("--series", help="плейлист серии (по умолчанию — название полного видео)")
    ap.add_argument("--hot-playlist", help="плейлист «Горячее»")
    ap.add_argument("--hot-playlist-id")
    ap.add_argument("--language")
    ap.add_argument("--category")
    ap.add_argument("--camera-crop", type=crop_arg)
    ap.add_argument("--speaker-crop", type=crop_arg)
    args = ap.parse_args(argv)
    job = c.job_dir(args.job)
    info = c.probe(c.recording(job))
    size = (info["width"], info["height"])
    if size not in DEFAULTS:
        raise c.Stop(f"размер кадра {size[0]}x{size[1]}: рамки для него не заданы "
                     "(кейс в бете заявлен только для 3440x1440)")
    path = c.case_dir(job) / c.PARAMS_FILE
    p = c.read_json(path, "параметров") if path.is_file() else {}
    p.setdefault("version", 1)
    p.setdefault("speaker_aliases", [])
    for key, value in (("speaker_name", args.speaker), ("channel_name", args.channel),
                       ("channel_line", args.channel_line), ("full_title", args.full_title),
                       ("series_playlist", args.series), ("hot_playlist", args.hot_playlist),
                       ("hot_playlist_id", args.hot_playlist_id), ("language", args.language),
                       ("category_id", args.category), ("camera_crop", args.camera_crop),
                       ("speaker_crop", args.speaker_crop)):
        if value is not None:
            p[key] = value.strip() if isinstance(value, str) else value
    if args.alias:
        p["speaker_aliases"] = list(dict.fromkeys(p["speaker_aliases"] + [a.strip() for a in args.alias]))
    if p.get("frame") and tuple(p["frame"]) != size:
        print(f"кадр записи сменился: {p['frame']} -> {list(size)}; рамки взяты заново")
        for key in DEFAULTS[size]:
            p.pop(key, None)
    p["frame"] = list(size)
    p["fps"] = info["fps"]
    for key, value in DEFAULTS[size].items():
        p.setdefault(key, value)
    if p.get("channel_name"):
        p.setdefault("channel_line", f"на канале «{p['channel_name']}»")
    if p.get("full_title"):
        p.setdefault("series_playlist", p["full_title"])
    p.setdefault("hot_playlist", "Горячее")
    p.setdefault("hot_playlist_id", None)
    p.setdefault("language", "ru")
    p.setdefault("category_id", "28")
    problems = check(p)
    c.write_json(path, p)
    print(f"кадр {size[0]}x{size[1]}, {info['fps']:g} к/с, запись {c.clock(info['duration'])}")
    for key in TEXT_FIELDS + ("channel_line", "series_playlist", "hot_playlist"):
        print(f"{key}: {p.get(key) or '—'}")
    if problems:
        for line in problems:
            print(f"НЕ ГОТОВО: {line}")
        return c.EXIT_CHECK
    print(f"готово: {path}")
    return c.EXIT_OK


if __name__ == "__main__":
    c.run_main(main)
