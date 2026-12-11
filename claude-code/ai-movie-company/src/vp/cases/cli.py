"""`vp case …` — browse cases and lead a job along a case on rails (docs/knowledge/cases/CONTRACT.md).

Knowledge-pack cases (descriptions Elsa matches a wish to) keep their `list`/`show`; cases on
rails are shipped packages (`vp.cases`) and add `use`, `step`, `tool`, `done`, `note`, `passes`.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import uuid
from pathlib import Path

from . import CaseError, load, packages, step_of, summary, tool_path, tools
from . import job as case_job
from . import journal
from ..core.io import now_iso
from ..core.paths import Job

EXIT_REFUSED = 2


def _out(args, data: dict | list, text: str) -> None:
    print(json.dumps(data, ensure_ascii=False) if getattr(args, "json", False) else text)


def _refuse(args, code: str, en: str, ru: str | None = None, **extra) -> int:
    if getattr(args, "json", False):
        print(json.dumps({"ok": False, "error": code, "message": {"en": en, "ru": ru or en}, **extra},
                         ensure_ascii=False))
    else:
        print(en)
    return EXIT_REFUSED


def _rails(warn: bool = True) -> list[dict]:
    try:
        return packages()
    except CaseError as exc:
        if warn:
            print(f"Cases on rails are unavailable: {exc}", file=sys.stderr)
        return []


# ---- list / show ------------------------------------------------------------------------------

def _list(args) -> int:
    from ..kpack import load as kpack_load

    rails = _rails()
    cases = kpack_load()["cases"]
    if args.json:
        print(json.dumps([summary(c) for c in rails] + cases, ensure_ascii=False))
        return 0
    for case in rails:
        print(f"{case['id']}  {case['title'][args.lang]}  (rails, {case['channel']} {case['version']})")
    for case in cases:
        print(f"{case['id']}  {case['title'][args.lang]}  ({case['scenario']}, {case['status']})")
    if not cases:
        print("No cases in the active knowledge pack")
    return 0


def _show_data(case: dict) -> dict:
    return {**case, "rails": True, "tools": tools(case["id"])}


def _show(args) -> int:
    case = next((c for c in _rails() if c["id"] == args.id), None)
    if case is None:
        from ..kpack.cli import case_main
        return case_main(["show", args.id, "--lang", args.lang] + (["--json"] if args.json else []))
    if args.json:
        print(json.dumps(_show_data(case), ensure_ascii=False))
        return 0
    lang = args.lang
    print(f"{case['id']}  {case['title'][lang]}  (rails, {case['channel']} {case['version']})")
    print(case["summary"][lang])
    print(f"For: {case['for'][lang]}")
    print("Result:")
    for item in case["result"]:
        print(f"  • {item[lang]}")
    print("Material:")
    for item in case["material"]:
        print(f"  • {item[lang]} — if missing: {item['if_missing'][lang]}")
    print("Steps:")
    for step in case["steps"]:
        print(f"  {step['n']}. {step['title'][lang]} ({step['who']}, gate {step['gate']})")
    print("Modes: " + ", ".join(case["modes"]))
    return 0


# ---- a job on a case --------------------------------------------------------------------------

def _job_root(value: str) -> Path:
    return Job(value).root


def _state(args) -> tuple[Path, dict, dict] | int:
    root = _job_root(args.job)
    try:
        state = case_job.read(root)
        if state is None:
            return _refuse(args, "no_case", f"This job is not on a case: {root}. Start one with "
                           "`vp case use <job> <id>`.",
                           f"Это задание не идёт по кейсу: {root}. Начать — `vp case use <job> <id>`.")
        case = load(state["id"])
    except CaseError as exc:
        return _refuse(args, "case_error", str(exc))
    return root, state, case


def _commands(templates: list[str], root: Path) -> list[str]:
    """Literal commands with `<job>` filled in (shell-quoted); other placeholders stay."""
    out = []
    for template in templates:
        words = [w.replace("<job>", str(root)) for w in shlex.split(template)]
        out.append(" ".join(w if w.startswith("<") and w.endswith(">") else shlex.quote(w)
                            for w in words))
    return out


def _mode_refusal(case: dict, mode: str) -> tuple[str, str]:
    t_en, t_ru, v = case["title"]["en"], case["title"]["ru"], case["version"]
    if case["channel"] == "beta":
        return (f"The case “{t_en}” is in beta (version {v}): manual mode only — you accept the result "
                "after each step with an approval. Automatic and batch modes open when the case is stable.",
                f"Кейс «{t_ru}» пока в бете (версия {v}): только ручной режим — вы принимаете результат "
                "после каждого шага с согласованием. Автоматический и пакетный режимы откроются, когда "
                "кейс станет стабильным.")
    return (f"The case “{t_en}” (version {v}) has no {mode} mode.",
            f"У кейса «{t_ru}» (версия {v}) нет режима «{mode}».")


def _use(args) -> int:
    root = _job_root(args.job)
    if not root.is_dir():
        return _refuse(args, "no_job", f"No job folder: {root}", f"Нет папки задания: {root}")
    try:
        case = load(args.id)
        existing = case_job.read(root)
    except CaseError as exc:
        return _refuse(args, "case_error", str(exc))
    if args.mode not in case["modes"]:
        en, ru = _mode_refusal(case, args.mode)
        return _refuse(args, "mode_refused", en, ru, channel=case["channel"], modes=case["modes"])
    if existing is not None:
        return _refuse(args, "already_on_case",
                       f"This job is already on the case {existing['id']} (step {existing.get('step')}).",
                       f"Это задание уже идёт по кейсу {existing['id']} (шаг {existing.get('step')}).")
    at = now_iso()
    pass_id = uuid.uuid4().hex[:12]
    state = {"id": case["id"], "version": case["version"], "mode": args.mode, "started_at": at,
             "step": case["steps"][0]["id"], "done": [], "pass": pass_id, "finished_at": None,
             "journal": {"steps": [], "corrections": []}}
    journal.start_pass(pass_id, case["id"], case["version"], args.mode, str(root), at)
    case_job.write(root, state)
    _out(args, {"ok": True, **state},
         f"Job on the case {case['id']} v{case['version']} ({args.mode}); step 1: "
         f"{case['steps'][0]['title']['en']}")
    return 0


def _step_doc(root: Path, state: dict, case: dict) -> dict:
    step = step_of(case, state["step"]) if state.get("step") else None
    total = len(case["steps"])
    doc = {"case": case["id"], "version": state["version"], "mode": state["mode"], "total": total,
           "finished": step is None}
    if state["version"] != case["version"]:
        doc["case_version_now"] = case["version"]
    if step is None:
        return doc
    gated = step["gate"] != "none"
    doc.update({
        "n": step["n"], "id": step["id"], "title": step["title"], "who": step["who"],
        "do": _commands(step["do"], root), "rules": step["rules"], "out": step["out"],
        "check": step["check"], "gate": step["gate"],
        "show": {"files": step["out"], "ask": ["Принять", "Уточнить"]} if gated else None,
        "done_command": _commands([f"vp case done <job> {step['id']}"
                                   + (" --accepted" if gated else "")], root)[0],
    })
    return doc


def _step(args) -> int:
    got = _state(args)
    if isinstance(got, int):
        return got
    root, state, case = got
    doc = _step_doc(root, state, case)
    if doc["finished"]:
        _out(args, doc, f"Case {case['id']}: all {doc['total']} steps are done.")
        return 0
    lines = [f"Step {doc['n']}/{doc['total']}: {doc['title']['en']} ({doc['who']}, gate {doc['gate']})"]
    lines += [f"  do: {c}" for c in doc["do"]]
    lines += [f"  rule: {r['ru']}" for r in doc["rules"]]
    lines += [f"  out: {o}" for o in doc["out"]]
    if doc["check"]:
        lines.append(f"  check: {doc['check']} (runs on done)")
    if doc["show"]:
        lines.append("  ask the person: Принять / Уточнить")
    lines.append(f"  then: {doc['done_command']}")
    _out(args, doc, "\n".join(lines))
    return 0


def run_tool(case: dict, name: str, root: Path, extra: list[str], *, capture: bool) -> tuple[int, str]:
    """Run a fixed tool of the case with the engine's own Python in isolated mode."""
    script = tool_path(case["id"], name)
    env = {**os.environ, "VP_CASE_ID": case["id"], "VP_CASE_VERSION": case["version"],
           "VP_JOB": str(root)}
    cmd = [sys.executable, "-I", str(script), str(root), *extra]
    if capture:
        proc = subprocess.run(cmd, cwd=root, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True)
        return proc.returncode, proc.stdout
    sys.stdout.flush()
    return subprocess.run(cmd, cwd=root, env=env).returncode, ""


