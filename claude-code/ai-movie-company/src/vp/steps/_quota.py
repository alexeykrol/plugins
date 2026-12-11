"""YouTube daily quota guard for S8 (UX: never fail half-way through a batch for quota).

Google counts the quota per project per day, the day being midnight-to-midnight Pacific time.
Before the first new upload of a run, S8 estimates the units the remaining new uploads of this
job will need (upload -> publish, `estimate_upload_units`) and compares them with what is left
today: `budget.youtube_quota_per_day` minus the real (model "youtube") youtube_quota records of
today in <vp_home>/costs.jsonl, all jobs together. Not enough -> WaitingQuota BEFORE any upload.
Only real YouTube runs are checked; a rehearsal (fake publisher) never waits.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from ..adapters.publisher import estimate_upload_units
from ..core.costs import CostJournal
from ..core.errors import WaitingQuota
from ..core.io import parse_iso

PACIFIC = ZoneInfo("America/Los_Angeles")


def pacific_day(at: datetime) -> Any:
    return at.astimezone(PACIFIC).date()


def _spent(costs: CostJournal, now: datetime | None = None) -> tuple[int, int]:
    """General units and dedicated insert calls spent today, across real jobs."""
    now = now or datetime.now(timezone.utc)
    today = pacific_day(now)
    units = uploads = 0
    for r in costs.records():
        if r.get("kind") != "youtube_quota" or r.get("model") != "youtube":
            continue
        try:
            if pacific_day(parse_iso(str(r.get("at")))) != today:
                continue
        except ValueError:
            continue
        if r.get("op") in ("videos.insert", "start_upload"):
            # Old entries charged 1600 general units. Count them as one insert instead.
            uploads += int(r.get("upload_calls", 1))
        else:
            units += int(r.get("units") or 0)
            uploads += int(r.get("upload_calls") or 0)
    return units, uploads


def used_today(costs: CostJournal, now: datetime | None = None) -> int:
    return _spent(costs, now)[0]


def limits(config: dict) -> tuple[int, int]:
    budget = config.get("budget") or {}
    return int(budget.get("youtube_quota_per_day", 10000)), int(budget.get("youtube_uploads_per_day", 100))


def hours_to_reset(now: datetime | None = None) -> float:
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(PACIFIC)
    midnight = datetime(local.year, local.month, local.day, tzinfo=PACIFIC) + timedelta(days=1)
    return max((midnight - local).total_seconds() / 3600, 0.0)


def check_budget(need: int, inserts: int, daily: int, upload_daily: int, costs: CostJournal,
                 now: datetime | None = None, *, split: bool = False) -> dict[str, int]:
    used, upload_used = _spent(costs, now)
    available = max(daily - used, 0)
    upload_available = max(upload_daily - upload_used, 0)
    if need > available or inserts > upload_available:
        context = ("This job goes over several days; uploads already done stay." if split else
                   "Nothing was uploaded.")
        raise WaitingQuota(
            f"YouTube quota: need ~{need} general units and {inserts} upload call(s); "
            f"{available}/{daily} units and {upload_available}/{upload_daily} calls left today. "
            f"{context} The quota resets at midnight Pacific time "
            f"(in ~{hours_to_reset(now):.0f} h).")
    return {"need": need, "available": available, "used": used, "daily": daily,
            "upload_need": inserts, "upload_available": upload_available,
            "upload_used": upload_used, "upload_daily": upload_daily}


def check(new_uploads: int, daily: int, costs: CostJournal,
          now: datetime | None = None, *, upload_daily: int = 100) -> dict[str, int]:
    return {"new_uploads": new_uploads, **check_budget(
        estimate_upload_units(new_uploads), new_uploads, daily, upload_daily, costs, now)}


def per_day(daily: int, upload_daily: int = 100) -> int:
    """How many S8 uploads fit into both buckets on a whole quota day."""
    first = estimate_upload_units(1)
    each = estimate_upload_units(2) - first
    return min(max(0, upload_daily), max(0, 1 + (daily - first) // each))


def check_one(total_new: int, daily: int, costs: CostJournal,
              now: datetime | None = None, *, upload_daily: int = 100) -> dict[str, int]:
    return {"new_uploads": total_new, "split": 1, "per_day": per_day(daily, upload_daily),
            **check_budget(estimate_upload_units(1), 1, daily, upload_daily, costs, now, split=True)}
