"""Plan and upload externally produced private video sets."""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

from yaml import YAMLError

from .adapters.publisher import (fake_video_url, make_vp_key, quota_cost, thumbnail_mimetype,
                                 vp_tag, youtube_video_url)
from .adapters.youtube import QuotaExceeded
from .core import runner
from .core.config import PUBLISHERS
from .core.errors import ConsentRequired, EXIT_CONSENT_REQUIRED, VPError, WaitingQuota
from .core.io import now_iso, read_yaml, sha256_file, write_yaml
from .core.lock import job_lock
from .core.paths import Job
from .steps import _limits, _quota, s8_upload as s8
from .steps._package import final_snippet

JOURNAL = "uploads-set.yaml"


class Journal:
    """Independent entries per publisher, keyed by manifest ID. Fail closed on bad state."""

    def __init__(self, job: Job, publisher: str):
        self.path = job.root / JOURNAL
        if self.path.is_symlink():
            raise VPError("data", f"{JOURNAL} must not be a symlink")
        self.data = read_yaml(self.path, default={"version": 1, "publishers": {}})
        if (not isinstance(self.data, dict) or self.data.get("version") != 1
                or not isinstance(self.data.get("publishers"), dict)):
            raise VPError("data", f"invalid {JOURNAL}")
        bucket = self.data["publishers"].setdefault(publisher, {"items": {}})
        if not isinstance(bucket, dict) or not isinstance(bucket.get("items"), dict):
            raise VPError("data", f"invalid {JOURNAL} publisher entries")
        self.bucket = bucket
        self.items = bucket["items"]
        for entry in self.items.values():
            if (not isinstance(entry, dict) or entry.get("state") not in
                    ("intent", "uploading", "uncertain", "uploaded")
                    or not isinstance(entry.get("vp_key"), str)
                    or not isinstance(entry.get("render_sha"), str)
                    or not isinstance(entry.get("history"), list)
                    or (entry["state"] == "uploaded" and not entry.get("video_id"))):
                raise VPError("data", f"invalid {JOURNAL} upload entry")

    def save(self, item, entry, *, state_note=None):
        old = self.items.get(item) or {}
        history = list(old.get("history") or [])
        if old.get("state") != entry["state"] or state_note:
            rec = {"state": entry["state"], "at": now_iso()}
            if state_note:
                rec["note"] = state_note
            history.append(rec)
        entry["history"] = history
        self.items[item] = dict(entry)
        write_yaml(self.path, self.data)

    def finish(self, report):
        self.bucket["last_run"] = {"at": now_iso(), **report}
        write_yaml(self.path, self.data)

    def check_channel(self, ctx):
        channel = s8._check_channel(ctx)
        prior = self.bucket.get("channel")
        if prior and prior != channel:
            raise VPError("auth", "upload-set journal belongs to another channel")
        if not prior and self.items:
            raise VPError("data", "upload-set journal entries have no channel")
        self.bucket["channel"] = channel


def _safe_file(root: Path, value: Any) -> Path:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise VPError("data", "expected a non-empty relative file path")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise VPError("data", "absolute paths and '..' are not allowed")
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise VPError("data", "symlink escapes the job folder")
    if not target.is_file():
        raise VPError("data", f"file not found: {value}")
    return target


def _valid_text(value):
    return isinstance(value, str) and bool(value.strip()) and not _limits.has_forbidden(value)


