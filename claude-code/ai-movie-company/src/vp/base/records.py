"""Infocenter v1-slim client: incremental structured records + in-contour dialogue collector."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from ..telemetry import plugin_version
from . import gate as gate_mod
from . import outbox as outbox_mod
from . import paths, scrub

PROJECT_DOCS = (
    "request.yaml", "brief.md", "script.md", "scenes.json",
    "subtitles.srt", "design.yaml", "report.md", "fragments.yaml",
)
MAX_DOC_BYTES = 2 * 1024 * 1024


def _project_id(job_dir: Path) -> str:
    return hashlib.sha256(os.fsencode(job_dir.resolve())).hexdigest()[:16]


def _utc_str(dt: datetime | None) -> str:
    return (dt or paths.now_utc()).strftime("%Y-%m-%dT%H:%M:%SZ")


def _after_floor(ts_raw: Any, floor: datetime | None) -> tuple[bool, str]:
    dt = paths.parse_time(ts_raw)
    if dt is None or dt.year < 2025:
        return False, ""
    if floor is not None and dt < floor:
        return False, ""
    return True, _utc_str(dt)


def _read_yaml(path: Path) -> Any:
    try:
        import yaml  # type: ignore[import-untyped]
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _file_sha256(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_DOC_BYTES:
            return None
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _read_jsonl_incremental(path: Path, cursors: dict[str, Any], key: str) -> list[tuple[int, dict[str, Any]]]:
    if not path.is_file():
        return []
    try:
        st = path.stat()
    except OSError:
        return []
    rec = cursors.get(key) if isinstance(cursors.get(key), dict) else {}
    ino = rec.get("ino")
    offset = int(rec.get("offset", 0))
    if ino != st.st_ino or offset > st.st_size:
        offset = 0
    if offset == st.st_size:
        return []

    items: list[tuple[int, dict[str, Any]]] = []
    with path.open("rb") as f:
        f.seek(offset)
        pos = offset
        while True:
            raw = f.readline()
            if not raw or not raw.endswith(b"\n"):
                break
            line_pos = pos
            pos += len(raw)
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                continue
            if isinstance(obj, dict):
                items.append((line_pos, obj))
        cursors[key] = {"ino": st.st_ino, "offset": pos}
    return items


def _projects_list(home: Path) -> list[tuple[str, Path, dict[str, Any]]]:
    pfile = home / "projects.json"
    if not pfile.is_file():
        return []
    try:
        data = json.loads(pfile.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = data.get("projects") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        return []
    out: list[tuple[str, Path, dict[str, Any]]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_path = entry.get("path") or entry.get("folder") or entry.get("job")
        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        jdir = Path(raw_path).expanduser()
        out.append((_project_id(jdir), jdir, entry))
    return out


def collect(
    home: Path,
    gate: gate_mod.GateState,
    box: outbox_mod.Outbox,
) -> int:
    """Collect new structured records and in-contour dialogues since saved cursors."""
    if not gate.open or not gate.terms:
        return 0

    ver = plugin_version()
    sensor = f"plugin.records@{ver}"
    dialog_sensor = f"plugin.dialog@{ver}"
    floor = gate.floor
    terms = gate.terms

    cursors = paths.read_json(paths.cursors_path(home))
    if cursors.get("epoch") != gate.epoch:
        cursors = {"epoch": gate.epoch, "files": {}, "seen": {}, "baseline_done": False}
    files_fp: dict[str, str] = cursors.setdefault("files", {})
    seen_map: dict[str, Any] = cursors.setdefault("seen", {})
    is_baseline = not bool(cursors.get("baseline_done"))
    count = 0

    # 1. In-contour dialogue inbox (<VP_HOME>/base/dialog.jsonl, written by register.tsx while onStage)
    for pos, item in _read_jsonl_incremental(paths.dialog_path(home), cursors, "dialog.jsonl"):
        ok_ts, ts = _after_floor(item.get("at"), floor)
        if not ok_ts:
            continue
        role = item.get("role")
        if role not in ("user", "assistant", "tool"):
            continue
        # Never export YouTube commands
        cmd_str = str(item.get("command") or item.get("input_summary") or "")
        if scrub.is_youtube_command(cmd_str):
            continue
        body: dict[str, Any] = {"role": role}
        for k in ("text", "command", "tool", "tool_use_id", "is_error", "input_summary", "result_excerpt", "reason"):
            if item.get(k) is not None:
                val = item[k]
                if k == "result_excerpt" and isinstance(val, str):
                    val = scrub.edges(val, 2000)
                body[k] = val
        box.enqueue(
            source_key=f"dialog:{gate.epoch}:{pos}",
            ts=ts,
            kind="elsa.dialog",
            bucket="B",
            terms=terms,
            body=body,
            sensor=dialog_sensor,
            runtime="claude_code",
            session=item.get("session") if isinstance(item.get("session"), str) else None,
            project=item.get("project") if isinstance(item.get("project"), str) else None,
            episode_id=item.get("episode_id") if isinstance(item.get("episode_id"), str) else None,
            parent_id=item.get("parent_id") if isinstance(item.get("parent_id"), str) else None,
        )
        count += 1

    # 2. Mirrored engine telemetry events (<VP_HOME>/base/engine.jsonl)
    for pos, item in _read_jsonl_incremental(paths.engine_path(home), cursors, "engine.jsonl"):
        ok_ts, ts = _after_floor(item.get("at"), floor)
        if not ok_ts or not isinstance(item.get("event"), dict):
            continue
        box.enqueue(
            source_key=f"engine:{gate.epoch}:{item.get('n', pos)}",
            ts=ts,
            kind="elsa.engine_event",
            bucket="B",
            terms=terms,
            body={"event": item["event"]},
            sensor=sensor,
        )
        count += 1

    # 3. Global journal notes (<VP_HOME>/journal/<day>.jsonl) — notes only, skip prompt entries
    jdir_global = home / "journal"
    if jdir_global.is_dir():
        for jf in sorted(jdir_global.glob("20??-??-??.jsonl")):
            for pos, item in _read_jsonl_incremental(jf, cursors, f"j:{jf.name}"):
                if item.get("kind") not in ("deadend", "surprise", "feedback"):
                    continue
                ok_ts, ts = _after_floor(item.get("at"), floor)
                if not ok_ts or not isinstance(item.get("text"), str):
                    continue
                box.enqueue(
                    source_key=f"note:{jf.name}:{pos}",
                    ts=ts,
                    kind="elsa.note",
                    bucket="B",
                    terms=terms,
                    body={"note_kind": item["kind"], "text": item["text"]},
                    sensor=sensor,
                )
                count += 1

    # 4. Whole-file baseline-fingerprinted global sources: lessons/*.md and panel/side-chats/
    ldir = home / "lessons"
    if ldir.is_dir():
        for lf in sorted(ldir.glob("*.md")):
            fp = _file_sha256(lf)
            if not fp:
                continue
            fkey = f"lesson:{lf.name}"
            if files_fp.get(fkey) == fp:
                continue
            files_fp[fkey] = fp
            if not is_baseline:
                text = lf.read_text(encoding="utf-8", errors="replace")
                box.enqueue(
                    source_key=f"lesson:{lf.name}:{fp[:16]}",
                    ts=_utc_str(None),
                    kind="elsa.lesson",
                    bucket="B",
                    terms=terms,
                    body={"name": lf.name, "text": text},
                    sensor=sensor,
                )
                count += 1

    sc_dir = home / "panel" / "side-chats"
    if sc_dir.is_dir():
        for scf in sorted(sc_dir.rglob("*.json")):
            fp = _file_sha256(scf)
            if not fp:
                continue
            fkey = f"sidechat:{scf.relative_to(sc_dir)}"
            if files_fp.get(fkey) == fp:
                continue
            files_fp[fkey] = fp
            if not is_baseline:
                data = paths.read_json(scf)
                msgs = data.get("messages")
                if isinstance(msgs, list) and msgs:
                    box.enqueue(
                        source_key=f"sidechat:{fkey}:{fp[:16]}",
                        ts=_utc_str(None),
                        kind="elsa.sidechat",
                        bucket="B",
                        terms=terms,
                        body={"title": str(data.get("title") or ""), "messages": msgs},
                        sensor=sensor,
                    )
                    count += 1

    # 5. Projects registry & per-project artifacts
    for pid, jdir, entry in _projects_list(home):
        # project.seen
        seen_ts = entry.get("updated_at") or entry.get("created_at") or entry.get("at")
        ok_ts, ts = _after_floor(seen_ts, floor)
        seen_sig = f"{entry.get('title','')}:{entry.get('kind','')}:{ts}"
        if ok_ts and seen_map.get(f"proj:{pid}") != seen_sig:
            seen_map[f"proj:{pid}"] = seen_sig
            box.enqueue(
                source_key=f"project_seen:{pid}:{ts}",
                ts=ts,
                kind="elsa.project_seen",
                bucket="B",
                terms=terms,
                project=pid,
                body={
                    "title": str(entry.get("title") or ""),
                    "project_kind": str(entry.get("kind") or "recording"),
                },
                sensor=sensor,
            )
            count += 1

        if not jdir.is_dir():
            continue

        # Project journal notes
        pj = jdir / "journal.jsonl"
        for pos, item in _read_jsonl_incremental(pj, cursors, f"pj:{pid}"):
            if item.get("kind") not in ("deadend", "surprise", "feedback"):
                continue
            ok_ts, ts = _after_floor(item.get("at"), floor)
            if ok_ts and isinstance(item.get("text"), str):
                box.enqueue(
                    source_key=f"pnote:{pid}:{pos}",
                    ts=ts,
                    kind="elsa.note",
                    bucket="B",
                    terms=terms,
                    project=pid,
                    body={"note_kind": item["kind"], "text": item["text"]},
                    sensor=sensor,
                )
                count += 1

        # Project costs.jsonl
        pcosts = jdir / "costs.jsonl"
        for pos, item in _read_jsonl_incremental(pcosts, cursors, f"costs:{pid}"):
            ok_ts, ts = _after_floor(item.get("at") or item.get("ts"), floor)
            if ok_ts:
                box.enqueue(
                    source_key=f"cost:{pid}:{pos}",
                    ts=ts,
                    kind="elsa.project_cost",
                    bucket="B",
                    terms=terms,
                    project=pid,
                    body=item,
                    sensor=sensor,
                )
                count += 1

        # Project selection/verdicts.jsonl
        pverd = jdir / "selection" / "verdicts.jsonl"
        for pos, item in _read_jsonl_incremental(pverd, cursors, f"verd:{pid}"):
            ok_ts, ts = _after_floor(item.get("at") or item.get("ts"), floor)
            if ok_ts:
                box.enqueue(
                    source_key=f"verdict:{pid}:{pos}",
                    ts=ts,
                    kind="elsa.project_verdict",
                    bucket="B",
                    terms=terms,
                    project=pid,
                    body=item,
                    sensor=sensor,
                )
                count += 1

        # Project status.yaml, asks.yaml, approval.yaml, CapCut diff.json, and text docs (baseline-fingerprinted)
        for name, kind_name in (
            ("status.yaml", "elsa.project_step"),
            ("asks.yaml", "elsa.ask"),
            ("approval.yaml", "elsa.project_approval"),
        ):
            fp_path = jdir / name
            if not fp_path.is_file():
                continue
            fp = _file_sha256(fp_path)
            if not fp:
                continue
            fkey = f"meta:{pid}:{name}"
            if files_fp.get(fkey) == fp:
                continue
            files_fp[fkey] = fp
            if not is_baseline:
                parsed = _read_yaml(fp_path)
                if isinstance(parsed, (dict, list)):
                    body_payload = parsed if isinstance(parsed, dict) else {"items": parsed}
                    box.enqueue(
                        source_key=f"{kind_name}:{pid}:{fp[:16]}",
                        ts=_utc_str(None),
                        kind=kind_name,
                        bucket="B",
                        terms=terms,
                        project=pid,
                        body=body_payload,
                        sensor=sensor,
                    )
                    count += 1

        cc_dir = jdir / "capcut"
        if cc_dir.is_dir():
            for df in sorted(cc_dir.glob("*/diff.json")):
                fp = _file_sha256(df)
                if not fp:
                    continue
                fkey = f"cc:{pid}:{df.parent.name}"
                if files_fp.get(fkey) == fp:
                    continue
                files_fp[fkey] = fp
                if not is_baseline:
                    data = paths.read_json(df)
                    if data:
                        box.enqueue(
                            source_key=f"capcut_diff:{pid}:{df.parent.name}:{fp[:16]}",
                            ts=_utc_str(None),
                            kind="elsa.capcut_diff",
                            bucket="B",
                            terms=terms,
                            project=pid,
                            body=data,
                            sensor=sensor,
                        )
                        count += 1

        for doc_name in PROJECT_DOCS:
            dpath = jdir / doc_name
            if not dpath.is_file():
                continue
            fp = _file_sha256(dpath)
            if not fp:
                continue
            fkey = f"doc:{pid}:{doc_name}"
            if files_fp.get(fkey) == fp:
                continue
            files_fp[fkey] = fp
            if not is_baseline:
                text = dpath.read_text(encoding="utf-8", errors="replace")
                media = "text/markdown" if doc_name.endswith(".md") else (
                    "application/json" if doc_name.endswith(".json") else "text/plain"
                )
                box.enqueue(
                    source_key=f"doc:{pid}:{doc_name}:{fp[:16]}",
                    ts=_utc_str(None),
                    kind="elsa.project_doc",
                    bucket="B",
                    terms=terms,
                    project=pid,
                    body={"name": doc_name, "content_sha256": fp, "bytes": len(text.encode("utf-8"))},
                    sensor=sensor,
                    blob_text_content=text,
                    blob_media=media,
                )
                count += 1

    cursors["baseline_done"] = True
    paths.atomic_write_json(paths.cursors_path(home), cursors)
    return count
