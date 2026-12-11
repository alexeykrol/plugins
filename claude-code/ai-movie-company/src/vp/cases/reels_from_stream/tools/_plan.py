"""The chapter plan of the full video (case/full-plan.json): resolution to seconds and checks.

Elsa writes positions as subtitle cue numbers of subtitles.srt, never as times (judgment in the
model, counting in code). Pure functions: no files, no ffmpeg. Schema: tools/TOOLS.md, full-plan-check.
"""

HOOK_MIN, HOOK_SOFT, HOOK_MAX = 6.0, (8.0, 12.0), 15.0
HIGH_MIN, HIGH_SOFT, HIGH_MAX = 20.0, (25.0, 35.0), 45.0
HIGH_COUNT_MIN = 3
TITLE_MAX_CHARS, TITLE_MAX_WORDS = 40, 7
CHAPTER_MIN = 10.0            # YouTube ignores chapters shorter than 10 s
LEAD_MIN, LEAD_MAX = 20, 300  # characters of a chapter lead-in

TEASER_CARD = 0.8             # "лучшее из этого видео · k из N" before each highlight
BOUNDARY_CARD = 2.2           # "А теперь — всё по порядку"
THESES_CARD = 12.0
OUTRO_CARD = 10.0
TITLE_ON_TOP = 8.0            # chapter title over the picture at the start of each chapter


def chapter_card(lead_in):
    """Seconds of a chapter card: long enough to read the lead-in."""
    return min(max(2.0 + len(lead_in or "") / 15.0, 3.0), 8.0)


def cue_map(cues):
    return {q["n"]: q for q in cues}


def cue_words(words, cue):
    """Indices of measured words spoken inside a cue."""
    return [i for i, w in enumerate(words) if cue["start"] - 0.05 <= w["start"] < cue["end"] + 0.02]


def gap_before(words, i):
    """A removed or ending stretch after word i starts here (ported from run 14.09)."""
    nxt = words[i + 1]["start"] if i + 1 < len(words) else words[i]["end"] + 1
    return min(words[i]["end"] + 0.25, max(nxt - 0.02, words[i]["end"]))


def gap_after(words, j):
    """A kept stretch beginning with word j starts here (ported from run 14.09)."""
    prev = words[j - 1]["end"] if j else 0.0
    return max(words[j]["start"] - 0.2, min(prev + 0.02, words[j]["start"]))


def window(words, i, j):
    """Whole words i..j with a little air around them (hook and highlight moments)."""
    prev = words[i - 1]["end"] if i else None
    nxt = words[j + 1]["start"] if j + 1 < len(words) else None
    s = max(words[i]["start"] - 0.12, prev + 0.01 if prev is not None else 0.0)
    e = min(words[j]["end"] + 0.2, nxt - 0.01 if nxt is not None else words[j]["end"] + 0.2)
    return s, e


def _title_problems(where, title):
    out = []
    if not isinstance(title, str) or not title.strip():
        return [f"{where}: нет титра"]
    if len(title) > TITLE_MAX_CHARS or len(title.split()) > TITLE_MAX_WORDS:
        out.append(f"{where}: титр «{title}» не прочесть за секунду (до {TITLE_MAX_CHARS} знаков, "
                   f"{TITLE_MAX_WORDS} слов)")
    return out