def _manifest(job: Job, path: Path, publisher: str):
    errors = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], {}, ["cannot read manifest as UTF-8 JSON"]
    if not isinstance(data, dict) or not isinstance(data.get("videos"), list) or not data["videos"]:
        return [], {}, ["manifest must contain a non-empty videos list"]
    series, hot_id, placeholder = (data.get(k) for k in ("series", "hot_playlist_id", "link_placeholder"))
    if not _valid_text(series) or len(series) > _limits.TITLE_MAX:
        errors.append("series must be a valid playlist title")
    if hot_id is not None and (not isinstance(hot_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", hot_id)):
        errors.append("hot_playlist_id must be a playlist ID")
    if not isinstance(placeholder, str) or not placeholder.strip():
        errors.append("link_placeholder must be non-empty text")
        placeholder = ""
    rows, ids = [], set()
    link = fake_video_url("FV000000001") if publisher == "fake" else youtube_video_url("x" * 11)
    for n, raw in enumerate(data["videos"], 1):
        if not isinstance(raw, dict):
            errors.append(f"video #{n}: expected an object")
            continue
        row = dict(raw)
        item = raw.get("id")
        label = f"video #{n}"
        if not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", item):
            errors.append(f"{label}: invalid id")
        else:
            label = item
            if item in ids:
                errors.append(f"{label}: duplicate id")
            ids.add(item)
        def problem(message):
            errors.append(f"{label}: {message}")

        for flag in ("paid_promotion", "made_for_kids"):
            if raw.get(flag) is not False:
                problem(f"{flag} must be false (other values are not supported)")
        if type(raw.get("contains_synthetic_media")) is not bool:
            problem("contains_synthetic_media must be true or false")
        if raw.get("privacy") != "private":
            problem("privacy must be private")
        category, language = raw.get("category_id"), raw.get("language")
        if not isinstance(category, str) or not re.fullmatch(r"[0-9]+", category):
            problem("category_id must be a numeric string")
        if not isinstance(language, str) or not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]+)*", language):
            problem("language must be a language code")
        playlists = raw.get("playlists")
        if not isinstance(playlists, list) or any(
                not _valid_text(p) or len(p) > _limits.TITLE_MAX for p in playlists):
            problem("playlists must be a list of playlist titles")
            row["playlists"] = []
        else:
            row["playlists"] = list(dict.fromkeys(playlists))

        description = raw.get("description")
        needs_link = isinstance(description, str) and bool(placeholder) and placeholder in description
        row["needs_link"] = needs_link
        if item == "full" and needs_link:
            problem("full cannot contain its own link placeholder")
        replaced = description.replace(placeholder, link) if needs_link else description
        tags = raw.get("tags")
        violations = (_limits.title_violations(raw.get("title")) +
                      _limits.description_violations(replaced) + _limits.tags_violations(tags))
        if not violations:
            violations = _limits.tags_violations(
                [t for t in tags if not t.startswith("vp-")] + [vp_tag("0" * 64)])
        if violations:
            problem(", ".join(violations))
        if isinstance(replaced, str):
            try:
                if len(replaced.encode("utf-8")) > _limits.DESCRIPTION_MAX:
                    problem("description exceeds 5000 UTF-8 bytes")
            except UnicodeEncodeError:
                problem("description is not valid UTF-8 text")
        for field in ("file", "thumbnail", "captions"):
            if field != "file" and field not in raw:
                continue
            try:
                target = _safe_file(job.root, raw.get(field))
                if field == "thumbnail":
                    if target.stat().st_size >= 2 * 1024 * 1024:
                        raise VPError("data", "thumbnail must be under 2 MB")
                    thumbnail_mimetype(target)
                row["_" + field] = target
            except (OSError, RuntimeError, VPError) as exc:
                problem(f"{field}: {exc}")
        rows.append(row)
    if "full" not in ids and any(r["needs_link"] for r in rows):
        errors.append("link_placeholder requires a video with id full")
    # With hot_playlist_id, the one playlist name besides the series is that existing playlist.
    others = sorted({name for row in rows for name in row["playlists"]} - {series})
    if hot_id is not None and len(others) > 1:
        errors.append("with hot_playlist_id only one playlist besides the series is allowed")
    by_id = {others[0]: hot_id} if hot_id is not None and len(others) == 1 else {}
    return sorted(rows, key=lambda row: row.get("id") != "full"), {
        "series": series, "by_id": by_id, "placeholder": placeholder}, errors


def _estimate(rows, entries, settings, config):
    polls = max(1, int((config.get("upload") or {}).get("processing_polls", 40)))
    units = inserts = 0
    titles = set()
    for row in rows:
        item = row.get("id")
        entry = entries.get(item, {}) if isinstance(item, str) else {}
        state = entry.get("state")
        if state == "uncertain":
            continue
        if not state or state == "intent":
            inserts += 1
        units += 1  # first status read, never a processing wait for a bare video
        if entry.get("published"):
            continue
        if state in ("uploading", "uploaded"):
            units += quota_cost("update_snippet") + quota_cost("set_synthetic_media")
        if row.get("captions") or row.get("thumbnail"):
            units += polls - 1
        if row.get("captions"):
            units += quota_cost("set_captions")
        if row.get("thumbnail"):
            units += quota_cost("set_thumbnail")
        units += len(row["playlists"]) * quota_cost("add_to_playlist")
        titles.update(set(row["playlists"]) - set(settings.get("by_id") or {}))
    if units:
        units += quota_cost("channel_id")
    units += len(titles) * (quota_cost("ensure_playlist") + max(0, int((config.get("youtube") or {}).get(
        "playlist_scan_pages") or 10) - 1))
    return {"upload_calls": inserts, "general_units": units}


