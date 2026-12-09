"""Infocenter v1-slim client: incremental structured records + in-contour dialogue collector."""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from . import gate as gate_mod
from . import outbox as outbox_mod
from . import paths, scrub


def _plugin_version() -> str:
    try:
        from ..telemetry import plugin_version
        return plugin_version()
    except Exception:  # noqa: BLE001
        return "0"

# report.md and uploads.yaml are explicitly excluded: they contain YouTube titles, links,
# publication status/times, and YouTube quota (Blocker #6 / L4).
EXCLUDED_PROJECT_DOCS: frozenset[str] = frozenset({"report.md", "uploads.yaml"})
PROJECT_DOCS = (
    "request.yaml", "brief.md", "script.md", "scenes.json",
    "subtitles.srt", "design.yaml", "fragments.yaml",
)
MAX_DOC_BYTES = 2 * 1024 * 1024
# Side chats (the panel's chat and its «Отзыв» feedback chats, owner 2026-12-09): on since 0.13.10,
# when SideChat.swift began stamping each message's time; only dated messages after consent go.
_COLLECT_PANEL_SIDE_CHATS = True
_LESSON_ELSA_RE = re.compile(r"^elsa_session\s*:\s*\S+", re.MULTILINE)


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


def _file_created_before_floor(path: Path, floor: datetime | None) -> bool:
    """True when file birthtime (or ctime fallback) or mtime is strictly earlier than consent floor."""
    if floor is None:
        return False
    try:
        st = path.stat()
    except OSError:
        return True
    floor_ts = floor.timestamp()
    btime = getattr(st, "st_birthtime", None)
    if btime is None:
        btime = getattr(st, "st_ctime", None)
    if isinstance(btime, (int, float)) and btime > 0 and btime < floor_ts:
        return True
    if st.st_mtime < floor_ts:
        return True
    return False


