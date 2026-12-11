"""A job on a case: `<job>/case.json` — which case, which step, what is done, the job's own journal.

`{id, version, mode, started_at, step, done, pass, finished_at, journal: {steps, corrections}}`.
`step` is the id of the current step, `null` once the last step is closed.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import CaseError, load, step_of
from ..core.io import write_json

CASE_JSON = "case.json"


def path(job_root: Path) -> Path:
    return Path(job_root) / CASE_JSON


def read(job_root: Path) -> dict | None:
    """The job's case state, None when the job is not on a case; CaseError when it is broken."""
    p = path(job_root)
    if p.is_symlink():
        raise CaseError(f"{CASE_JSON} must not be a symlink")
    if not p.is_file():
        return None
    try:
        state = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CaseError(f"cannot read {CASE_JSON}: {type(exc).__name__}") from exc
    if not isinstance(state, dict) or not isinstance(state.get("id"), str) \
            or not isinstance(state.get("done"), list):
        raise CaseError(f"invalid {CASE_JSON}")
    state.setdefault("journal", {"steps": [], "corrections": []})
    return state


def write(job_root: Path, state: dict) -> None:
    write_json(path(job_root), state)


def position(job_root: Path) -> dict | None:
    """The case block of a job's position: case title, step n/total, step title, and whether the
    step waits for the person. None when the job is not on a case or its state cannot be read."""
    try:
        state = read(job_root)
        if state is None:
            return None
        case = load(state["id"])
    except CaseError:
        return None
    total = len(case["steps"])
    step = step_of(case, state["step"]) if state.get("step") else None
    if state.get("step") and step is None:
        return None
    return {
        "id": case["id"], "title": case["title"], "version": state.get("version"),
        "channel": case["channel"], "mode": state.get("mode"),
        "n": step["n"] if step else total, "total": total,
        "step": step["id"] if step else None,
        "step_title": step["title"] if step else None,
        "finished": step is None,
        "waiting_for_person": bool(step and (step["gate"] != "none" or step["who"] == "person")),
    }


def describe(block: dict) -> str:
    """One line of the terminal status display."""
    title = block["title"]["en"]
    if block["finished"]:
        return f"case: {title} v{block['version']} — all {block['total']} steps done"
    line = f"case: {title} v{block['version']} — step {block['n']}/{block['total']} {block['step_title']['en']}"
    return line + (" (waiting for the person)" if block["waiting_for_person"] else "")