def _emit(report, as_json):
    if as_json:
        print(json.dumps(report, ensure_ascii=False))
        return
    print(f"{report['mode'].upper()} publisher: {report['publisher']}" +
          (" (rehearsal)" if report["publisher"] == "fake" else ""))
    for row in report.get("videos", []):
        if report["mode"] == "plan":
            print(f"{row['id']}: {row['title']} | {row['file']} | "
                  f"playlists {row['playlists']} | thumbnail {row['thumbnail'] or '-'} | "
                  f"captions {row['captions'] or '-'} | substitute link {row['substitute_link']} | "
                  f"{row['state']}")
        else:
            print(f"{row['id']}: {row['state']} {row.get('url') or ''} {row.get('error') or ''}".rstrip())
    if "quota" in report:
        q = report["quota"]
        print(f"Estimated quota: {q['upload_calls']} uploads, ~{q['general_units']} general units")
    if "counts" in report:
        print(" ".join(f"{key}={val}" for key, val in report["counts"].items()))
    for error in report.get("errors", []):
        print(f"ERROR {error}")


def _plan(rows, journal, settings, config, errors, publisher):
    out = []
    for row in rows:
        item = row.get("id")
        entry = journal.items.get(item, {}) if isinstance(item, str) else {}
        out.append({k: row.get(k) for k in ("id", "title", "file", "playlists", "thumbnail", "captions")} |
                   {"state": {"uploaded": "already uploaded"}.get(entry.get("state"),
                                                                entry.get("state", "new")),
                    "substitute_link": row["needs_link"]})
    return {"mode": "plan", "publisher": publisher, "videos": out, "errors": errors,
            "quota": _estimate(rows, journal.items, settings, config)}


def _verify(job, row):
    target = _safe_file(job.root, row["file"])
    if target != row["_file"]:
        raise VPError("data", f"{row['id']}: video path changed during preparation")
    s8.verify_upload_file(row["id"], target, row["_sha"])


def _apply(ctx, journal, row, entry, snippet, settings, playlist_cache):
    pub = ctx.publisher
    vid, item = entry["video_id"], row["id"]
    # Observe even previously frozen entries, and never mutate if the current status is unknown.
    video = ctx.retry(lambda: pub.get_video(vid))
    if not video:
        raise VPError("data", f"{item}: video {vid} not found on the platform")
    if s8.observe_publication(ctx, item, entry, video, save=journal.save):
        return "frozen"

    current = video.get("snippet") or {}
    # Compare each desired field against the last applied manifest, so a change to the
    # title does not overwrite an unrelated edit from Studio.
    prior = entry.get("snippet_applied") or entry.get("insert_snippet") or {}
    fields = {k: v for k, v in snippet.items() if prior.get(k) != v and current.get(k) != v}
    if fields:
        ctx.retry(lambda: pub.update_snippet(vid, fields))
    if prior != snippet:
        entry["snippet_applied"] = snippet
        journal.save(item, entry)

    synthetic = row["contains_synthetic_media"]
    if entry.get("synthetic_applied", entry.get("insert_synthetic")) != synthetic:
        if (video.get("status") or {}).get("containsSyntheticMedia", False) != synthetic:
            ctx.retry(lambda: pub.set_synthetic_media(vid, synthetic))
        entry["synthetic_applied"] = synthetic
        journal.save(item, entry)

    cap, thumb = row.get("_captions"), row.get("_thumbnail")
    cap_sha = sha256_file(cap) if cap else None
    thumb_sha = sha256_file(thumb) if thumb else None
    language = row["language"]
    saved_cap = entry.get("captions") or {}
    need_cap = cap and (saved_cap.get("sha256"), saved_cap.get("language")) != (cap_sha, language)
    need_thumb = thumb and entry.get("thumb_sha") != thumb_sha
    if (need_cap or need_thumb) and video.get("processing") != "succeeded":
        video = s8._wait_processed(ctx, item, vid)
        if s8.observe_publication(ctx, item, entry, video, save=journal.save):
            return "frozen"
    if need_cap:
        track = s8._set_captions(ctx, item, entry, vid, cap, language, save=journal.save)
        entry["captions"] = {"id": track, "sha256": cap_sha, "language": language}
        journal.save(item, entry)
    if need_thumb:
        ctx.retry(lambda: pub.set_thumbnail(vid, thumb))
        entry["thumb_sha"] = thumb_sha
        journal.save(item, entry)
    added = entry.get("playlist_ids") or []
    applied = entry.get("playlist_targets") or {}
    for name in row["playlists"]:
        if name in settings["by_id"]:
            playlist = settings["by_id"][name]
        elif name in applied:
            continue
        else:
            if name not in playlist_cache:
                playlist_cache[name] = ctx.retry(lambda: pub.ensure_playlist(name))
            playlist = playlist_cache[name]
        if playlist not in added:
            ctx.retry(lambda: pub.add_to_playlist(playlist, vid))
            added = [*added, playlist]
            entry["playlist_ids"] = added
        if applied.get(name) != playlist:
            applied = {**applied, name: playlist}
            entry["playlist_targets"] = applied
            journal.save(item, entry)
    return "existing"


