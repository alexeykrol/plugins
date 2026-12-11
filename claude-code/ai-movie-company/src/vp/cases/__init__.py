"""Cases on rails: shipped packages `src/vp/cases/<package>/` (case.yaml + fixed tools).

Data only. A package is validated against a closed schema: an unknown or missing field is an
error. Contract: docs/knowledge/cases/CONTRACT.md (v1, 2026-12-10).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..core.errors import VPError

ROOT = Path(__file__).resolve().parent
CASE_FILE = "case.yaml"

TOP_FIELDS = ("id", "version", "channel", "title", "summary", "for", "result", "material",
              "modes", "steps", "changelog")
STEP_FIELDS = ("id", "n", "title", "who", "do", "rules", "out", "check", "gate")
MATERIAL_FIELDS = ("id", "ru", "en", "if_missing")
CHANGELOG_FIELDS = ("version", "date", "ru")
CHANNELS = ("beta", "stable")
MODES = ("manual", "auto", "batch")
WHO = ("engine", "tool", "elsa", "person")
GATES = ("none", "approve", "always")

_ID = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
_VERSION = re.compile(r"^\d+\.\d+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PLACEHOLDER = re.compile(r"<[a-z_]+>")
_UNSAFE = re.compile(r"[;&|`$<>\\]")      # after placeholders are removed: no shell syntax
_OUT = re.compile(r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*$")


class CaseError(VPError):
    """A case package or a case job file does not satisfy the contract."""

    def __init__(self, msg: str):
        super().__init__("data", msg)


def _fail(where: str, msg: str) -> None:
    raise CaseError(f"{where}: {msg}")


def _fields(obj: Any, fields: tuple[str, ...], where: str, *, optional: tuple[str, ...] = ()) -> None:
    if not isinstance(obj, dict):
        _fail(where, "must be a mapping")
    unknown = sorted(set(obj) - set(fields) - set(optional))
    if unknown:
        _fail(where, f"unknown field(s): {', '.join(map(str, unknown))}")
    missing = [f for f in fields if f not in obj]
    if missing:
        _fail(where, f"missing field(s): {', '.join(missing)}")


def _text(obj: Any, where: str, langs: tuple[str, ...] = ("ru", "en"),
          optional: tuple[str, ...] = ()) -> None:
    _fields(obj, langs, where, optional=optional)
    for key, value in obj.items():
        if not isinstance(value, str) or not value.strip():
            _fail(f"{where}.{key}", "must be a non-empty string")


def _str(value: Any, where: str, pattern: re.Pattern | None = None) -> None:
    if not isinstance(value, str) or not value.strip():
        _fail(where, "must be a non-empty string")
    if pattern is not None and not pattern.match(value):
        _fail(where, f"bad value {value!r}")


def _list(value: Any, where: str, *, empty: bool = True) -> list:
    if not isinstance(value, list):
        _fail(where, "must be a list")
    if not empty and not value:
        _fail(where, "must not be empty")
    return value


def tool_name_ok(name: str) -> bool:
    return bool(isinstance(name, str) and _ID.match(name))


def _command(cmd: Any, where: str) -> None:
    _str(cmd, where)
    if not cmd.startswith("vp "):
        _fail(where, "only `vp …` commands are allowed")
    if _UNSAFE.search(_PLACEHOLDER.sub("", cmd)):
        _fail(where, "shell syntax is not allowed in a command template")


def validate(data: Any, *, package: str | None = None) -> dict:
    """Return `data` when it is a valid case; raise CaseError otherwise."""
    where = f"case {package or '?'}"
    _fields(data, TOP_FIELDS, where)
    _str(data["id"], f"{where}.id", _ID)
    if package is not None and data["id"].replace("-", "_") != package:
        _fail(where, f"id {data['id']!r} does not match the package folder")
    _str(data["version"], f"{where}.version", _VERSION)
    if data["channel"] not in CHANNELS:
        _fail(f"{where}.channel", f"must be one of {', '.join(CHANNELS)}")
    for key in ("title", "summary", "for"):
        _text(data[key], f"{where}.{key}")
    for i, item in enumerate(_list(data["result"], f"{where}.result", empty=False)):
        _text(item, f"{where}.result[{i}]")
    seen: set[str] = set()
    for i, item in enumerate(_list(data["material"], f"{where}.material")):
        w = f"{where}.material[{i}]"
        _fields(item, MATERIAL_FIELDS, w)
        _str(item["id"], f"{w}.id", _ID)
        _str(item["ru"], f"{w}.ru")
        _str(item["en"], f"{w}.en")
        _text(item["if_missing"], f"{w}.if_missing")
        if item["id"] in seen:
            _fail(w, f"duplicate id {item['id']!r}")
        seen.add(item["id"])
    modes = _list(data["modes"], f"{where}.modes", empty=False)
    if any(m not in MODES for m in modes) or len(set(modes)) != len(modes):
        _fail(f"{where}.modes", f"must be distinct values of {', '.join(MODES)}")
    if data["channel"] == "beta" and modes != ["manual"]:
        _fail(f"{where}.modes", "a beta case runs in manual mode only")
    seen = set()
    for i, step in enumerate(_list(data["steps"], f"{where}.steps", empty=False)):
        w = f"{where}.steps[{i}]"
        _fields(step, STEP_FIELDS, w)
        _str(step["id"], f"{w}.id", _ID)
        if step["id"] in seen:
            _fail(w, f"duplicate step id {step['id']!r}")
        seen.add(step["id"])
        if step["n"] != i + 1 or isinstance(step["n"], bool):
            _fail(f"{w}.n", f"must be {i + 1} (steps are numbered in order)")
        _text(step["title"], f"{w}.title")
        if step["who"] not in WHO:
            _fail(f"{w}.who", f"must be one of {', '.join(WHO)}")
        for j, cmd in enumerate(_list(step["do"], f"{w}.do")):
            _command(cmd, f"{w}.do[{j}]")
        for j, rule in enumerate(_list(step["rules"], f"{w}.rules")):
            _text(rule, f"{w}.rules[{j}]", ("ru",), optional=("en",))
        for j, out in enumerate(_list(step["out"], f"{w}.out")):
            _str(out, f"{w}.out[{j}]", _OUT)
            if ".." in out.split("/"):
                _fail(f"{w}.out[{j}]", "must stay inside the job folder")
        if step["check"] is not None and not tool_name_ok(step["check"]):
            _fail(f"{w}.check", "must be a tool name or null")
        if step["gate"] not in GATES:
            _fail(f"{w}.gate", f"must be one of {', '.join(GATES)}")
    for i, entry in enumerate(_list(data["changelog"], f"{where}.changelog", empty=False)):
        w = f"{where}.changelog[{i}]"
        _fields(entry, CHANGELOG_FIELDS, w)
        _str(entry["version"], f"{w}.version", _VERSION)
        _str(entry["date"], f"{w}.date", _DATE)
        _str(entry["ru"], f"{w}.ru")
    if data["changelog"][-1]["version"] != data["version"]:
        _fail(f"{where}.changelog", "the last entry must describe the current version")
    return data


def _read(path: Path, package: str) -> dict:
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise CaseError(f"case {package}: cannot read {CASE_FILE}: {type(exc).__name__}") from exc
    return validate(data, package=package)


def package_dirs(root: Path | None = None) -> list[Path]:
    root = ROOT if root is None else root
    return sorted(p for p in root.iterdir()
                  if p.is_dir() and not p.name.startswith(("_", ".")) and (p / CASE_FILE).is_file())


def packages(root: Path | None = None) -> list[dict]:
    """Every shipped case, validated, in folder order."""
    return [_read(p / CASE_FILE, p.name) for p in package_dirs(root)]


def package_dir(case_id: str, root: Path | None = None) -> Path:
    if not tool_name_ok(case_id):
        raise CaseError(f"unknown case: {case_id}")
    path = (ROOT if root is None else root) / case_id.replace("-", "_")
    if not (path / CASE_FILE).is_file():
        raise CaseError(f"unknown case: {case_id}")
    return path


def load(case_id: str, root: Path | None = None) -> dict:
    path = package_dir(case_id, root)
    return _read(path / CASE_FILE, path.name)


def tools(case_id: str, root: Path | None = None) -> list[str]:
    """Names of the fixed tools shipped with a case (`tools/<name>.py`, helpers `_*.py` excluded)."""
    folder = package_dir(case_id, root) / "tools"
    if not folder.is_dir():
        return []
    return sorted(p.stem for p in folder.glob("*.py")
                  if p.is_file() and not p.is_symlink() and tool_name_ok(p.stem))


def tool_path(case_id: str, name: str, root: Path | None = None) -> Path:
    """The script of a tool of this case; CaseError for any name the package does not ship."""
    if not tool_name_ok(name) or name not in tools(case_id, root):
        raise CaseError(f"case {case_id} has no tool {name!r}")
    return package_dir(case_id, root) / "tools" / f"{name}.py"


def summary(case: dict) -> dict:
    """The row of `vp case list --json` for a case on rails."""
    return {"id": case["id"], "rails": True, "version": case["version"], "channel": case["channel"],
            "title": case["title"], "summary": case["summary"], "for": case["for"],
            "result": case["result"], "modes": case["modes"], "steps": len(case["steps"])}


def step_of(case: dict, step_id: str) -> dict | None:
    return next((s for s in case["steps"] if s["id"] == step_id), None)
