"""S10 — cross-links across the series (SPEC S10). Job scope, after every S8 instance, before S9.

Judgment (task `s10.graph`): the model gets the items as numbered texts — type, order in the
recording, title, thesis — and returns links as item NUMBERS with a kind
(fragment | next | prev | related). It never sees video ids, URLs or times.

Bookkeeping (code): every long fragment gets an automatic link to the full recording at its place
(t = fragment start in the recording + intro_ms of the full render manifest); the model's links
are validated (numbers exist, no self/duplicate links, no links to the full recording, ≤ 4 per
fragment, ≤ 5 from the full recording; invalid -> contract error); URLs are built by code; the
block between ⟦vp-links⟧…⟦/vp-links⟧ in each description is replaced via read-modify-write
(the rest of the text stays as it is on the platform); if the description would exceed the
YouTube limit, the lowest-priority links are dropped (related, then prev/next/fragment).
Reel descriptions get no new managed links. Preserve verified legacy links when resuming a job
for the same upload, until S10 is explicitly regenerated.

Acceptance: every link points to an uploaded video of this series that exists on the platform;
the block is present only in long/full descriptions; the description limit holds; the vp tag survives
(Publisher.update_snippet verifies it).

Output: crosslinks.yaml {links: [...], descriptions: {item: {video_id, description, block}}}.
Config: s10.max_links (5).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..core.io import read_yaml, sha256_bytes, sha256_file, write_yaml
from ..core.manifest import read_manifest
from ..core.paths import FULL
from ..core.timefmt import fmt_clock
from . import _limits
from ._package import (extract_links_block, fragment_info, item_meta, link_video_id, load_uploads,
                       platform_video_url, replace_links_block, series_items, strip_links_block,
                       uploaded_ids)
from .base import Ctx, StepSpec, VPError
from .s8_upload import observe_publication

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "s10_crosslinks.md"
TASK = "s10.graph"
KINDS = ("fragment", "next", "prev", "related")
_LABEL = {"next": "Дальше", "prev": "Раньше", "related": "По теме", "fragment": "Фрагмент"}
_DROP_ORDER = ("related", "prev", "next", "fragment")


def _max_links(ctx: Ctx) -> int:
    return int((ctx.config.get("s10") or {}).get("max_links", 5))


def numbering(ctx: Ctx) -> dict[int, str]:
    """Number -> item: 0 = full recording, 1..n fragments in recording order."""
    items = series_items(ctx.job)
    out = {0: FULL} if FULL in items else {}
    for n, it in enumerate((i for i in items if i != FULL), 1):
        out[n] = it
    return out


def items_text(ctx: Ctx, nums: dict[int, str]) -> str:
    """What the model sees: number, type, order, title, thesis. No ids, URLs or times."""
    info = fragment_info(ctx.job)
    lines = []
    for n, it in sorted(nums.items()):
        rec = info.get(it) or {}
        try:
            title = item_meta(ctx.job, it)["title"]
        except VPError:
            title = rec.get("title", "")
        thesis = " ".join(str(rec.get("thesis") or "").split())
        lines.append(f"[{n}] type: {rec.get('kind', 'reel')} | order: {rec.get('order', n)} | "
                     f"title: {' '.join(title.split())} | thesis: {thesis}")
    return "\n".join(lines) + "\n"


def parse_links(text: str, nums: dict[int, str], max_links: int = 5) -> list[dict[str, Any]]:
    """Validate the model output; returns [{from, to, kind}] or raises VPError(contract)."""
    raw = text.strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        raise VPError("contract", "s10.graph: no JSON object in the output")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise VPError("contract", f"s10.graph: invalid JSON ({e.msg})") from None
    links = data.get("links") if isinstance(data, dict) else None
    if not isinstance(links, list):
        raise VPError("contract", "s10.graph: `links` must be a list")
    seen: set[tuple[int, int]] = set()
    per_src: dict[int, int] = {}
    out = []
    for ln in links:
        if not isinstance(ln, dict) or set(ln) - {"from", "to", "kind"}:
            raise VPError("contract", f"s10.graph: bad link {ln!r}")
        a, b, kind = ln.get("from"), ln.get("to"), ln.get("kind")
        if not isinstance(a, int) or not isinstance(b, int) or isinstance(a, bool) or isinstance(b, bool):
            raise VPError("contract", f"s10.graph: link numbers must be integers: {ln!r}")
        if a not in nums or b not in nums:
            raise VPError("contract", f"s10.graph: unknown item number in {ln!r}")
        if a == b:
            raise VPError("contract", f"s10.graph: self link {ln!r}")
        if kind not in KINDS:
            raise VPError("contract", f"s10.graph: unknown kind {kind!r}")
        if b == 0:
            raise VPError("contract", "s10.graph: links to the full recording are automatic")
        if (kind == "fragment") != (a == 0):
            raise VPError("contract", f"s10.graph: kind `fragment` is only for links from [0]: {ln!r}")
        if (a, b) in seen:
            raise VPError("contract", f"s10.graph: duplicate link {a}->{b}")
        seen.add((a, b))
        per_src[a] = per_src.get(a, 0) + 1
        limit = max_links if a == 0 else max_links - 1
        if per_src[a] > limit:
            raise VPError("contract", f"s10.graph: more than {limit} links from [{a}]")
        out.append({"from": a, "to": b, "kind": kind})
    return out


def _title_for_line(ctx: Ctx, item: str) -> str:
    try:
        t = item_meta(ctx.job, item)["title"]
    except VPError:
        t = item
    t = " ".join(t.replace("<", "").replace(">", "").split())
    return t[:80]


def reel_items(ctx: Ctx, nums: dict[int, str]) -> set[str]:
    info = fragment_info(ctx.job)
    return {it for it in nums.values() if it != FULL and (info.get(it) or {}).get("kind", "reel") == "reel"}


def build_lines(ctx: Ctx, nums: dict[int, str], links: list[dict[str, Any]],
                ids: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    """Per source item: ordered link records {to, kind, url, line, auto}."""
    out: dict[str, list[dict[str, Any]]] = {it: [] for it in nums.values()}
    reels = reel_items(ctx, nums)
    if FULL in out:
        info = fragment_info(ctx.job)
        man = read_yaml(ctx.job.render_manifest(FULL), default={}) or {}
        intro = int(man.get("intro_ms") or 0)
        for it in out:
            if it == FULL or it in reels:
                continue
            t_ms = int((info.get(it) or {}).get("start_ms") or 0) + intro
            url = platform_video_url(ctx.publisher, ids[FULL], t_ms or None)
            line = f"Полная запись (с {fmt_clock(t_ms)}): {_title_for_line(ctx, FULL)} — {url}"
            out[it].append({"to": FULL, "kind": "full", "url": url, "line": line, "auto": True})
    for ln in links:
        src, dst = nums[ln["from"]], nums[ln["to"]]
        # Apply the Shorts rule here so the shared graph prompt and long links stay unchanged.
        if src in reels:
            continue
        url = platform_video_url(ctx.publisher, ids[dst])
        line = f"{_LABEL[ln['kind']]}: {_title_for_line(ctx, dst)} — {url}"
        out[src].append({"to": dst, "kind": ln["kind"], "url": url, "line": line, "auto": False})
    order = {"full": 0, "fragment": 1, "next": 2, "prev": 3, "related": 4}
    for src in out:
        out[src].sort(key=lambda r: order[r["kind"]])
    return out


def fit_block(base: str, recs: list[dict[str, Any]], limit: int) -> tuple[str, list[dict[str, Any]]]:
    """Description with the block; drops low-priority links until it fits `limit`."""
    recs = list(recs)
    for kind in _DROP_ORDER + (None,):
        while True:
            desc = replace_links_block(base, [r["line"] for r in recs])
            if len(desc) <= limit:
                return desc, recs
            victims = [i for i, r in enumerate(recs) if not r["auto"] and (kind is None or r["kind"] == kind)]
            if not victims:
                break
            recs.pop(victims[-1])
    raise VPError("data", "description too long even without cross-links")


def _saved_reel_links(ctx: Ctx, reels: set[str], ids: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    if ctx.force or not reels:
        return {}
    job = ctx.job
    path = job.crosslinks_yaml
    manifest = read_manifest(job, "S10") or {}
    saved_hash = (manifest.get("outputs") or {}).get(job.rel(path))
    if saved_hash is None or sha256_file(path) != saved_hash:
        return {}
    saved = read_yaml(path)
    descriptions = saved["descriptions"]
    kept: dict[str, list[dict[str, Any]]] = {
        it: [] for it in reels if it in descriptions and descriptions[it]["video_id"] == ids[it]
        and extract_links_block(descriptions[it]["description"]) is not None
    }
    for link in saved["links"]:
        src, dst = link["from"], link["to"]
        if src in kept and dst in ids and link_video_id(link["line"]) == ids[dst]:
            kept[src].append({**link, "auto": link["kind"] == "full"})
    return kept


class S10Crosslinks(StepSpec):
    id, deps, scope, version, gate = "S10", ("S8",), "job", "1", None

    def inputs(self, ctx: Ctx) -> list[Path]:
        j = ctx.job
        items = j.items() or []
        out = [j.fragments_yaml]
        if j.full_recording:  # also for a whole-recording reel: its saved manifest lists it
            out.append(j.render_manifest(FULL))
        for it in items:
            out += [j.meta_yaml(it), j.render_mp4(it)]
        return out

    def prompt(self, ctx: Ctx) -> str:
        prompt = PROMPT_PATH.read_text(encoding="utf-8")
        if not ctx.job.full_recording:
            prompt += ("\nThis series contains only the listed fragments. There is no item [0] "
                       "and no automatic link to the full recording. Use only listed numbers "
                       "and the kinds next, prev, or related.\n")
        return prompt

    def config(self, ctx: Ctx) -> dict:
        return {"prompt_sha": sha256_bytes(self.prompt(ctx)), "max_links": _max_links(ctx),
                "description_max": _limits.DESCRIPTION_MAX}

    def outputs(self, ctx: Ctx) -> list[Path]:
        return [ctx.job.crosslinks_yaml]

    def run(self, ctx: Ctx) -> dict:
        job = ctx.job
        nums = numbering(ctx)
        ids = uploaded_ids(job)
        missing = [it for it in nums.values() if it not in ids]
        if missing:
            raise VPError("data", f"S10: not uploaded yet: {missing}")
        links = []
        if 0 in nums or len(nums) > 1:
            raw = ctx.judge.run(TASK, self.prompt(ctx), {"items": items_text(ctx, nums)}, "output.json", ctx)
            links = parse_links(raw, nums, _max_links(ctx))
        per_item = build_lines(ctx, nums, links, ids)
        reels = reel_items(ctx, nums)
        retained = _saved_reel_links(ctx, reels, {it: ids[it] for it in nums.values()})
        per_item.update(retained)

        pub = ctx.publisher
        series_ids = set(ids[it] for it in nums.values())
        exists: dict[str, bool] = {}

        def check_exists(vid: str) -> bool:
            if vid not in exists:
                exists[vid] = ctx.retry(lambda: pub.get_video(vid)) is not None
            return exists[vid]

        descriptions: dict[str, Any] = {}
        all_links = []
        written = 0
        held: list[str] = []
        entries = load_uploads(job)["items"]
        for it in sorted(nums.values(), key=lambda i: (i == FULL, i)):
            vid = ids[it]
            video = ctx.retry(lambda: pub.get_video(vid))
            if video is None:
                raise VPError("data", f"S10: video of {it} not found on the platform")
            exists[vid] = True
            # A published video is never changed without a new approval: its new description is
            # built from the local meta and only goes into the package (PUB applies it once the
            # owner approves that package).
            frozen = observe_publication(ctx, it, entries[it], video)
            base = (item_meta(job, it)["description"] if frozen
                    else (video.get("snippet") or {}).get("description") or "")
            if it in reels and it not in retained:
                new, kept = strip_links_block(base), []
                if len(new) > _limits.DESCRIPTION_MAX:
                    raise VPError("data", "description too long even without cross-links")
            else:
                new, kept = fit_block(base, per_item[it], _limits.DESCRIPTION_MAX)
            for r in kept:
                tvid = link_video_id(r["line"])
                if tvid not in series_ids or not check_exists(tvid):
                    raise VPError("data", f"S10: link from {it} points outside the series")
            current = (video.get("snippet") or {}).get("description") or ""
            if frozen:
                if new != current:
                    held.append(it)
            elif new != base:
                ctx.retry(lambda: pub.update_snippet(vid, {"description": new}))
                written += 1
            if (it not in reels and extract_links_block(new) is None) or len(new) > _limits.DESCRIPTION_MAX:
                raise VPError("internal", f"S10: block missing or too long for {it}")
            descriptions[it] = {"video_id": vid, "description": new,
                                "block": [r["line"] for r in kept]}
            all_links += [{"from": it, "to": r["to"], "kind": r["kind"], "url": r["url"],
                           "line": r["line"]} for r in kept]
        dropped = sum(len(per_item[it]) for it in per_item) - len(all_links)
        write_yaml(job.crosslinks_yaml, {"version": 1, "numbering": {str(k): v for k, v in nums.items()},
                                         "links": all_links, "descriptions": descriptions})
        return {"links": len(all_links), "dropped_for_length": dropped, "updated": written,
                "held_for_approval": held}


STEP = S10Crosslinks()
