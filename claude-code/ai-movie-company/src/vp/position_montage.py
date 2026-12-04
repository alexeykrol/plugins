"""Read-only position of a montage (a folder of clips cut to music), from the files it leaves.

The files are walked in the route's order and the first missing one is the current step. Two steps
of the route leave no file of their own and are not claimed: the brief is agreed in the dialog,
and the voice is optional.
"""
from __future__ import annotations

from pathlib import Path
from shlex import quote
from typing import Any

import yaml

from . import runsignal, scenarios
from .core.errors import VPError
from .core.io import read_json, read_yaml
from .core.paths import Job

SCENARIO = "G"
STEPS = ("intake", "montage_shots", "montage_describe", "montage_music", "beats", "montage_plan",
         "montage_render", "picture_check")
_READ_ERRORS = (OSError, ValueError, TypeError, AttributeError, RecursionError, yaml.YAMLError, VPError)


def _read(reader: Any, path: Path) -> dict:
    try:
        data = reader(path, None)
    except _READ_ERRORS:
        return {}
    return data if isinstance(data, dict) else {}


def _kind(root: Path) -> str:
    return str(_read(read_yaml, root / "request.yaml").get("kind") or "").strip().lower()


def is_montage(root: Path) -> bool:
    kind = _kind(Path(root))
    return kind == "montage" or (kind != "text" and runsignal.scenario_of(root) == SCENARIO)


def _last_clip(root: Path) -> Path | None:
    """The newest rendered montage clip."""
    found = []
    try:
        for folder in (root / "clips").iterdir():
            cut = folder / "cut.mp4"
            if cut.is_file() and _read(read_yaml, folder / "meta.yaml").get("source") == "montage":
                found.append((cut.stat().st_mtime, folder.name, folder))
    except OSError:
        pass
    return max(found)[2] if found else None


def _has_segments(plan: dict) -> bool:
    return isinstance(plan.get("segments"), list) and bool(plan["segments"])


def _where(root: Path) -> tuple[str, str, str, str | None]:
    """(step, state, what to do next, command)."""
    j = quote(str(root))
    shots = _read(read_json, root / "analysis" / "shots.json").get("shots")
    shots = [s for s in shots if isinstance(s, dict)] if isinstance(shots, list) else []
    plan = _read(read_json, root / "montage" / "plan.json")
    clip = _last_clip(root)

    # A clip or a plan proves the steps before it, whatever happened to their own files.
    if not _has_segments(plan) and clip is None:
        if not shots:
            if _kind(root) != "montage":
                return "intake", "new", "Agree the wish and write the montage request.", None
            return "montage_shots", "ready", "Find the shots in the clips.", f"vp shots detect {j} --json"
        if any(not s.get("description") for s in shots):
            return "montage_describe", "ready", "Describe the shots that have no description yet.", \
                f"vp shots list {j} --pending --json"
        return "montage_music", "ready", "Agree the music, then plan and render the montage.", None
    if clip is None or (_has_segments(plan) and plan != _read(read_json, clip / "plan.json")):
        return "montage_render", "ready", "Render the montage by the current plan.", f"vp montage render {j} --json"
    check = _read(read_yaml, clip / "cut.qa.yaml")
    if check.get("ok") is True:
        return "picture_check", "done", "The montage is rendered and checked.", None
    if check.get("ok") is False:
        return "picture_check", "failed", "The picture check found problems: fix them and render again.", None
    return "picture_check", "ready", "Check the picture of the rendered montage.", None


def of(job: Path) -> dict:
    from . import position

    step, state, message, command = _where(Job(job).root)
    action = "none" if state == "done" else "run" if command else "dialog"
    moment = position.Moment(None, state, action, message, command, step=step)
    return position._document(Job(job), moment, scenario_id=SCENARIO)


def phases(current: dict) -> list[dict]:
    from . import project_view

    if current["step"] not in STEPS:
        return []
    labels = scenarios.tree()["lib"]
    place = STEPS.index(current["step"])
    rows = [{"id": s, "label": dict(labels[s]["title"]),
             "status": "done" if n < place or project_view.finished(current) else "todo"}
            for n, s in enumerate(STEPS)]
    return project_view.with_status(rows, current)