def _tool(args) -> int:
    got = _state(args)
    if isinstance(got, int):
        return got
    root, state, case = got
    try:
        tool_path(case["id"], args.name)
    except CaseError:
        return _refuse(args, "unknown_tool",
                       f"The case {case['id']} has no tool {args.name!r}; only its fixed tools run "
                       f"inside a case: {', '.join(tools(case['id'])) or 'none shipped'}.",
                       f"У кейса {case['id']} нет инструмента {args.name!r}; в кейсе работают только "
                       "его закреплённые инструменты.", tools=tools(case["id"]))
    rc, output = run_tool(case, args.name, root, list(args.args), capture=args.json)
    if args.json:
        print(json.dumps({"ok": rc == 0, "tool": args.name, "rc": rc, "output": output},
                         ensure_ascii=False))
    return rc


def _done(args) -> int:
    got = _state(args)
    if isinstance(got, int):
        return got
    root, state, case = got
    current = step_of(case, state["step"]) if state.get("step") else None
    if current is None:
        return _refuse(args, "finished", f"The case {case['id']} is already finished for this job.",
                       f"Кейс {case['id']} для этого задания уже пройден.")
    asked = step_of(case, args.step)
    if asked is None:
        return _refuse(args, "unknown_step", f"The case {case['id']} has no step {args.step!r}.",
                       f"У кейса {case['id']} нет шага {args.step!r}.")
    if asked["id"] != current["id"]:
        return _refuse(args, "out_of_order",
                       f"Steps go in order: now step {current['n']} “{current['title']['en']}” "
                       f"({current['id']}), not {asked['n']} ({asked['id']}).",
                       f"Шаги идут по порядку: сейчас шаг {current['n']} «{current['title']['ru']}», "
                       f"а не {asked['n']}.", current=current["id"])
    if current["gate"] != "none" and not (args.accepted or args.corrected):
        return _refuse(args, "needs_person",
                       f"Step {current['n']} is approved by the person: show the result, ask "
                       "«Принять» / «Уточнить», then close it with --accepted or --corrected.",
                       f"Шаг {current['n']} принимает человек: покажите результат, спросите "
                       "«Принять» / «Уточнить», потом закройте шаг с --accepted или --corrected.")
    missing = [o for o in current["out"] if not (root / o).exists()]
    if missing:
        return _refuse(args, "missing_out", "The step's output is missing: " + ", ".join(missing),
                       "Нет результата шага: " + ", ".join(missing), missing=missing)
    at = now_iso()
    check, rc, output = current["check"], None, ""
    if check:
        try:
            tool_path(case["id"], check)
        except CaseError:
            return _refuse(args, "check_missing",
                           f"The check tool {check!r} of step {current['n']} is not shipped with the case.",
                           f"Инструмента проверки {check!r} шага {current['n']} нет в кейсе.")
        rc, output = run_tool(case, check, root, [], capture=args.json)
        if rc != 0:
            row = {"step": current["id"], "n": current["n"], "result": "check_failed",
                   "check": check, "check_rc": rc, "at": at}
            journal.add_step_run(state["pass"], current["id"], current["n"], "check_failed", check, rc, at)
            state["journal"]["steps"].append(row)
            case_job.write(root, state)
            return _refuse(args, "check_failed",
                           f"Check {check} failed (exit {rc}); step {current['n']} stays open.",
                           f"Проверка {check} не прошла; шаг {current['n']} остаётся открытым.",
                           rc=rc, output=output)
    result = "corrected" if args.corrected else "accepted" if args.accepted else "done"
    journal.add_step_run(state["pass"], current["id"], current["n"], result, check, rc, at)
    state["journal"]["steps"].append({"step": current["id"], "n": current["n"], "result": result,
                                      "check": check, "check_rc": rc, "at": at})
    state["done"].append(current["id"])
    following = case["steps"][current["n"]] if current["n"] < len(case["steps"]) else None
    state["step"] = following["id"] if following else None
    if following is None:
        state["finished_at"] = at
        journal.finish_pass(state["pass"], at)
    case_job.write(root, state)
    nxt = (f"next: step {following['n']}/{len(case['steps'])} {following['title']['en']}"
           if following else "the case is finished")
    _out(args, {"ok": True, "closed": current["id"], "result": result, "check_rc": rc,
                "next": following["id"] if following else None, "finished": following is None},
         f"Step {current['n']} {current['id']} closed ({result}); {nxt}.")
    return 0