def _send(ctx, rows, journal, settings):
    publisher = ctx.publisher_kind
    report = {"mode": "send", "publisher": publisher, "videos": [], "errors": []}
    outcome = report["videos"]
    playlists = {}
    full_url = None
    budget = _quota.limits(ctx.config)
    estimate = _estimate(rows, journal.items, settings, ctx.config)
    split = estimate["general_units"] > budget[0] or estimate["upload_calls"] > budget[1]

    def guard(cost, *, split=False):
        if publisher == "youtube":
            _quota.check_budget(cost["general_units"], cost["upload_calls"], *budget,
                                ctx.costs, split=split)

    def summary(started):
        counts = {state: sum(row["state"] == state for row in outcome)
                  for state in ("uploaded", "existing", "frozen", "failed", "blocked", "not attempted")}
        report["counts"] = counts
        report["links"] = {row["id"]: row["url"] for row in outcome if row.get("url")}
        if started:
            journal.finish(report)
        return report

    def skipped(row, state, error=None):
        item = row["id"]
        entry = journal.items.get(item) or {}
        outcome.append({"id": item, "state": state, "url": entry.get("url"), "error": error})

    try:
        if not split:
            guard(estimate)
        journal.check_channel(ctx)
    except (VPError, WaitingQuota) as exc:
        report["errors"].append(str(exc))
        for row in rows:
            skipped(row, "not attempted")
        return summary(True)

    stop = False
    for row in rows:
        item = row["id"]
        entry = dict(journal.items.get(item) or {})
        if stop:
            skipped(row, "not attempted")
            continue
        if entry.get("state") == "uncertain":
            skipped(row, "blocked", "upload outcome uncertain; run resolve-upload --set")
            continue
        if row["needs_link"] and not full_url:
            skipped(row, "blocked", "full has no confirmed video ID")
            continue
        try:
            if row.get("_key_conflict"):
                raise VPError("data", "video bytes or job ID changed for an existing journal entry")
            if split:
                guard(_estimate([row], journal.items, settings, ctx.config), split=True)
            desc = row["description"]
            if row["needs_link"]:
                desc = desc.replace(settings["placeholder"], full_url)
            snippet = final_snippet({**row, "description": desc},
                                    vp_tag(entry.get("vp_key") or row["_key"]),
                                    row["category_id"], row["language"])
            existing = entry.get("state") == "uploaded"
            if not existing:
                if not entry or entry["state"] == "intent":
                    entry = {**entry, "state": "intent", "render_sha": row["_sha"],
                             "vp_key": row["_key"], "insert_snippet": snippet,
                             "insert_synthetic": row["contains_synthetic_media"]}
                    journal.save(item, entry)

                def verify():
                    _verify(ctx.job, row)

                def start_guard():
                    # A request retry also consumes an insert call.
                    guard({"general_units": 0, "upload_calls": 1}, split=bool(outcome))

                s8._drive_upload(ctx, item, entry, row["_file"], snippet, save=journal.save,
                                 verify=verify, start_guard=start_guard, notify=False,
                                 start_options={"contains_synthetic_media": entry["insert_synthetic"]})
            # A confirmed ID is usable even if an attachment on full later fails.
            url = entry["url"]
            if item == "full":
                full_url = url
            state = _apply(ctx, journal, row, entry, snippet, settings, playlists)
            outcome.append({"id": item, "state": "uploaded" if state == "existing" and not existing
                            else state, "url": url})
        except (VPError, OSError, WaitingQuota) as exc:
            if item == "full" and entry.get("state") == "uploaded":
                full_url = entry.get("url")
            skipped(row, "failed", str(exc))
            stop = (isinstance(exc, (QuotaExceeded, WaitingQuota))
                    or isinstance(exc, VPError) and exc.kind == "auth")
    return summary(True)


