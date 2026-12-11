#!/usr/bin/env python3
"""upload-sheet <job>

Builds case/upload.json, the manifest `vp upload-set <job> case/upload.json` takes, and
case/upload.md to read, from case/texts.json written by Elsa (schema in TOOLS.md). Full video
first: the chosen one of about five titles, description = text + chapters (case/full/chapters.txt)
+ hashtags, all tags (speaker and channel names from params first), series playlist and «Горячее»,
captions case/full/full.srt, the chosen cover. Reels: own titles, the full video's description
without the chapter marks and without any "Полное видео: ссылка" line, series playlist.
All private, no paid promotion, not for kids, not synthetic media.
Refuses (exit 1): platform limits, a link line, third person about the channel owner (the owner's
name, «спикер», «автор», «ведущий» in a title or description), missing files, reels over 3 minutes.
Third-person verb forms are only reported as warnings: the code does not guess the subject.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402

TITLE_MAX, DESCRIPTION_MAX, TAGS_MAX, TAG_MAX, HASHTAGS_MAX = 100, 5000, 500, 100, 15
REEL_MAX = 180.0
THUMB_MAX = 2 * 1024 * 1024
PLACEHOLDER = "<ссылка на полное видео>"
TITLES_MIN, TITLES_SOFT = 3, 5
ROLE_WORDS = re.compile(r"\b(спикер\w*|автор(?:а|у|ом|е|ы|ов)?|ведущ(?:ий|его|ему|им|ем))\b", re.I)
LINK_LINE = re.compile(r"(полное видео\s*[:—-]|youtu\.?be|" + re.escape(PLACEHOLDER) + ")", re.I)
THIRD_VERBS = re.compile(r"\b(рассказывает|объясняет|показывает|делится|отвечает|считает|говорит|"
                         r"рассказал|объяснил|показал|поделился|ответил)\b", re.I)


def name_stems(names):
    """Word stems of the owner's names: endings of Russian cases may follow (Анны, Ивановой)."""
    stems = set()
    for name in names:
        for part in name.split():
            part = re.sub(r"[^\w-]", "", part)
            if len(part) >= 3:
                stems.add(part[:len(part) - 2] if len(part) > 5 else part)
    return sorted(stems, key=len, reverse=True)


def person_problems(text, stems):
    """Errors: the channel owner named or called by role inside a text (third person)."""
    out = []
    for stem in stems:
        m = re.search(rf"\b{re.escape(stem)}\w*", text, re.I)
        if m:
            out.append(f"имя владельца канала в тексте («{m.group(0)}») — пишется от первого лица или обезличенно")
    m = ROLE_WORDS.search(text)
    if m:
        out.append(f"«{m.group(0)}» о владельце канала — пишется от первого лица или обезличенно")
    return out


def verb_warnings(text):
    return [f"«{m.group(0)}» — проверьте, что это не третье лицо о владельце канала"
            for m in THIRD_VERBS.finditer(text)]


def tags_length(tags):
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(len(tags) - 1, 0)


def clean_tags(tags):
    out, seen = [], set()
    for t in tags:
        t = " ".join(str(t).replace(",", " ").split()).lstrip("#")
        if t and t.casefold() not in seen:
            seen.add(t.casefold())
            out.append(t)
    return out


def limit_problems(title, description, tags):
    out = []
    if not title.strip():
        out.append("пустое название")
    if len(title) > TITLE_MAX:
        out.append(f"название длиннее {TITLE_MAX} знаков ({len(title)})")
    if "\n" in title:
        out.append("перенос строки в названии")
    for label, text in (("название", title), ("описание", description)):
        if "<" in text or ">" in text:
            out.append(f"{label}: символы < > YouTube не принимает")
    if len(description) > DESCRIPTION_MAX or len(description.encode("utf-8")) > DESCRIPTION_MAX:
        out.append(f"описание длиннее {DESCRIPTION_MAX} знаков")
    if any(len(t) > TAG_MAX or "<" in t or ">" in t for t in tags):
        out.append("тег длиннее 100 знаков или с < >")
    if tags_length(tags) > TAGS_MAX:
        out.append(f"теги вместе длиннее {TAGS_MAX} знаков ({tags_length(tags)})")
    return out


