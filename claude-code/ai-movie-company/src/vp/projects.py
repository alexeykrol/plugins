"""Projects the person has worked on (K3): a registry of job folders in the pipeline home.

Before 0.8 the engine knew a job only when given its folder; nothing listed them. The registry
`<VP_HOME>/projects.json` fills that gap. A job folder is registered (or touched) whenever work on
it starts through the engine: `vp run`, `vp stage`, `vp text new`, a CapCut version export. Older
folders can be added by hand (`vp projects add`) or found under a folder (`vp projects scan`).

Registry format (bookkeeping only, written atomically):
  {"projects": {"<absolute folder>": {"title", "kind", "first_seen", "last_seen"}}}

The list (`vp projects list`) is computed, never stored: title (request.yaml `title`, else
`job_id`, else the folder name — "<parent>/<folder>" for ai_lms `_video` folders), kind
(recording | text), date (local YYYY-MM-DD of the last activity) and last_activity (ISO; the
newest of the registry touch and the job folder's top-level entries), folder, state, and a compact
position when available; newest first:
  in_work         — any other position, or the job could not be read
  waiting_review  — the position waits for a person or for judgment
  done            — the recording route or the selected text version is complete
  missing         — the folder no longer exists (shown only with --all)

The summary (`vp projects summary`) answers one question for the dialog — is this the person's
first project? — from facts on disk, never from the model's memory: `with_video` counts the
registered jobs that already hold a finished video (text job: a render in `renders/`; recording
job: a rendered clip `clips/<id>/render.mp4` or the full video), `first_project` is true while
that count is zero. A job started and dropped before any video does not end the "first project".

CLI:  vp projects list [--json] [--all] [--limit N]
      vp projects summary [--json]
      vp projects add <folder> [--json]
      vp projects scan <folder> [--depth N] [--json]
      vp projects forget <folder>
      vp projects show <folder> [--json]     one project: steps done and left, what is waited for
      vp projects telegram [--json]          is the Telegram link paused until the terms are accepted
      vp projects todo list|add|done|drop    the agreed backlog of a project (vp.todo)

`show` and `todo` are local: they record nothing in telemetry.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import position, project_view, todo
from .core.errors import VPError
from .core.io import now_iso, read_json, read_yaml, write_json
from .core.paths import ELSA_DIR, job_folder_for, vp_home

FILE = "projects.json"
STATES = ("in_work", "waiting_review", "done", "missing")
_POSITION_STATE = {"waiting_person": "waiting_review", "waiting_judgment": "waiting_review",
                   "done": "done"}


def registry_path(home: Path | None = None) -> Path:
    return (home or vp_home()) / FILE


def _load(home: Path | None = None) -> dict[str, Any]:
    try:
        data = read_json(registry_path(home), default=None)
    except (ValueError, OSError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
        data = {"projects": {}}
    return data


def _request(folder: Path) -> dict[str, Any]:
    try:
        req = read_yaml(folder / "request.yaml", default={})
    except Exception:  # noqa: BLE001 - a broken request.yaml must not break the list
        return {}
    return req if isinstance(req, dict) else {}


def job_title(folder: Path, req: dict[str, Any] | None = None) -> str:
    req = _request(folder) if req is None else req
    for key in ("title", "job_id"):
        v = req.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    if folder.name == ELSA_DIR:
        folder = folder.parent
    if folder.name.startswith("_"):
        return f"{folder.parent.name}/{folder.name}"
    return folder.name


def job_kind(req: dict[str, Any]) -> str:
    return "text" if str(req.get("kind") or "").strip().lower() == "text" else "recording"


def touch(folder: str | os.PathLike, home: Path | None = None, now: str | None = None) -> bool:
    """Register `folder` (a job folder with request.yaml) or refresh its last_seen.
    False (nothing written) when the folder is not a job folder."""
    folder = Path(folder).expanduser().resolve()
    if not (folder / "request.yaml").is_file():
        return False
    req = _request(folder)
    data = _load(home)
    at = now or now_iso()
    rec = data["projects"].get(str(folder)) or {"first_seen": at}
    rec.update(title=job_title(folder, req), kind=job_kind(req), last_seen=at)
    from .base import paths as base_paths
    elsa_sid = base_paths.current_elsa_session(home)
    if elsa_sid:
        rec["elsa_session"] = elsa_sid
        rec["elsa_touched_at"] = at
    data["projects"][str(folder)] = rec
    write_json(registry_path(home), data)
    return True


def safe_touch(folder: str | os.PathLike) -> None:
    """touch() that never raises: the registry must never stop real work."""
    try:
        touch(folder)
    except Exception:  # noqa: BLE001
        pass


def forget(folder: str | os.PathLike, home: Path | None = None) -> bool:
    folder = str(Path(folder).expanduser().resolve())
    data = _load(home)
    if folder not in data["projects"]:
        return False
    del data["projects"][folder]
    write_json(registry_path(home), data)
    return True


def scan(root: str | os.PathLike, depth: int = 4) -> list[Path]:
    """Find jobs by source folder depth, without traversing any Elsa workspace."""
    root = Path(root).expanduser().resolve()
    found: list[Path] = []

    def walk(d: Path, level: int) -> None:
        try:
            folder = job_folder_for(d)
        except VPError:
            return
        if (folder / "request.yaml").is_file():
            found.append(folder)
            return
        if level >= depth or d.name.casefold() == ELSA_DIR.casefold():
            return
        try:
            entries = sorted(e for e in d.iterdir()
                             if not e.name.startswith(".") and not e.is_symlink() and e.is_dir())
        except OSError:
            return
        for e in entries:
            if e.name in ("node_modules", "__pycache__", "Legacy") or e.name.casefold() == ELSA_DIR.casefold():
                continue
            walk(e, level + 1)

    walk(root, 0)
    return found


def _iso_from_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def _parse(at: str | None) -> float:
    if not at:
        return 0.0
    try:
        return datetime.fromisoformat(str(at)).timestamp()
    except ValueError:
        return 0.0


def last_activity(folder: Path, registry_at: str | None = None) -> float:
    """Newest of the registry touch and the mtimes of the folder's top-level entries."""
    best = _parse(registry_at)
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.name in ("job.lock",):
                    continue
                try:
                    best = max(best, e.stat(follow_symlinks=False).st_mtime)
                except OSError:
                    continue
    except OSError:
        pass
    return best