def resolve(plan, cues, words, duration):
    """Plan -> (resolved dict in seconds, errors, warnings)."""
    errors, warnings = [], []
    by_n = cue_map(cues)

    def first_word(n, where):
        if n not in by_n:
            errors.append(f"{where}: нет субтитра №{n}")
            return None
        ids = cue_words(words, by_n[n])
        if not ids:
            errors.append(f"{where}: в субтитре №{n} нет слов с временами")
            return None
        return ids[0]

    def last_word(n, where):
        if n not in by_n:
            errors.append(f"{where}: нет субтитра №{n}")
            return None
        ids = cue_words(words, by_n[n])
        if not ids:
            errors.append(f"{where}: в субтитре №{n} нет слов с временами")
            return None
        return ids[-1]

    def ints(item, keys, where):
        ok = isinstance(item, dict) and all(isinstance(item.get(k), int) for k in keys)
        if not ok:
            errors.append(f"{where}: нужны целые номера субтитров {', '.join(keys)}")
        return ok

    if not isinstance(plan, dict) or plan.get("version") != 1:
        return None, ["план: нужен объект с version: 1"], []
    out = {"hook": [], "highlights": [], "cuts": [], "chapters": [], "theses": [], "ranges": []}

    body = plan.get("body")
    if not ints(body, ("from_cue", "to_cue"), "body"):
        return None, errors, warnings
    i, j = first_word(body["from_cue"], "body"), last_word(body["to_cue"], "body")
    if i is None or j is None:
        return None, errors, warnings
    if j < i:
        return None, errors + ["body: to_cue раньше from_cue"], warnings
    out["start"], out["end"] = gap_after(words, i), gap_before(words, j)

    for key, label in (("hook", "крючок"), ("highlights", "нарезка")):
        items = plan.get(key)
        if not isinstance(items, list) or not items:
            errors.append(f"{key}: нужен непустой список")
            continue
        for k, item in enumerate(items, 1):
            where = f"{key} {k}"
            if not ints(item, ("from_cue", "to_cue"), where):
                continue
            a, b = first_word(item["from_cue"], where), last_word(item["to_cue"], where)
            errors.extend(_title_problems(f"{where} ({label})", item.get("title")))
            if a is None or b is None:
                continue
            if b < a:
                errors.append(f"{where}: to_cue раньше from_cue")
                continue
            s, e = window(words, a, b)
            out[key].append({"from": s, "to": e, "title": (item.get("title") or "").strip()})

    hook_len = sum(m["to"] - m["from"] for m in out["hook"])
    if out["hook"] and not HOOK_MIN <= hook_len <= HOOK_MAX:
        errors.append(f"крючок {hook_len:.1f} с: нужно около 10 с ({HOOK_MIN:g}–{HOOK_MAX:g})")
    elif out["hook"] and not HOOK_SOFT[0] <= hook_len <= HOOK_SOFT[1]:
        warnings.append(f"крючок {hook_len:.1f} с — дальше от 10 с, чем обычно")
    high_len = sum(m["to"] - m["from"] for m in out["highlights"])
    if out["highlights"]:
        if len(out["highlights"]) < HIGH_COUNT_MIN:
            errors.append(f"нарезка: {len(out['highlights'])} момента — чтобы читалась как нарезка, нужно "
                          f"не меньше {HIGH_COUNT_MIN}")
        if not HIGH_MIN <= high_len <= HIGH_MAX:
            errors.append(f"нарезка {high_len:.1f} с: нужно около 30 с ({HIGH_MIN:g}–{HIGH_MAX:g})")
        elif not HIGH_SOFT[0] <= high_len <= HIGH_SOFT[1]:
            warnings.append(f"нарезка {high_len:.1f} с — дальше от 30 с, чем обычно")
        for k, m in enumerate(out["highlights"], 1):
            if m["to"] - m["from"] < 2.0:
                errors.append(f"highlights {k}: момент короче 2 с")

    cuts = plan.get("cuts")
    if not isinstance(cuts, list):
        errors.append("cuts: нужен список (может быть пустым)")
        cuts = []
    prev_end = out["start"]
    for k, item in enumerate(cuts, 1):
        where = f"cuts {k}"
        if not ints(item, ("after_cue", "before_cue"), where):
            continue
        if not isinstance(item.get("why"), str) or not item["why"].strip():
            errors.append(f"{where}: не сказано, почему вырезано")
        a, b = last_word(item["after_cue"], where), first_word(item["before_cue"], where)
        if a is None or b is None:
            continue
        if b <= a:
            errors.append(f"{where}: before_cue должен идти после after_cue")
            continue
        x, y = gap_before(words, a), gap_after(words, b)
        if x < prev_end - 0.001 or y > out["end"] + 0.001:
            errors.append(f"{where}: вырез наложен на соседний или выходит за тело записи")
            continue
        out["cuts"].append({"from": x, "to": y, "why": item.get("why", "").strip()})
        prev_end = y
    begin = out["start"]
    for cut in out["cuts"]:
        if cut["from"] > begin:
            out["ranges"].append([begin, cut["from"]])
        begin = cut["to"]
    if out["end"] > begin:
        out["ranges"].append([begin, out["end"]])

    chapters = plan.get("chapters")
    if not isinstance(chapters, list) or len(chapters) < 2:
        errors.append("chapters: нужно не меньше двух глав (вместе с «Лучшее из этого видео» — три)")
        chapters = chapters if isinstance(chapters, list) else []
    for k, item in enumerate(chapters, 1):
        where = f"chapters {k}"
        if not ints(item, ("start_cue",), where):
            continue
        title, lead = item.get("title"), item.get("lead_in")
        if not isinstance(title, str) or not title.strip() or len(title) > 100 or any(ch in title for ch in "<>"):
            errors.append(f"{where}: название главы — от 1 до 100 знаков, без < >")
        if not isinstance(lead, str) or not LEAD_MIN <= len(lead.strip()) <= LEAD_MAX:
            errors.append(f"{where}: подводка — от {LEAD_MIN} до {LEAD_MAX} знаков")
        w = first_word(item["start_cue"], where)
        if w is None:
            continue
        t = max(gap_after(words, w), out["start"])
        inside = [r for r in out["ranges"] if r[0] - 0.001 <= t < r[1]]
        cut_end = [cut["to"] for cut in out["cuts"] if cut["from"] - 0.001 <= t <= cut["to"] + 0.001]
        if not inside and cut_end and cut_end[0] - t <= 0.3:
            t = cut_end[0]   # the chapter begins right where a cut ends
            inside = [r for r in out["ranges"] if r[0] - 0.001 <= t < r[1]]
        if not inside:
            errors.append(f"{where}: начало главы попадает в вырезанное или за тело записи")
            continue
        out["chapters"].append({"t": t, "title": (title or "").strip(), "lead_in": (lead or "").strip()})
    if out["chapters"]:
        if abs(out["chapters"][0]["t"] - out["start"]) > 0.05:
            errors.append("chapters 1: первая глава должна начинаться с начала тела (body.from_cue)")
        if any(b["t"] <= a["t"] for a, b in zip(out["chapters"], out["chapters"][1:])):
            errors.append("chapters: главы должны идти по порядку")

    theses = plan.get("theses", [])
    if not isinstance(theses, list) or len(theses) > 6 or any(not isinstance(x, str) or not x.strip() for x in theses):
        errors.append("theses: список до 6 строк (можно пустой)")
    else:
        out["theses"] = [x.strip() for x in theses]
    if errors:
        return None, errors, warnings
    out["summary"] = summary(out, duration)
    for k, (a, b) in enumerate(zip(out["summary"]["chapter_marks"], out["summary"]["chapter_marks"][1:]), 1):
        if b - a < CHAPTER_MIN:
            errors.append(f"глава «{out['chapters'][k - 1]['title']}» короче {CHAPTER_MIN:g} с — YouTube её не покажет")
    return (None if errors else out), errors, warnings