def text_problems(label, title, description, stems):
    """(errors, warnings) of the texts of one video."""
    errors, warnings = [], []
    for part, text in (("название", title), ("описание", description)):
        errors += [f"{label}, {part}: {x}" for x in person_problems(text, stems)]
        warnings += [f"{label}, {part}: {x}" for x in verb_warnings(text)]
    for line in description.splitlines():
        if LINK_LINE.search(line):
            errors.append(f"{label}: строка со ссылкой «{line.strip()[:60]}» — у рилсов её нет (решение 26.11), "
                          "ссылку на полное видео ставят руками как «Связанное видео»")
    return errors, warnings


def build(texts, p, chapters, reel_ids):
    """(manifest, errors, warnings) from texts.json content; files are checked by main."""
    errors, warnings = [], []
    full = texts.get("full") if isinstance(texts, dict) else None
    if not isinstance(full, dict):
        return None, ["texts.json: нет раздела full"], []
    titles = full.get("titles")
    if not isinstance(titles, list) or len(titles) < TITLES_MIN or not all(isinstance(t, str) for t in titles):
        errors.append(f"full.titles: нужно около {TITLES_SOFT} вариантов названия (не меньше {TITLES_MIN})")
        titles = []
    elif len(titles) != TITLES_SOFT:
        warnings.append(f"full.titles: вариантов {len(titles)}, обычно {TITLES_SOFT}")
    chosen = full.get("chosen")
    if chosen not in titles:
        errors.append("full.chosen: название не выбрано человеком (должно совпадать с одним из titles)")
    prose = (full.get("description") or "").strip()
    if not prose:
        errors.append("full.description: нет текста описания")
    hashtags = full.get("hashtags") or []
    if (not isinstance(hashtags, list) or len(hashtags) > HASHTAGS_MAX
            or any(not isinstance(h, str) or not re.fullmatch(r"#\S+", h) for h in hashtags)):
        errors.append(f"full.hashtags: список вида «#слово», не больше {HASHTAGS_MAX}")
        hashtags = []
    if full.get("thumbnail") not in ("a", "b", "c") and not isinstance(full.get("thumbnail"), str):
        errors.append("full.thumbnail: имя выбранной обложки (a, b или c)")
    names = [p["speaker_name"]] + list(p.get("speaker_aliases") or []) + [p["channel_name"]]
    stems = name_stems([p["speaker_name"]] + list(p.get("speaker_aliases") or []))
    base_tags = clean_tags(names + list(full.get("tags") or []))
    tag_line = " ".join(hashtags)
    full_description = "\n\n".join(x for x in (prose, chapters.strip(), tag_line) if x)
    reel_description = "\n\n".join(x for x in (prose, tag_line) if x)
    playlists_full = [p["series_playlist"], p["hot_playlist"]]
    title = chosen if chosen in titles else ""
    for t in titles:
        bad, warn = text_problems(f"вариант названия «{t[:30]}»", t, "", stems)
        errors += bad
        warnings += warn
        errors += [f"вариант названия «{t[:30]}»: {x}" for x in limit_problems(t, "", [])]
    bad, warn = text_problems("полное видео", title, full_description, stems)
    errors += bad
    warnings += warn
    errors += [f"полное видео: {x}" for x in limit_problems(title or "-", full_description, base_tags)]
    common = dict(privacy="private", category_id=str(p.get("category_id") or "28"), language=p.get("language") or "ru",
                  made_for_kids=False, paid_promotion=False, contains_synthetic_media=False)
    videos = [dict(id="full", file="case/full/full.mp4", title=title, description=full_description, tags=base_tags,
                   playlists=playlists_full, thumbnail=f"case/thumbs/cover-{full.get('thumbnail')}.jpg",
                   captions="case/full/full.srt", **common)]
    reels = texts.get("reels") or {}
    if not isinstance(reels, dict):
        errors.append("texts.json: reels — объект {rNN: {title}}")
        reels = {}
    for rid in sorted(set(reel_ids) - set(reels)):
        errors.append(f"{rid}: рилс собран, а названия в texts.json нет")
    for rid in sorted(set(reels) - set(reel_ids)):
        errors.append(f"{rid}: название есть, а рилса в case/reels нет")
    for rid in sorted(set(reels) & set(reel_ids)):
        item = reels[rid] if isinstance(reels[rid], dict) else {}
        rtitle = (item.get("title") or "").strip()
        tags = clean_tags(names + list(item.get("tags") or full.get("tags") or []))
        bad, warn = text_problems(rid, rtitle, reel_description, stems)
        errors += bad
        warnings += warn
        errors += [f"{rid}: {x}" for x in limit_problems(rtitle, reel_description, tags)]
        videos.append(dict(id=rid, file=f"case/reels/{rid}.mp4", title=rtitle, description=reel_description,
                           tags=tags, playlists=[p["series_playlist"]], **common))
    manifest = {"series": p["series_playlist"], "link_placeholder": PLACEHOLDER, "videos": videos}
    if p.get("hot_playlist_id"):
        manifest["hot_playlist_id"] = p["hot_playlist_id"]
    else:
        warnings.append(f"нет hot_playlist_id: плейлист «{p['hot_playlist']}» будет найден или создан по названию")
    return manifest, errors, warnings


