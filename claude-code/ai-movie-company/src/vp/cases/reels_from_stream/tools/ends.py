#!/usr/bin/env python3
"""ends <job> [--no-tails]

Exact reel ends from measured word times. For every reel of fragments.yaml the last quoted word
(last words of the fragment text) is found among the measured words near the engine's end; the
cut ends after that word sounds whole and before the next spoken word (filler sounds count as
words). Writes <job>/case/ends.json and <job>/case/tails.mp4 (the last seconds of every reel).
Optional <job>/case/last-words.json {rid: "last words"} names the last words when the quote does
not match the recognised words. Exit 1 lists every reel whose end cannot be guaranteed.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402

TAIL_MAX = 0.35   # real sound kept after the last word when the next one is far enough
AIR = 0.6         # freeze + silence after the last word in a reel (shown in the tails preview)
SHOW = 5.0        # seconds of each reel end in tails.mp4
LOOK_BACK, LOOK_AHEAD = 15.0, 5.0   # where the last quoted word is searched, around the engine end


def same(raw, want):
    """Recognised word `raw` is the quoted word `want` (both normalised); endings may differ."""
    if not raw or not want:
        return False
    if len(want) > 4:
        return raw.startswith(want[:max(len(want) - 2, 4)])
    return raw == want


def quote_words(text):
    return [c.norm(t) for t in (text or "").split() if c.norm(t) and not c.is_filler(t)]


def find_last(words, quote, near):
    """Index of the word ending the quote, searched around `near` seconds; None if not found.
    Tries the last three quoted words, then two, then one; nearest end to `near` wins."""
    q = quote_words(quote)
    for size in (3, 2, 1):
        tail = q[-size:]
        if len(tail) < size:
            continue
        hits = []
        for i, w in enumerate(words):
            if not (near - LOOK_BACK <= w["start"] <= near + LOOK_AHEAD):
                continue
            k, j, ok = len(tail) - 1, i, True
            while k >= 0:
                while j >= 0 and c.is_filler(words[j]["word"]):
                    j -= 1
                if j < 0 or not same(c.norm(words[j]["word"]), tail[k]):
                    ok = False
                    break
                k, j = k - 1, j - 1
            if ok and not c.is_filler(w["word"]):
                hits.append(i)
        if hits:
            return min(hits, key=lambda i: abs(words[i]["end"] - near))
    return None


def find_first(words, quote, near):
    """Index of the first quoted word near `near` seconds (head of the quote); None if not found."""
    q = quote_words(quote)
    for size in (3, 2, 1):
        head = q[:size]
        if len(head) < size:
            continue
        hits = []
        for i, w in enumerate(words):
            if not (near - LOOK_AHEAD <= w["start"] <= near + LOOK_BACK) or c.is_filler(w["word"]):
                continue
            k, j, ok = 0, i, True
            while k < len(head):
                while j < len(words) and c.is_filler(words[j]["word"]):
                    j += 1
                if j >= len(words) or not same(c.norm(words[j]["word"]), head[k]):
                    ok = False
                    break
                k, j = k + 1, j + 1
            if ok:
                hits.append(i)
        if hits:
            return min(hits, key=lambda i: abs(words[i]["start"] - near))
    return None


def cut_end(last, nxt):
    """End of the cut after word `last`, before word `nxt` (None at the end of the recording)."""
    end = last["end"] + TAIL_MAX
    if nxt is not None:
        end = min(end, nxt["start"] - 0.01)
        if end < last["end"]:
            end = nxt["start"]   # the words touch: cut exactly where the next one begins
    return round(end, 3)


def violations(cut):
    """The guarantee: the last word whole, the next word not in."""
    out = []
    if cut["end_s"] < cut["last_end"] - 0.0005:
        out.append(f"конец {cut['end_s']:.3f} раньше конца последнего слова {cut['last_end']:.3f}")
    if cut.get("next_start") is not None and cut["end_s"] > cut["next_start"] + 0.0005:
        out.append(f"конец {cut['end_s']:.3f} заходит в следующее слово «{cut['next_word']}» ({cut['next_start']:.3f})")
    if cut["end_s"] <= cut["start_s"]:
        out.append("конец раньше начала")
    return out


def resolve(rid, frag, words, override=None):
    """Cut of one reel: dict for cuts.json, or a string saying why it cannot be guaranteed."""
    start_near, end_near = frag["start_ms"] / 1000, frag["end_ms"] / 1000
    quote = override if isinstance(override, str) and override.strip() else frag["text"]
    i = find_last(words, quote, end_near)
    if i is None:
        return (f"последнее слово цитаты «{' '.join(quote.split()[-3:])}» не найдено в словах записи "
                f"около {c.clock(end_near)}: назовите последние слова в case/last-words.json")
    last, nxt = words[i], (words[i + 1] if i + 1 < len(words) else None)
    if nxt is not None and nxt["start"] < last["end"]:
        return f"слова «{last['word']}» и «{nxt['word']}» наложены по времени: резать между ними нельзя"
    f = find_first(words, frag["text"], start_near)
    start = words[f]["start"] if f is not None and words[f]["start"] < last["end"] else start_near
    cut = {"start_s": round(start, 3), "end_s": cut_end(last, nxt),
           "first_word": words[f]["word"] if f is not None else None,
           "last_word": last["word"], "last_start": last["start"], "last_end": last["end"],
           "next_word": nxt["word"] if nxt else None, "next_start": nxt["start"] if nxt else None,
           "engine_end_s": round(end_near, 3)}
    bad = violations(cut)
    return "; ".join(bad) if bad else cut


def tails(job, video, cuts):
    """tails.mp4: the last SHOW seconds of every reel + AIR of freeze, labelled, to check by eye."""
    tmp = c.case_dir(job, "tmp")
    parts = []
    for rid, cut in sorted(cuts.items()):
        a = max(cut["end_s"] - SHOW, cut["start_s"])
        d = cut["end_s"] - a
        ass = tmp / f"{rid}.tail.ass"
        ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 640\nPlayResY: 360\n\n[V4+ Styles]\n"
                       "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, "
                       "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
                       "Style: L,Arial,26,&H00FFFFFF,&H00000000,&HB0000000,-1,3,4,0,7,12,12,12\n\n[Events]\n"
                       "Format: Layer, Start, End, Style, Text\n"
                       f"Dialogue: 0,0:00:00.00,0:01:00.00,L,рилс {rid} · последнее слово «{c.ass_text(cut['last_word'])}»\n",
                       encoding="utf-8")
        out = tmp / f"{rid}.tail.mp4"
        c.ff(["-v", "error", "-y", "-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", str(video),
              "-map", "0:v:0", "-map", "0:a:0",
              "-vf", f"fps=25,scale=-2:360,tpad=stop_mode=clone:stop_duration={AIR},subtitles={ass.name}",
              "-af", f"afade=t=out:st={max(d - 0.03, 0):.3f}:d=0.03,apad=pad_dur={AIR}",
              "-t", f"{d + AIR:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
              "-c:a", "aac", "-ar", "48000", "-ac", "1", out.name], cwd=tmp)
        parts.append(out.name)
    listing = tmp / "tails.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
    c.ff(["-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing.name, "-c", "copy",
          "-movflags", "+faststart", str(job / "case" / "tails.mp4")], cwd=tmp)


def main(argv):
    ap = argparse.ArgumentParser(prog="ends")
    ap.add_argument("job")
    ap.add_argument("--no-tails", action="store_true", help="не собирать tails.mp4")
    args = ap.parse_args(argv)
    job = c.job_dir(args.job)
    words = c.words(job)
    frags = c.fragments(job)
    over_path = job / "case" / "last-words.json"
    overrides = c.read_json(over_path, "последних слов") if over_path.is_file() else {}
    cuts, bad = {}, []
    for rid in sorted(frags):
        got = resolve(rid, frags[rid], words, overrides.get(rid))
        if isinstance(got, str):
            bad.append((rid, got))
            print(f"{rid}: НАРУШЕНИЕ — {got}")
            continue
        cuts[rid] = got
        shift = got["end_s"] - got["engine_end_s"]
        print(f"{rid}: {c.clock(got['start_s'])}–{c.clock(got['end_s'])}, последнее «{got['last_word']}», "
              f"следующее «{got['next_word'] or '—'}», конец движка сдвинут на {shift:+.2f} с")
    c.write_json(c.case_dir(job) / "ends.json", cuts)
    if cuts and not args.no_tails:
        tails(job, c.recording(job), cuts)
        print(f"концы для просмотра: {job / 'case' / 'tails.mp4'}")
    print(f"рилсов {len(frags)}, концы гарантированы у {len(cuts)}, нарушений {len(bad)}")
    return c.EXIT_CHECK if bad else c.EXIT_OK


if __name__ == "__main__":
    c.run_main(main)
