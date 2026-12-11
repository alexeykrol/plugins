#!/usr/bin/env python3
"""full-plan-check <job>

Checks the chapter plan Elsa wrote, case/full-plan.json (schema in TOOLS.md): hook about 10 s
with a readable title, about 30 s of labelled highlights (at least three moments), every cut
with a reason, chapters with a title and a lead-in, each at least 10 s on the new timeline.
Prints "было -> станет" by length, what is cut and why, and where every chapter lands.
Exit 1 lists the problems.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402
import _plan  # noqa: E402


def report(r):
    s = r["summary"]
    lines = [f"было → станет: {c.clock(s['recording'])} → {c.clock(s['total'])}",
             f"  начало: крючок {s['hook']:.1f} с + нарезка {s['highlights']:.1f} с "
             f"({len(r['highlights'])} моментов) + карточки = {s['opening']:.1f} с",
             f"  запись: оставлено {c.clock(s['body'])}, вырезано {c.clock(s['cut'])} внутри "
             f"и {c.clock(s['head_tail'])} в начале и конце",
             f"  карточки глав {s['chapter_cards']:.1f} с, финал {s['ending']:.1f} с"]
    if r["cuts"]:
        lines.append("вырезано:")
        lines += [f"  {c.clock(x['from'])}–{c.clock(x['to'])} ({x['to'] - x['from']:.0f} с): {x['why']}"
                  for x in r["cuts"]]
    lines.append("главы (время в новом видео):")
    lines.append("  0:00 Лучшее из этого видео")
    for ch, t in zip(r["chapters"], s["chapter_marks"]):
        lines.append(f"  {c.clock(t)} {ch['title']} — {ch['lead_in']}")
    if r["theses"]:
        lines.append(f"  {c.clock(s['chapter_marks'][-1])} Главное из этого видео")
    return lines


def main(argv):
    if not argv:
        raise c.Stop("нужно: full-plan-check <job>")
    job = c.job_dir(argv[0])
    plan = c.read_json(job / "case" / "full-plan.json", "плана полного видео (case/full-plan.json)")
    duration = c.probe(c.recording(job))["duration"]
    resolved, errors, warnings = _plan.resolve(plan, c.cues(job), c.words(job), duration)
    for line in warnings:
        print(f"внимание: {line}")
    if errors:
        for line in errors:
            print(f"ОШИБКА: {line}")
        print(f"план не принят: ошибок {len(errors)}")
        return c.EXIT_CHECK
    for line in report(resolved):
        print(line)
    print("план годен")
    return c.EXIT_OK


if __name__ == "__main__":
    c.run_main(main)