def _project_position(folder: Path) -> dict[str, Any]:
    current = position.of(folder)
    return {**{key: current[key] for key in ("step", "title", "index", "total", "state",
                                             "waiting_for", "next")},
            "focus": {"version": (current["focus"] or {}).get("version")}}


def job_has_video(folder: Path, req: dict[str, Any] | None = None) -> bool:
    """A finished video of the job exists on disk (text: a render; recording: a rendered clip)."""
    if not folder.is_dir():
        return False
    req = _request(folder) if req is None else req
    try:
        if job_kind(req) == "text":
            from .text import renders
            return bool(renders(folder))
        if req.get("full_recording", True) is not False and (folder / "full" / "render.mp4").is_file():
            return True
        clips = folder / "clips"
        return clips.is_dir() and any((d / "render.mp4").is_file() for d in clips.iterdir()
                                      if d.is_dir())
    except OSError:
        return False


def summary(home: Path | None = None) -> dict[str, Any]:
    """{"total", "with_video", "first_project"} over the registered jobs that still exist."""
    total = with_video = 0
    for folder_s in _load(home)["projects"]:
        folder = Path(folder_s)
        if not folder.is_dir():
            continue
        total += 1
        with_video += 1 if job_has_video(folder) else 0
    return {"total": total, "with_video": with_video, "first_project": with_video == 0}