def sheet_md(manifest, texts):
    full = texts["full"]
    md = ["# Лист загрузки на YouTube", "",
          "Всё загружается **приватными черновиками**: не для детей, без платного продвижения, "
          "«изменённый или синтезированный контент» — нет. Полное видео первым.", "",
          "## Названия полного видео (выбрано отмечено)", ""]
    md += [f"- {'**' + t + '** ← выбрано' if t == full.get('chosen') else t}" for t in full["titles"]]
    for v in manifest["videos"]:
        md += ["", f"## {v['id']} — {v['title']}", "", f"- Файл: `{v['file']}`", f"- Плейлисты: {', '.join(v['playlists'])}"]
        if "thumbnail" in v:
            md += [f"- Обложка: `{v['thumbnail']}`", f"- Субтитры: `{v['captions']}`"]
        md += ["", "Описание:", "", "```", v["description"], "```", "", f"Теги: {', '.join(v['tags'])}"]
    md += ["", "## Руками в Студии после загрузки", "",
           "- «Связанное видео» у каждого рилса — полное видео.",
           "- Полное видео — в начало плейлиста «Горячее» (позицию команда загрузки не ставит).",
           "- Подписчиков не уведомлять — при публикации (у команды загрузки нет такого поля; черновики приватные).",
           "- Тест названий и обложек — по желанию."]
    return "\n".join(md) + "\n"


def main(argv):
    if not argv:
        raise c.Stop("нужно: upload-sheet <job>")
    job = c.job_dir(argv[0])
    p = c.params(job)
    texts = c.read_json(job / "case" / "texts.json", "текстов (case/texts.json)")
    chapters_path = job / "case" / "full" / "chapters.txt"
    if not chapters_path.is_file():
        raise c.Stop("нет case/full/chapters.txt — сначала full")
    reel_ids = sorted(x.stem for x in (job / "case" / "reels").glob("r*.mp4"))
    manifest, errors, warnings = build(texts, p, chapters_path.read_text(encoding="utf-8"), reel_ids)
    if manifest:
        for v in manifest["videos"]:
            for key in ("file", "thumbnail", "captions"):
                if key in v and not (job / v[key]).is_file():
                    errors.append(f"{v['id']}: нет файла {v[key]}")
            if "thumbnail" in v and (job / v["thumbnail"]).is_file() and (job / v["thumbnail"]).stat().st_size >= THUMB_MAX:
                errors.append(f"{v['id']}: обложка 2 МБ или больше")
            if v["id"] != "full" and (job / v["file"]).is_file() and c.duration(job / v["file"]) > REEL_MAX:
                errors.append(f"{v['id']}: рилс длиннее 3 минут")
    for line in warnings:
        print(f"внимание: {line}")
    if errors:
        for line in errors:
            print(f"ОШИБКА: {line}")
        print(f"лист загрузки не собран: ошибок {len(errors)}")
        return c.EXIT_CHECK
    c.write_json(job / "case" / "upload.json", manifest)
    (job / "case" / "upload.md").write_text(sheet_md(manifest, texts), encoding="utf-8")
    print(f"лист загрузки: {job / 'case' / 'upload.json'} ({len(manifest['videos'])} видео), "
          f"для чтения: {job / 'case' / 'upload.md'}")
    print(f"загрузка: vp upload-set {job} case/upload.json --send")
    return c.EXIT_OK


if __name__ == "__main__":
    c.run_main(main)