def _note(args) -> int:
    got = _state(args)
    if isinstance(got, int):
        return got
    root, state, case = got
    if step_of(case, args.step) is None:
        return _refuse(args, "unknown_step", f"The case {case['id']} has no step {args.step!r}.",
                       f"У кейса {case['id']} нет шага {args.step!r}.")
    words = " ".join(args.words).strip()
    if not words:
        return _refuse(args, "no_words", "A correction needs the person's words.",
                       "Для уточнения нужны слова человека.")
    at = now_iso()
    journal.add_correction(state["pass"], case["id"], state["version"], args.step, args.to, words, at)
    row = {"step": args.step, "address": args.to, "words": words, "at": at}
    state["journal"]["corrections"].append(row)
    case_job.write(root, state)
    _out(args, {"ok": True, **row},
         f"Correction to the {'case' if args.to == 'case' else 'job only'} recorded for step {args.step}.")
    return 0


def _passes(args) -> int:
    rows = journal.passes(args.id)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    if not rows:
        print("No passes yet")
    for row in rows:
        state = f"finished {row['finished_at']}" if row["finished_at"] else "in progress"
        print(f"{row['id']}  {row['case_id']} v{row['case_version']} ({row['mode']})  {row['job']}  "
              f"started {row['started_at']}, {state}; steps {len(row['steps'])}, "
              f"corrections {len(row['corrections'])}")
        for c in row["corrections"]:
            print(f"  [{c['step']} → {c['address']}] {c['words']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="vp case", description="Cases: browse, and lead a job on rails")
    sub = ap.add_subparsers(dest="action", required=True)
    listing = sub.add_parser("list")
    show = sub.add_parser("show")
    show.add_argument("id")
    for command in (listing, show):
        command.add_argument("--lang", choices=("en", "ru"), default="en")
    use = sub.add_parser("use", help="put a job on a case")
    use.add_argument("job")
    use.add_argument("id")
    use.add_argument("--mode", choices=("manual", "auto", "batch"), default="manual")
    step = sub.add_parser("step", help="the job's current step")
    step.add_argument("job")
    tool = sub.add_parser("tool", help="run a fixed tool of the job's case")
    tool.add_argument("job")
    tool.add_argument("name")
    tool.add_argument("args", nargs=argparse.REMAINDER)
    done = sub.add_parser("done", help="close the current step (runs its check)")
    done.add_argument("job")
    done.add_argument("step")
    answer = done.add_mutually_exclusive_group()
    answer.add_argument("--accepted", action="store_true")
    answer.add_argument("--corrected", action="store_true")
    note = sub.add_parser("note", help="record the person's correction")
    note.add_argument("job")
    note.add_argument("--step", required=True)
    note.add_argument("--to", required=True, choices=("case", "job"))
    note.add_argument("words", nargs="+")
    passes_p = sub.add_parser("passes", help="the journal of passes")
    passes_p.add_argument("id", nargs="?")
    for command in (listing, show, use, step, tool, done, note, passes_p):
        command.add_argument("--json", action="store_true")
    return ap


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    return {"list": _list, "show": _show, "use": _use, "step": _step, "tool": _tool,
            "done": _done, "note": _note, "passes": _passes}[args.action](args)