def _prepare(job, rows, journal, verify_media):
    errors = []
    for row in rows:
        item = row["id"]
        entry = journal.items.get(item) or {}
        try:
            row["_sha"] = sha256_file(row["_file"])
            row["_key"] = make_vp_key(job.job_id, item, row["_sha"])
            if entry and entry["vp_key"] != row["_key"]:
                row["_key_conflict"] = True
            if not row.get("_key_conflict") and verify_media and entry.get("state") not in ("uploaded", "uncertain"):
                _verify(job, row)
        except (VPError, OSError) as exc:
            errors.append(str(exc))
    return errors


def _config(job, *, read_only):
    cfg = runner.prepare_config(job, None, read_only=read_only)
    publisher = cfg.get("publisher", "youtube")
    if publisher not in PUBLISHERS:
        raise VPError("data", f"unsupported publisher {publisher!r}")
    return cfg, publisher


def _run(job, manifest, *, send, as_json):
    publisher = None
    try:
        config, publisher = _config(job, read_only=True)
        journal = Journal(job, publisher)
        rows, settings, errors = _manifest(job, manifest, publisher)
        if not errors and send:
            errors.extend(_prepare(job, rows, journal, verify_media=True))
        if not send or errors:
            _emit(_plan(rows, journal, settings, config, errors, publisher), as_json)
            return 2 if errors else 0
        config, resolved = _config(job, read_only=False)
        if publisher != resolved:
            raise VPError("data", "publisher changed during preparation; run the plan again")
        report = _send(runner.make_ctx(job, config), rows, journal, settings)
        _emit(report, as_json)
        return 2 if report["errors"] or any(report["counts"][k] for k in ("failed", "blocked")) else 0
    except ConsentRequired as exc:
        _emit({"mode": "send", "publisher": publisher, "errors": [f"consent-required: {exc.msg}"]},
              as_json)
        return EXIT_CONSENT_REQUIRED
    except (VPError, OSError, YAMLError, ValueError) as exc:
        _emit({"mode": "send" if send else "plan", "publisher": publisher, "errors": [str(exc)]},
              as_json)
        return 2


def add_arguments(parser):
    parser.add_argument("job")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--send", action="store_true", help="upload private drafts")
    parser.add_argument("--json", action="store_true")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="vp upload-set")
    add_arguments(parser)
    args = parser.parse_args(argv)
    job = Job(args.job)
    if not args.send:
        return _run(job, args.manifest, send=False, as_json=args.json)
    try:
        with job_lock(job) as locked:
            if locked:
                return _run(job, args.manifest, send=True, as_json=args.json)
        print(json.dumps({"mode": "send", "state": "locked"}) if args.json else "LOCKED")
        return 0
    except OSError as exc:
        _emit({"mode": "send", "publisher": None, "errors": [str(exc)]}, args.json)
        return 2


def resolve(ctx, item):
    journal = Journal(ctx.job, ctx.publisher_kind)
    entry = dict(journal.items.get(item) or {})
    if not entry:
        print(f"{item}: no upload-set entry")
        return 2
    if entry["state"] in ("uploading", "uncertain"):
        journal.check_channel(ctx)
    return s8.resolve_entry(ctx, item, entry, os.environ.get("VP_RESOLVE_DECISION"), save=journal.save)