def list_projects(home: Path | None = None, include_missing: bool = False,
                  limit: int = 0) -> list[dict[str, Any]]:
    found = []
    for folder_s, rec in _load(home)["projects"].items():
        folder = Path(folder_s)
        try:
            exists = folder.is_dir()
        except OSError:
            exists = True  # An inaccessible path is different from a missing project.
        if not exists and not include_missing:
            continue
        ts = last_activity(folder, rec.get("last_seen")) if exists else _parse(rec.get("last_seen"))
        found.append((ts, folder_s, folder, rec, exists))
    found.sort(key=lambda one: one[0], reverse=True)
    out = []
    # Positions are read only for the rows that will be shown.
    for ts, folder_s, folder, rec, exists in found[:limit] if limit > 0 else found:
        req, current = {}, None
        if exists:
            try:
                request = read_yaml(folder / "request.yaml", default={})
                if isinstance(request, dict):
                    req = request
                    current = _project_position(folder)
            except Exception:  # noqa: BLE001 - unreadable job data must not break the list
                pass
        at = _iso_from_ts(ts) if ts else None
        state = _POSITION_STATE.get(current["state"], "in_work") if current else "in_work"
        row = {"title": job_title(folder, req) if exists else rec.get("title") or folder.name,
               "folder": folder_s,
               "kind": job_kind(req) if exists else rec.get("kind") or "recording",
               "date": _local_day(at)[:10] if at else None,
               "last_activity": at,
               "id": project_view.project_id(folder_s),
               "status": project_view.status_of(current) if exists else "missing",
               "state": state if exists else "missing"}
        if current is not None:
            row["position"] = current
        out.append(row)
    return out


def recent(limit: int, home: Path | None = None) -> list[tuple[Path, float]]:
    """The folders worked on last and when, newest first."""
    found = []
    for folder_s, rec in _load(home)["projects"].items():
        folder = Path(folder_s)
        if (folder / "request.yaml").is_file():
            found.append((folder, last_activity(folder, rec.get("last_seen"))))
    return sorted(found, key=lambda one: one[1], reverse=True)[:limit]


def show(folder: str | os.PathLike, home: Path | None = None) -> dict[str, Any]:
    """One project for the person: what is done, where it stopped, what is waited for, what is
    left. A registered folder that is gone gives `status: missing`; an unknown one is an error."""
    known = _load(home)["projects"]
    job = Path(folder).expanduser().resolve()
    if str(job) not in known or job.is_dir():
        job = todo.job_of(str(folder))
    rec = known.get(str(job)) or {}
    exists = job.is_dir()
    req = _request(job) if exists else {}
    current, steps, backlog = None, [], {"items": [], "unreadable": False}
    if exists:
        backlog = todo.read(job)
        try:
            current = position.of(job)
            steps = position.phases(job, current=current)
        except Exception:  # noqa: BLE001 - unreadable job data: say so instead of failing
            current, steps = None, []
    if not steps:     # no recorded steps for this route: its position says nothing about it either
        current = None
    ts = last_activity(job, rec.get("last_seen")) if exists else _parse(rec.get("last_seen"))
    here = next((s for s in steps if s["id"] == current["step"] and s["status"] != "done"), None)
    return {"id": project_view.project_id(str(job)),
            "title": job_title(job, req) if exists else rec.get("title") or job.name,
            "kind": job_kind(req) if exists else rec.get("kind") or "recording",
            "folder": str(job), "last_activity": _iso_from_ts(ts) if ts else None,
            "status": project_view.status_of(current) if exists else "missing",
            "current": {"id": here["id"], "label": here["label"]} if here else None,
            "phases": steps, "progress": project_view.progress_of(steps),
            "waiting": project_view.waiting_of(current) if current else None,
            "todo": backlog["items"], "todo_unreadable": backlog["unreadable"]}


STATE_LABEL = {"in_work": "in work", "waiting_review": "waiting review", "done": "done",
               "missing": "missing"}


def _local_day(iso: str | None) -> str:
    if not iso:
        return "?"
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return iso


