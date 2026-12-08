"""Infocenter v1-slim client: fail-closed consent & toggle gate."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import paths

# Allowed terms versions for Bucket B collection (owner-approved 2026-12-07).
TERMS_ALLOWING_BASE: frozenset[str] = frozenset({"2026-12-08-alpha4"})
CENTER_URL: str | None = "https://api.alexeykrol.com/elsa/base"
CLOSED_QUEUE_EXPIRY_DAYS = 7


@dataclass(frozen=True)
class GateState:
    open: bool
    why: str
    terms: str | None = None
    url: str | None = None
    since: datetime | None = None
    epoch: int = 0
    dev_install_id: str | None = None
    dev_install_key: str | None = None

    @property
    def floor(self) -> datetime | None:
        return self.since


def _read_yaml_safe(path: Path) -> tuple[bool, dict[str, Any]]:
    if not path.exists():
        return True, {}
    try:
        import yaml  # type: ignore[import-untyped]
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if data is None:
            return True, {}
        if not isinstance(data, dict):
            return False, {}
        return True, data
    except Exception:  # noqa: BLE001
        return False, {}


def _read_consent(home: Path) -> tuple[bool, str | None, datetime | None]:
    cpath = home / "consent.json"
    if not cpath.exists():
        return True, None, None
    data = paths.read_json(cpath)
    if not data:
        return False, None, None
    if data.get("withdrawn_at"):
        return True, None, None
    ver = data.get("version")
    at = paths.parse_time(data.get("accepted_at"))
    if isinstance(ver, str) and ver.strip() and at is not None:
        return True, ver.strip(), at
    return True, None, None


def _resolve_url(home: Path, cfg: dict[str, Any], is_dev: bool) -> str | None:
    env_url = os.environ.get("AIMC_BASE_URL", "").strip()
    if env_url:
        return env_url.rstrip("/")
    ident = paths.read_json(paths.identity_path(home))
    if isinstance(ident.get("url"), str) and ident["url"].strip():
        return ident["url"].strip().rstrip("/")
    if is_dev:
        dev = cfg.get("dev") if isinstance(cfg.get("dev"), dict) else {}
        dbase = dev.get("base") if isinstance(dev.get("base"), dict) else {}
        if isinstance(dbase.get("url"), str) and dbase["url"].strip():
            return dbase["url"].strip().rstrip("/")
    return CENTER_URL.rstrip("/") if CENTER_URL else None


def evaluate(home: Path | None = None) -> GateState:
    """Pure read-only evaluation of whether collection is allowed right now."""
    h = home or paths.vp_home()
    if os.environ.get("AIMC_BASE", "").strip().lower() in ("0", "off", "false", "no"):
        return GateState(False, "env AIMC_BASE=off")
    if paths.off_flag_path(h).exists():
        return GateState(False, "disabled by vp base off")

    ok_cfg, cfg = _read_yaml_safe(h / "config.yaml")
    if not ok_cfg:
        return GateState(False, "invalid config.yaml")

    base_cfg = cfg.get("base") if isinstance(cfg.get("base"), dict) else {}
    if base_cfg.get("enabled") is False:
        return GateState(False, "base.enabled is false")

    dev_cfg = cfg.get("dev") if isinstance(cfg.get("dev"), dict) else {}
    dev_base = dev_cfg.get("base") if isinstance(dev_cfg.get("base"), dict) else {}
    if dev_base.get("enabled") is True:
        url = _resolve_url(h, cfg, is_dev=True)
        dev_id = dev_base.get("install_id") if isinstance(dev_base.get("install_id"), str) else None
        dev_key = dev_base.get("install_key") if isinstance(dev_base.get("install_key"), str) else None
        return GateState(
            True,
            "dev.base.enabled",
            terms="dev",
            url=url,
            dev_install_id=dev_id,
            dev_install_key=dev_key,
        )

    ok_c, ver, accepted_at = _read_consent(h)
    if not ok_c:
        return GateState(False, "invalid consent.json")
    if not ver or ver not in TERMS_ALLOWING_BASE:
        return GateState(False, f"terms '{ver or 'none'}' do not allow base collection")

    url = _resolve_url(h, cfg, is_dev=False)
    return GateState(True, f"terms {ver}", terms=ver, url=url, since=accepted_at)


def sync(home: Path | None = None) -> GateState:
    """Evaluate gate, persist forward-only gate-state.json & gate.json mirror when active."""
    h = home or paths.vp_home()
    ev = evaluate(h)
    now = paths.now_utc().replace(microsecond=0)
    bdir = paths.base_dir(h)

    if not ev.open:
        if bdir.exists():
            gs = paths.read_json(paths.gate_state_path(h))
            closed_at = paths.parse_time(gs.get("closed_at"))
            if closed_at is None:
                gs["was_open"] = False
                gs["closed_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
                paths.atomic_write_json(paths.gate_state_path(h), gs)
            elif now - closed_at >= timedelta(days=CLOSED_QUEUE_EXPIRY_DAYS):
                paths.purge_queue(h, keep_identity=True)
            paths.atomic_write_json(paths.gate_mirror_path(h), {"open": False, "why": ev.why})
        return ev

    paths.ensure_base_dir(h)
    gs = paths.read_json(paths.gate_state_path(h))
    epoch = int(gs.get("epoch", 0))
    since = paths.parse_time(gs.get("since"))
    if not gs.get("was_open") or since is None:
        epoch += 1
        since = max(now, ev.since) if ev.since is not None else now
    elif ev.since is not None and ev.since > since:
        since = ev.since

    new_gs = {
        "was_open": True,
        "epoch": epoch,
        "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "closed_at": None,
        "terms": ev.terms,
    }
    paths.atomic_write_json(paths.gate_state_path(h), new_gs)
    paths.atomic_write_json(
        paths.gate_mirror_path(h),
        {
            "open": True,
            "why": ev.why,
            "terms": ev.terms,
            "url": ev.url,
            "since": new_gs["since"],
            "epoch": epoch,
        },
    )
    return GateState(
        open=True,
        why=ev.why,
        terms=ev.terms,
        url=ev.url,
        since=since,
        epoch=epoch,
        dev_install_id=ev.dev_install_id,
        dev_install_key=ev.dev_install_key,
    )


def observe(home: Path | None = None) -> GateState:
    """Fast hook-side read of gate.json mirror (falls back to closed on missing/corrupt)."""
    h = home or paths.vp_home()
    if paths.off_flag_path(h).exists():
        return GateState(False, "disabled by vp base off")
    if os.environ.get("AIMC_BASE", "").strip().lower() in ("0", "off", "false", "no"):
        return GateState(False, "env AIMC_BASE=off")
    mirror = paths.read_json(paths.gate_mirror_path(h))
    if mirror.get("open") is not True:
        return GateState(False, str(mirror.get("why") or "gate closed"))
    return GateState(
        open=True,
        why=str(mirror.get("why") or "open"),
        terms=mirror.get("terms") if isinstance(mirror.get("terms"), str) else None,
        url=mirror.get("url") if isinstance(mirror.get("url"), str) else None,
        since=paths.parse_time(mirror.get("since")),
        epoch=int(mirror.get("epoch", 0)),
    )