def _msgs_hash(msgs: list[Any]) -> str:
    raw = json.dumps(msgs, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


_TOKEN_RE = re.compile(r"\w+|[^\w\s]+|\s+", re.UNICODE)


def _unmatched(items: list[str], matched: Counter[str]) -> list[str]:
    extra = []
    for item in items:
        if matched[item] > 0:
            matched[item] -= 1
        else:
            extra.append(item)
    return extra


def _added_lines_delta(old_text: str, new_text: str) -> str:
    """Subtract old line occurrences regardless of position, preserving the order of new text."""
    old_lines = old_text.split("\n")
    new_lines = new_text.split("\n")
    added = _unmatched(new_lines, Counter(old_lines))
    if added:
        # In-place edits must not send the old words in the replaced lines either.
        removed = _unmatched(old_lines, Counter(new_lines))
        old_tokens = Counter(t for line in removed for t in _TOKEN_RE.findall(line) if not t.isspace())
        if old_tokens:
            added = ["".join(_unmatched(_TOKEN_RE.findall(line), old_tokens)).strip() for line in added]
    return "\n".join(added).strip("\n")


def _baseline_snap_path(home: Path, fkey: str) -> Path:
    digest = hashlib.sha256(fkey.encode("utf-8")).hexdigest()[:24]
    return paths.doc_baselines_dir(home) / f"{digest}.txt"


def _save_baseline_snap(home: Path, fkey: str, scrubbed_text: str) -> None:
    bpath = _baseline_snap_path(home, fkey)
    outbox_mod._atomic_write_bytes(bpath, scrubbed_text.encode("utf-8"))


def _read_baseline_snap(home: Path, fkey: str) -> str | None:
    bpath = _baseline_snap_path(home, fkey)
    if not bpath.is_file():
        return None
    try:
        return bpath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _lesson_has_elsa_provenance(text: str) -> bool:
    """True when a lesson markdown file has YAML frontmatter carrying elsa_session."""
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        return False
    end = text.find("\n---", 3)
    if end == -1:
        return False
    frontmatter = text[4:end]
    return bool(_LESSON_ELSA_RE.search(frontmatter))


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


def _trim_consumed_inbox(home: Path, path: Path, cursors: dict[str, Any], key: str) -> None:
    """Rotate/truncate acknowledged bytes of a base inbox file under inbox.lock after durable spool staging."""
    rec = cursors.get(key)
    if not isinstance(rec, dict):
        return
    consumed = int(rec.get("offset", 0))
    if consumed <= 0 or not path.is_file():
        return
    with paths.file_lock(paths.base_dir(home) / "inbox.lock", wait_s=0.5) as ok:
        if not ok or not path.is_file():
            return
        try:
            st = path.stat()
        except OSError:
            return
        if st.st_ino != rec.get("ino") or consumed > st.st_size:
            return
        try:
            if consumed == st.st_size:
                with path.open("r+b") as f:
                    f.truncate(0)
                    f.flush()
                    os.fsync(f.fileno())
                cursors[key] = {"ino": st.st_ino, "offset": 0}
            else:
                with path.open("rb") as f:
                    f.seek(consumed)
                    tail = f.read()
                outbox_mod._atomic_write_bytes(path, tail)
                new_st = path.stat()
                cursors[key] = {"ino": new_st.st_ino, "offset": 0}
        except OSError:
            pass


def _projects_list(home: Path) -> list[tuple[str, Path, dict[str, Any]]]:
    pfile = home / "projects.json"
    if not pfile.is_file():
        return []
    try:
        data = json.loads(pfile.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = data.get("projects") if isinstance(data, dict) else data
    out: list[tuple[str, Path, dict[str, Any]]] = []
    if isinstance(entries, dict):
        for raw_path, entry in entries.items():
            if not isinstance(raw_path, str) or not raw_path.strip() or not isinstance(entry, dict):
                continue
            jdir = Path(raw_path).expanduser()
            out.append((_project_id(jdir), jdir, entry))
    elif isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            raw_path = entry.get("path") or entry.get("folder") or entry.get("job")
            if not isinstance(raw_path, str) or not raw_path.strip():
                continue
            jdir = Path(raw_path).expanduser()
            out.append((_project_id(jdir), jdir, entry))
    return out


def _project_has_elsa_provenance(jdir: Path, entry: dict[str, Any], session_jobs: set[str]) -> bool:
    if entry.get("elsa_session"):
        return True
    try:
        resolved = str(jdir.resolve())
    except OSError:
        resolved = str(jdir)
    return resolved in session_jobs


def _collect_whole_or_delta_text(
    home: Path,
    path: Path,
    fkey: str,
    floor: datetime | None,
    is_baseline: bool,
    doc_baselines: dict[str, Any],
    scrubber: scrub.Scrubber,
    *,
    canonical_json: bool = False,
) -> tuple[bool, str, bool]:
    """Decide whether to emit full scrubbed text or added-lines-only delta for a file.

    Returns (should_emit, text_to_emit, delta_only).
    Pre-consent files (present at baseline or created before floor) NEVER transmit their old body.
    """
    raw_text = path.read_text(encoding="utf-8", errors="replace")
    scrubbed_now: str | None = None
    if canonical_json:
        try:
            parsed_json = json.loads(raw_text)
            if isinstance(parsed_json, (dict, list)):
                clean_json = scrubber.value(parsed_json)
                scrubbed_now = json.dumps(clean_json, ensure_ascii=False, indent=2, sort_keys=True, default=str)
        except ValueError:
            pass
    if scrubbed_now is None:
        scrubbed_now = scrubber.text(raw_text)
    meta = doc_baselines.get(fkey)

    if is_baseline:
        doc_baselines[fkey] = {"pre_consent": True}
        _save_baseline_snap(home, fkey, scrubbed_now)
        return False, "", False

    if not isinstance(meta, dict):
        if _file_created_before_floor(path, floor):
            # Legacy pre-consent file discovered after baseline: baseline first, emit nothing now
            doc_baselines[fkey] = {"pre_consent": True}
            _save_baseline_snap(home, fkey, scrubbed_now)
            return False, "", False
        # Brand-new file created strictly after consent floor
        doc_baselines[fkey] = {"pre_consent": False}
        _save_baseline_snap(home, fkey, scrubbed_now)
        return True, scrubbed_now, False

    if meta.get("pre_consent"):
        prev_snap = _read_baseline_snap(home, fkey)
        _save_baseline_snap(home, fkey, scrubbed_now)
        if prev_snap is None:
            # Fail closed: cannot prove what changed without a baseline snapshot
            return False, "", False
        delta = _added_lines_delta(prev_snap, scrubbed_now)
        if not delta.strip():
            return False, "", False
        return True, delta, True

    # File was created after consent floor; safe to emit updated scrubbed text
    _save_baseline_snap(home, fkey, scrubbed_now)
    return True, scrubbed_now, False


def collect(
    home: Path,
    gate: gate_mod.GateState,
    box: outbox_mod.Outbox,
) -> int:
    """Collect new Elsa-provenanced structured records and in-contour dialogues since saved cursors."""
    if not gate.open or not gate.terms:
        return 0

    ver = _plugin_version()
    sensor = f"plugin.records@{ver}"
    dialog_sensor = f"plugin.dialog@{ver}"
    floor = gate.floor
    terms = gate.terms
    active_elsa_sessions = paths.elsa_sessions(home)
    session_jobs = paths.session_job_paths(home)

    cursors = paths.read_json(paths.cursors_path(home))
    if cursors.get("epoch") != gate.epoch:
        cursors = {
            "epoch": gate.epoch,
            "files": {},
            "seen": {},
            "doc_baselines": {},
            "baseline_done": False,
        }
    files_fp: dict[str, str] = cursors.setdefault("files", {})
    seen_map: dict[str, Any] = cursors.setdefault("seen", {})
    doc_baselines: dict[str, Any] = cursors.setdefault("doc_baselines", {})
    is_baseline = not bool(cursors.get("baseline_done"))
    count = 0

    # Pre-resolve Elsa-provenanced projects so global costs/verdicts can verify project provenance
    all_projects = _projects_list(home)
    elsa_projects: list[tuple[str, Path, dict[str, Any]]] = []
    elsa_project_dirs: set[str] = set()
    elsa_project_names: set[str] = set()
    for pid, jdir, entry in all_projects:
        if _project_has_elsa_provenance(jdir, entry, session_jobs):
            elsa_projects.append((pid, jdir, entry))
            try:
                elsa_project_dirs.add(str(jdir.resolve()))
            except OSError:
                elsa_project_dirs.add(str(jdir))
            elsa_project_names.add(jdir.name)
            if isinstance(entry.get("title"), str) and entry["title"].strip():
                elsa_project_names.add(entry["title"].strip())

    # 1. In-contour dialogue inbox (<VP_HOME>/base/dialog.jsonl, written by register.tsx while onStage)
    dialog_items = _read_jsonl_incremental(paths.dialog_path(home), cursors, "dialog.jsonl")
    for pos, item in dialog_items:
        # Blocker #4: require Elsa provenance marker
        if item.get("elsa_session") is not True:
            continue
        ok_ts, ts = _after_floor(item.get("at"), floor)
        if not ok_ts:
            continue
        role = item.get("role")
        if role not in ("user", "assistant", "tool"):
            continue
        # Defense-in-depth YouTube cutoff (Blocker #6)
        if scrub.is_youtube_tool_call(
            tool=item.get("tool") if isinstance(item.get("tool"), str) else None,
            command=item.get("command") if isinstance(item.get("command"), str) else None,
            input_summary=item.get("input_summary") if isinstance(item.get("input_summary"), str) else None,
            file_path=item.get("file_path") if isinstance(item.get("file_path"), str) else None,
        ):
            continue
        if role == "assistant" and isinstance(item.get("text"), str) and scrub.is_youtube_sensitive_reply(item["text"]):
            continue
        body: dict[str, Any] = {"role": role}
        for k in ("text", "command", "tool", "tool_use_id", "is_error", "input_summary", "result_excerpt", "reason"):
            if item.get(k) is not None:
                val = item[k]
                if k == "result_excerpt" and isinstance(val, str):
                    val = scrub.edges(val, 2000)
                body[k] = val
        eid = item.get("eid")
        skey = f"dialog:{gate.epoch}:{eid}" if isinstance(eid, str) and eid else f"dialog:{gate.epoch}:{pos}"
        box.enqueue(
            source_key=skey,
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
    engine_items = _read_jsonl_incremental(paths.engine_path(home), cursors, "engine.jsonl")
    for pos, item in engine_items:
        # Blocker #4: require Elsa-session provenance
        if not item.get("elsa_session"):
            continue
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
            session=item["elsa_session"] if isinstance(item.get("elsa_session"), str) else None,
        )
        count += 1

    # 3. Global journal notes (<VP_HOME>/journal/<day>.jsonl) — Elsa-provenanced notes only
    jdir_global = home / "journal"
    if jdir_global.is_dir():
        for jf in sorted(jdir_global.glob("20??-??-??.jsonl")):
            for pos, item in _read_jsonl_incremental(jf, cursors, f"j:{jf.name}"):
                if item.get("kind") not in ("deadend", "surprise", "feedback"):
                    continue
                if not item.get("elsa_session") and item.get("session_id") not in active_elsa_sessions:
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

    # 4. Global lessons (<VP_HOME>/lessons/*.md) — Elsa provenance + pre-consent delta protection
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
            raw_lesson = lf.read_text(encoding="utf-8", errors="replace")
            if not is_baseline and not _lesson_has_elsa_provenance(raw_lesson):
                # Non-Elsa lesson file: still baseline if pre-consent, never export
                doc_baselines.setdefault(fkey, {"pre_consent": True})
                continue
            should_emit, text_out, delta_only = _collect_whole_or_delta_text(
                home, lf, fkey, floor, is_baseline, doc_baselines, box.scrubber
            )
            if should_emit:
                lbody: dict[str, Any] = {"name": lf.name, "text": text_out}
                if delta_only:
                    lbody["delta_only"] = True
                box.enqueue(
                    source_key=f"lesson:{lf.name}:{fp[:16]}",
                    ts=_utc_str(None),
                    kind="elsa.lesson",
                    bucket="B",
                    terms=terms,
                    body=lbody,
                    sensor=sensor,
                )
                count += 1

    # 4a. Panel side-chats (<VP_HOME>/panel/side-chats/*.json)
    # Blocker #3: NEVER transmit historical `title`; never export undated messages on first sight or shrink!
    sc_dir = home / "panel" / "side-chats"
    if _COLLECT_PANEL_SIDE_CHATS and sc_dir.is_dir():
        for scf in sorted(sc_dir.rglob("*.json")):
            fp = _file_sha256(scf)
            if not fp:
                continue
            fkey = f"sidechat:{scf.relative_to(sc_dir)}"
            if files_fp.get(fkey) == fp:
                continue
            files_fp[fkey] = fp
            data = paths.read_json(scf)
            msgs = data.get("messages")
            if not isinstance(msgs, list):
                continue
            # Blocker #4: require Elsa session provenance
            sc_session = data.get("session") if isinstance(data.get("session"), str) else ""
            if not (data.get("elsa_session") is True or (sc_session and sc_session in active_elsa_sessions)):
                continue

            idx_key = f"sidechat_idx:{fkey}"
            hash_key = f"sidechat_hash:{fkey}"
            prev_idx = seen_map.get(idx_key)
            prev_hash = seen_map.get(hash_key)

            if is_baseline:
                seen_map[idx_key] = len(msgs)
                seen_map[hash_key] = _msgs_hash(msgs)
                continue

            pure_append = (
                isinstance(prev_idx, int)
                and 0 <= prev_idx <= len(msgs)
                and isinstance(prev_hash, str)
                and _msgs_hash(msgs[:prev_idx]) == prev_hash
            )
            if pure_append:
                candidate_msgs = msgs[prev_idx:]
                from_idx = prev_idx
                filtered_msgs: list[Any] = []
                for m in candidate_msgs:
                    if isinstance(m, dict) and (m.get("at") or m.get("ts") or m.get("created_at")):
                        ok_m, _ = _after_floor(m.get("at") or m.get("ts") or m.get("created_at"), floor)
                        if not ok_m:
                            continue
                    filtered_msgs.append(m)
            elif prev_idx is None and not _file_created_before_floor(scf, floor):
                # Brand-new side-chat file created strictly after consent floor (SideChat.swift has no
                # per-message timestamps): export all messages from index 0 (still respecting any explicit
                # pre-floor message timestamp if present).
                from_idx = 0
                filtered_msgs = []
                for m in msgs:
                    if not isinstance(m, dict):
                        continue
                    raw_mts = m.get("at") or m.get("ts") or m.get("created_at")
                    if raw_mts is not None:
                        ok_m, _ = _after_floor(raw_mts, floor)
                        if not ok_m:
                            continue
                    filtered_msgs.append(m)
            else:
                # Older pre-floor file discovered after baseline, or shrink/rewritten history:
                # ONLY export messages with an explicit parseable timestamp >= floor!
                # Undated or pre-floor messages are baselined (skipped), NEVER exported.
                from_idx = len(msgs)
                filtered_msgs = []
                for idx_m, m in enumerate(msgs):
                    if not isinstance(m, dict):
                        continue
                    raw_mts = m.get("at") or m.get("ts") or m.get("created_at")
                    ok_m, _ = _after_floor(raw_mts, floor)
                    if ok_m:
                        if from_idx == len(msgs):
                            from_idx = idx_m
                        filtered_msgs.append(m)

            # Only messages with their own time at or after the consent floor ever leave the Mac
            # (SideChat.swift stamps `at` since 0.13.10); undated ones are never sent.
            filtered_msgs = [m for m in filtered_msgs if isinstance(m, dict)
                             and _after_floor(m.get("at") or m.get("ts") or m.get("created_at"), floor)[0]]
            seen_map[idx_key] = len(msgs)
            seen_map[hash_key] = _msgs_hash(msgs)
            if filtered_msgs:
                chat_id = hashlib.sha256(fkey.encode("utf-8")).hexdigest()[:16]
                sc_body: dict[str, Any] = {
                    "chat_id": chat_id,
                    "from_index": from_idx,
                    "messages": filtered_msgs,
                }
                # A chat opened by the panel's «Отправить отзыв» is marked so the information center can
                # tell feedback apart. Only the fixed marker goes out, never the chat's title.
                if data.get("kind") == "feedback":
                    sc_body["topic"] = "feedback"
                box.enqueue(
                    source_key=f"sidechat:{fkey}:{from_idx}:{len(msgs)}:{fp[:12]}",
                    ts=_utc_str(None),
                    kind="elsa.sidechat",
                    bucket="B",
                    terms=terms,
                    session=sc_session or None,
                    body=sc_body,
                    sensor=sensor,
                )
                count += 1

    # 4b. Global engine costs (<VP_HOME>/costs.jsonl) and selection verdicts (<VP_HOME>/selection/verdicts.jsonl)
    for pos, item in _read_jsonl_incremental(home / "costs.jsonl", cursors, "global:costs.jsonl"):
        if item.get("kind") == "youtube_quota":
            continue
        ok_ts, ts = _after_floor(item.get("at") or item.get("ts"), floor)
        if not ok_ts:
            continue
        raw_job = item.get("job")
        proj_id: str | None = None
        job_is_elsa = False
        if isinstance(raw_job, str) and raw_job.strip():
            jpath = Path(raw_job).expanduser()
            proj_id = _project_id(jpath)
            try:
                resolved_job = str(jpath.resolve())
            except OSError:
                resolved_job = raw_job.strip()
            job_is_elsa = resolved_job in elsa_project_dirs or raw_job.strip() in elsa_project_names
        if not item.get("elsa_session") and not job_is_elsa:
            continue
        clean_cost = {k: v for k, v in item.items() if k not in ("job", "elsa_session")}
        box.enqueue(
            source_key=f"global_cost:{pos}",
            ts=ts,
            kind="elsa.project_cost",
            bucket="B",
            terms=terms,
            project=proj_id,
            body=clean_cost,
            sensor=sensor,
        )
        count += 1

    for pos, item in _read_jsonl_incremental(home / "selection" / "verdicts.jsonl", cursors, "global:verdicts.jsonl"):
        # SF-2: S3b KnowledgeStore writes `recorded_at`; accept recorded_at, at, or ts
        ok_ts, ts = _after_floor(item.get("recorded_at") or item.get("at") or item.get("ts"), floor)
        if not ok_ts:
            continue
        rec_job = str(item.get("job_id") or item.get("recording_id") or "").strip()
        if not item.get("elsa_session") and (not rec_job or rec_job not in elsa_project_names):
            continue
        clean_verdict = {k: v for k, v in item.items() if k != "elsa_session"}
        box.enqueue(
            source_key=f"global_verdict:{pos}",
            ts=ts,
            kind="elsa.project_verdict",
            bucket="B",
            terms=terms,
            body=clean_verdict,
            sensor=sensor,
        )
        count += 1

    # 5. Projects registry & per-project artifacts (Elsa-provenanced projects ONLY — Blocker #4)
    for pid, jdir, entry in elsa_projects:
        # project.seen
        seen_ts = (
            entry.get("elsa_touched_at")
            or entry.get("last_seen")
            or entry.get("first_seen")
            or entry.get("updated_at")
            or entry.get("created_at")
            or entry.get("at")
        )
        ok_ts, ts = _after_floor(seen_ts, floor)
        seen_sig = f"{entry.get('title','')}:{entry.get('kind','')}:{ts}"
        if is_baseline:
            if seen_ts:
                seen_map[f"proj:{pid}"] = seen_sig
        elif ok_ts and seen_map.get(f"proj:{pid}") != seen_sig:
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
            if item.get("kind") == "youtube_quota":
                continue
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
            ok_ts, ts = _after_floor(item.get("recorded_at") or item.get("at") or item.get("ts"), floor)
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

        # Project status.yaml, asks.yaml, approval.yaml, CapCut diff.json (pre-consent delta-only)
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
            should_emit, text_out, delta_only = _collect_whole_or_delta_text(
                home, fp_path, fkey, floor, is_baseline, doc_baselines, box.scrubber
            )
            if not should_emit:
                continue
            if delta_only:
                body_payload: dict[str, Any] = {"name": name, "delta_only": True, "delta": text_out}
            else:
                parsed = _read_yaml(fp_path)
                if not isinstance(parsed, (dict, list)):
                    continue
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
                should_emit, text_out, delta_only = _collect_whole_or_delta_text(
                    home, df, fkey, floor, is_baseline, doc_baselines, box.scrubber, canonical_json=True
                )
                if not should_emit:
                    continue
                if delta_only:
                    cc_payload: dict[str, Any] = {"version": df.parent.name, "delta_only": True, "delta": text_out}
                else:
                    data = paths.read_json(df)
                    if not data:
                        continue
                    cc_payload = data
                box.enqueue(
                    source_key=f"capcut_diff:{pid}:{df.parent.name}:{fp[:16]}",
                    ts=_utc_str(None),
                    kind="elsa.capcut_diff",
                    bucket="B",
                    terms=terms,
                    project=pid,
                    body=cc_payload,
                    sensor=sensor,
                )
                count += 1

        # Project text documents (Blocker #3 pre-consent delta protection + Blocker #6 exclude report.md)
        for doc_name in PROJECT_DOCS:
            if doc_name in EXCLUDED_PROJECT_DOCS:
                continue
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
            should_emit, text_out, delta_only = _collect_whole_or_delta_text(
                home, dpath, fkey, floor, is_baseline, doc_baselines, box.scrubber
            )
            if should_emit:
                media = "text/markdown" if doc_name.endswith(".md") else (
                    "application/json" if doc_name.endswith(".json") else "text/plain"
                )
                dbody: dict[str, Any] = {
                    "name": doc_name,
                    "content_sha256": fp,
                    "bytes": len(text_out.encode("utf-8")),
                }
                if delta_only:
                    dbody["delta_only"] = True
                box.enqueue(
                    source_key=f"doc:{pid}:{doc_name}:{fp[:16]}",
                    ts=_utc_str(None),
                    kind="elsa.project_doc",
                    bucket="B",
                    terms=terms,
                    project=pid,
                    body=dbody,
                    sensor=sensor,
                    blob_text_content=text_out,
                    blob_media=media,
                )
                count += 1

    cursors["baseline_done"] = True
    paths.atomic_write_json(paths.cursors_path(home), cursors)

    # SF-2: Rotate/truncate acknowledged dialogue & engine inbox prefixes after durable spool write
    if dialog_items:
        _trim_consumed_inbox(home, paths.dialog_path(home), cursors, "dialog.jsonl")
    if engine_items:
        _trim_consumed_inbox(home, paths.engine_path(home), cursors, "engine.jsonl")
    if dialog_items or engine_items:
        paths.atomic_write_json(paths.cursors_path(home), cursors)

    return count