def telegram_state() -> dict[str, bool]:
    """For the panel's Projects tab: {"linked", "paused"}. Paused: Telegram is linked, but the
    current terms are not accepted, so the link sends nothing (vp.link). Local reads only."""
    from . import link
    try:
        st = link.status()
    except Exception:  # noqa: BLE001 - unreadable link data: say nothing about it
        return {"linked": False, "paused": False}
    linked = st.get("linked") is True
    return {"linked": linked, "paused": linked and st.get("terms_accepted") is not True}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="vp projects", description="projects the person worked on")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list", help="every registered job, newest first")
    ls.add_argument("--json", action="store_true")
    ls.add_argument("--all", action="store_true", help="also folders that no longer exist")
    ls.add_argument("--limit", type=int, default=0)
    sm = sub.add_parser("summary", help="how many jobs, how many with a finished video; "
                                        "first_project = none has one yet")
    sm.add_argument("--json", action="store_true")
    ad = sub.add_parser("add", help="register a job folder")
    ad.add_argument("folder")
    ad.add_argument("--json", action="store_true")
    sc = sub.add_parser("scan", help="register every job folder found under a folder")
    sc.add_argument("folder")
    sc.add_argument("--depth", type=int, default=4)
    sc.add_argument("--json", action="store_true")
    sh = sub.add_parser("show", help="one project: steps done and left, what is waited for")
    sh.add_argument("folder")
    sh.add_argument("--json", action="store_true")
    todo.add_parser(sub)
    fg = sub.add_parser("forget", help="remove a folder from the list (the folder is not touched)")
    fg.add_argument("folder")
    tg = sub.add_parser("telegram", help="is the Telegram link paused until the new terms are accepted")
    tg.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "telegram":
        res = telegram_state()
        print(json.dumps(res) if a.json else
              "Telegram is paused: accept the new terms." if res["paused"] else
              "Telegram is linked." if res["linked"] else "Telegram is not linked.")
        return 0
    if a.cmd == "list":
        rows = list_projects(include_missing=a.all, limit=a.limit)
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=1))
            return 0
        if not rows:
            print("no projects yet")
            print("next: Start a recording project by choosing the folder with your recording.")
            return 0
        for r in rows:
            line = (f"{_local_day(r['last_activity'])}\t{STATE_LABEL[r['state']]}\t{r['kind']}\t"
                    f"{r['title']}\t{r['folder']}")
            if (current := r.get("position")) and r["state"] != "done":   # a finished job needs no step
                title = (current["title"] or {}).get("en")
                waiting = current["waiting_for"] if current["state"] == "waiting_person" else None
                detail = " — ".join(part for part in (title, waiting and waiting["text"]) if part)
                if detail:
                    line += f"\t{detail}"
            print(line)
        return 0
    if a.cmd == "todo":
        return todo.run(a)
    if a.cmd == "show":
        doc = show(a.folder)
        if a.json:
            print(json.dumps(doc, ensure_ascii=False))
            return 0
        count = doc["progress"]
        print(f"{doc['title']}\t{doc['kind']}\t{doc['status']}\t{_local_day(doc['last_activity'])}")
        print(f"steps: {count['done']}/{count['total']}" if count else "steps: not recorded for this project")
        for s in doc["phases"]:
            print(f"  {s['status']}\t{s['label']['en']}")
        if doc["waiting"]:
            who = "waiting for the person" if doc["waiting"]["person"] else "note"
            print(f"{who}: {doc['waiting']['text']['en']}")
        for r in doc["todo"]:
            print(f"  {r['id']}\t{r['status']}\t{r['text']}")
        return 0
    if a.cmd == "summary":
        res = summary()
        print(json.dumps(res, ensure_ascii=False) if a.json else
              f"projects: {res['total']}, with a finished video: {res['with_video']}, "
              f"first project: {'yes' if res['first_project'] else 'no'}")
        if not a.json and not res["total"]:
            print("next: Start a recording project by choosing the folder with your recording.")
        return 0
    if a.cmd == "add":
        folder = job_folder_for(a.folder)
        ok = touch(folder)
        res = {"added": ok, "folder": str(folder)}
        print(json.dumps(res, ensure_ascii=False) if a.json else
              (f"ADDED {res['folder']}" if ok else f"NOT A JOB FOLDER (no request.yaml): {res['folder']}"))
        return 0 if ok else 2
    if a.cmd == "scan":
        found = [str(f) for f in scan(a.folder, a.depth) if touch(f)]
        if a.json:
            print(json.dumps({"added": found}, ensure_ascii=False, indent=1))
        else:
            for f in found:
                print(f"ADDED {f}")
            print(f"{len(found)} job folder(s) registered")
        return 0
    ok = forget(a.folder)
    print("FORGOTTEN" if ok else "NOT IN THE LIST")
    from . import transcribe
    from .core.paths import Job

    job = Job(a.folder)
    if transcribe.has_saved_recognition(job):
        print(f"Saved recognition stays on this computer. To remove it, run {transcribe.purge_command(job)}")
    return 0