def kept_between(ranges, a, b):
    return sum(max(0.0, min(y, b) - max(x, a)) for x, y in ranges)


def summary(r, duration):
    """Lengths for "было -> станет" and where the chapters land on the new timeline."""
    hook = sum(m["to"] - m["from"] for m in r["hook"])
    high = sum(m["to"] - m["from"] for m in r["highlights"])
    teaser_cards = TEASER_CARD * len(r["highlights"])
    opening = hook + high + teaser_cards + BOUNDARY_CARD
    body = sum(b - a for a, b in r["ranges"])
    cut = sum(c["to"] - c["from"] for c in r["cuts"])
    cards = sum(chapter_card(c["lead_in"]) for c in r["chapters"])
    ending = (THESES_CARD if r["theses"] else 0.0) + OUTRO_CARD
    marks, pos = [], opening
    bounds = [c["t"] for c in r["chapters"]] + [r["end"]]
    for k, ch in enumerate(r["chapters"]):
        marks.append(pos)
        pos += chapter_card(ch["lead_in"]) + kept_between(r["ranges"], bounds[k], bounds[k + 1])
    marks.append(pos)   # end of the last chapter
    return {"recording": duration, "head_tail": r["start"] + max(duration - r["end"], 0.0), "cut": cut,
            "body": body, "hook": hook, "highlights": high, "opening": opening, "chapter_cards": cards,
            "ending": ending, "total": opening + body + cards + ending, "chapter_marks": marks}
