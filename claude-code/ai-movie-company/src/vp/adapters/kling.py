"""AI video clips with the person's own Kling API key (capability ГВ, docs/SCENARIOS.md).

  vp kling price [--model M] [--duration S] [--resolution R | --mode std|pro|4k] [--aspect A]
                 [--audio] [--hdr] [--json]                      price only, no network
  vp kling price <same> --job J --prompt-file F [--image I] --out <job>/clips/<name>.mp4 [--json]
                                                                 + a quote the person approves
  vp kling generate <job> --quote Q --prompt-file F [--image I] --out <file.mp4> <same settings>
                 [--timeout S] [--force] [--json]                one paid task: create, wait, download
  vp kling status <job> --out <file.mp4> [--wait S] [--json]     a clip that is still being made:
                                                                 ask Kling (free), download when done

Spending goes through the human gate (vp.gates.human), the same rule as the dialog gates: `price`
with a job records a quote and its `shown_at`; `generate` runs only with that quote, unchanged
inputs, and a real user answer AFTER the quote was shown — otherwise `REFUSED
user-input-required`, exit 4, nothing sent. One quote pays for one task (it is used up before the
request goes out); a new try needs a new quote.

Bookkeeping is code: Kling's task ids and download URLs live only in <job>/kling/tasks.json; the
dialog sees the file path and a plain status (processing / done / failed). Every clip gets
`<file>.provenance.json` (model, settings, prompt, image name + sha256, cost estimate, Kling's own
billing rows when it reports them); the estimate also goes to <vp_home>/costs.jsonl. A paid task is
never re-created automatically; a clip still being made after the timeout is fetched later by
`vp kling status` (free).

Errors (Kling envelope `{code, message}`, docs error-codes page):
  NEED_KEY:kling        no key (`vp keys set kling --from-clipboard`)
  BAD_KEY:kling         401/1000-1004, or 403/1305 (the key's IP allowlist)
  NEED_CREDITS:kling    429/1101 arrears, 1102 resource pack used up or expired
  NEED_PLAN:kling       403/1103 the account has no access to this model
  1301 content rules    data: the prompt or picture was refused; nothing made
  1302/1303, 5xx        transport: busy, try later by the person's decision

Kling API, read 2026-12-05 (docs/research/kling-api-2026-12.md):
  https://kling.ai/document-api/api/get-started/authentication.md   API Key "for all models",
      `Authorization: Bearer <key>`; Global host api-singapore.klingai.com, China api-beijing.
  https://kling.ai/document-api/api/video/4-0/text-to-video.md      POST /text-to-video/kling-4.0
      {prompt, settings: {resolution, aspect_ratio, duration, dynamic_range}, options:
      {external_task_id}}; image to video: {contents: [{type: prompt, text}, {type: first_frame,
      url: <URL or Base64>}], settings}; GET /tasks?task_ids= -> data[0] {status submitted|
      processing|succeeded|failed, message, outputs[{type: video, url, duration}], usage, billing}.
  https://kling.ai/document-api/pricing/base/video.md               USD and units per second.
  https://kling.ai/document-api/api/assets/account-usage.md         GET /account/costs (free).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Callable

from ..core.costs import CostJournal
from ..core.errors import VPError, note_failure
from ..core.io import now_iso, read_json, sha256_obj, write_json
from ..core.paths import Job, vp_home
from ..gates import human
from ..gates._common import RC_USER_INPUT, UserInputRequired
from .. import keys as keystore
from . import webapi

SERVICE = "kling"
API = "https://api-singapore.klingai.com"
API_HOSTS = ("api-singapore.klingai.com", "api-beijing.klingai.com")
BASE_ENV = "KLING_API_BASE"          # same name as Kling's own skill; only the two official hosts
TASKS_PATH = "/tasks"
COSTS_PATH = "/account/costs"

PRICE_SOURCE = "https://kling.ai/document-api/pricing/base/video (checked 2026-12-05)"
TERMS_URL = "https://kling.ai/document-api/guides/protocols/paid-service"

ASPECTS_WIDE = ("21:9", "16:9", "9:16", "1:1", "4:3", "3:4")
ASPECTS_3 = ("16:9", "9:16", "1:1")
MODE_TO_RESOLUTION = {"std": "720p", "pro": "1080p", "4k": "4k"}

# USD and resource-package units per output second, list prices (PRICE_SOURCE).
# "audio": "always" = sound is part of the model's price (no switch); "switch" = settings.audio.
MODELS: dict[str, dict[str, Any]] = {
    "kling-4.0": {
        "path": "kling-4.0", "durations": (3, 30), "aspects": ASPECTS_WIDE, "default_resolution": "1080p",
        "audio": "always",
        "price": {"720p": (0.157, 1.0), "1080p": (0.235, 1.5), "4k": (0.549, 3.5)},
        "hdr": {"1080p": (0.047, 0.3), "4k": (0.078, 0.5)},
    },
    "kling-4.0-flash": {
        "path": "kling-4.0-flash", "durations": (3, 20), "aspects": ASPECTS_WIDE, "default_resolution": "720p",
        "audio": "always",
        "price": {"720p": (0.094, 0.6)},
    },
    "kling-3.0": {
        "path": "kling-3.0", "durations": (3, 15), "aspects": ASPECTS_3, "default_resolution": "720p",
        "audio": "switch", "multi_shot": True,
        "price": {"720p": (0.084, 0.6), "1080p": (0.112, 0.8), "4k": (0.42, 3.0)},
        "price_audio": {"720p": (0.126, 0.9), "1080p": (0.168, 1.2), "4k": (0.42, 3.0)},
    },
    "kling-3.0-turbo": {
        "path": "kling-3.0-turbo", "durations": (3, 15), "aspects": ASPECTS_3, "default_resolution": "720p",
        "audio": "always",
        "price": {"720p": (0.112, 0.8), "1080p": (0.14, 1.0)},
    },
}
DEFAULT_MODEL = "kling-4.0-flash"     # the newest family at its cheapest price
DEFAULT_DURATION = 5                  # always sent: Kling 4.0 bills 10 s when it is omitted
DEFAULT_ASPECT = "16:9"

IMAGE_EXT = (".jpg", ".jpeg", ".png")
IMAGE_MAX_BYTES = 30 * 1024 * 1024    # the image-to-video pages: "cannot exceed 30MB"

CREATE_TIMEOUT_S = 120                # the create call with a Base64 picture
POLL_EVERY_S = 10.0                   # Kling's own skill polls about every 10 s
WAIT_DEFAULT_S = 900                  # "typically 1–5 minutes"; 4K / 30 s clips take longer
WAIT_MAX_S = 3600
DOWNLOAD_TIMEOUT_S = 600

STATE_DIR = "kling"                   # <job>/kling/{quotes,tasks}.json
QUOTES = "quotes.json"
TASKS = "tasks.json"

RUNNING = ("submitted", "processing")
_CODE = re.compile(r'"code"\s*:\s*(\d+)')
_MESSAGE = re.compile(r'"message"\s*:\s*"([^"]*)"')


class NeedCredits(VPError):
    def __init__(self, msg: str):
        self.code = f"NEED_CREDITS:{SERVICE}"
        super().__init__("data", f"{self.code} — {msg}")


class NeedPlan(VPError):
    def __init__(self, msg: str):
        self.code = f"NEED_PLAN:{SERVICE}"
        super().__init__("data", f"{self.code} — {msg}")


# ---- host and auth --------------------------------------------------------------------------

def api_base(environ: Any = None) -> str:
    """The Global host unless KLING_API_BASE names the China one. Any other host is refused: the
    key would go to it."""
    env = os.environ if environ is None else environ
    raw = (env.get(BASE_ENV) or "").strip().rstrip("/")
    if not raw:
        return API
    p = urllib.parse.urlsplit(raw)
    if p.scheme != "https" or p.netloc not in API_HOSTS or p.path not in ("", "/"):
        raise VPError("data", f"{BASE_ENV} must be https://{API_HOSTS[0]} or https://{API_HOSTS[1]}")
    return f"https://{p.netloc}"


def headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


# ---- errors ---------------------------------------------------------------------------------

def _detail(hint: str) -> tuple[int | None, str]:
    c = _CODE.search(hint or "")
    m = _MESSAGE.search(hint or "")
    return (int(c.group(1)) if c else None), (m.group(1) if m else "")


def error_for(http: int, code: int | None, message: str, where: str) -> VPError | None:
    """Kling's code (and HTTP status) -> our class. None = the webapi default."""
    msg = f" ({message})" if message else ""
    if code in (1000, 1001, 1002, 1003, 1004) or (http == 401 and code is None):
        return VPError("auth", f"BAD_KEY:{SERVICE} — {where}: Kling refused the key{msg}; make a "
                               f"new API key in the Kling console and save it again",
                       http_status=http)
    if code == 1305:
        return VPError("auth", f"BAD_KEY:{SERVICE} (IP allowlist) — {where}: this computer's "
                               f"address is not in the key's IP allowlist (Kling console → API "
                               f"Keys → Edit){msg}", http_status=http)
    if code in (1101, 1102):
        return NeedCredits(f"the Kling account has no money or resource pack left for this "
                           f"({where}){msg}; nothing was made — top up in the Kling console")
    if code == 1100:
        return NeedCredits(f"Kling reports the account is not in order ({where}){msg}; check it in "
                           f"the Kling console")
    if code == 1103:
        return NeedPlan(f"the Kling account has no access to this model or API ({where}){msg}; "
                        f"nothing was charged — try another model or check the resource packs")
    if code == 1301:
        return VPError("data", f"{where}: Kling's content rules refused the prompt or the picture"
                               f"{msg}; nothing was made — change the wording or the picture",
                       http_status=http)
    if code in (1302, 1303):
        return VPError("transport", f"{where}: Kling is at its limit of tasks or requests{msg}; "
                                    f"try again in a minute", http_status=http)
    if code in (1200, 1201, 1202, 1203):
        return VPError("data", f"{where}: Kling did not accept the request{msg}", http_status=http)
    return None


def classify(http: int, hint: str, where: str) -> VPError | None:
    code, message = _detail(hint)
    return error_for(http, code, message, where)


def _envelope(resp: Any, where: str, key: str) -> Any:
    """A 200 answer still carries Kling's `code`; non-zero is an error."""
    if not isinstance(resp, dict):
        raise VPError("contract", f"{where}: the answer is not a JSON object")
    code = resp.get("code")
    if code in (0, None):
        return resp.get("data")
    message = webapi.scrub(str(resp.get("message") or ""), (key,))[:200]
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = -1
    raise (error_for(200, code, message, where)
           or VPError("data", f"{where}: Kling answered code {code}" + (f" ({message})" if message else "")))


def _call(method: str, path: str, key: str, *, body: Any = None, opener: Any = None,
          environ: Any = None, timeout_s: float = webapi.TIMEOUT_S) -> Any:
    url = api_base(environ) + path
    where = f"kling {method} {path.split('?', 1)[0]}"
    resp = webapi.request_json(method, url, headers=headers(key), body=body, opener=opener,
                               secrets=(key,), service=SERVICE, timeout_s=timeout_s,
                               classify=classify)
    return _envelope(resp, where, key)


# ---- price ----------------------------------------------------------------------------------

def model_spec(model: str) -> dict[str, Any]:
    if model not in MODELS:
        raise VPError("data", f"unknown Kling model {model!r}; known: {', '.join(MODELS)}")
    return MODELS[model]


def settings_for(model: str = DEFAULT_MODEL, duration: Any = DEFAULT_DURATION,
                 resolution: str | None = None, mode: str | None = None, aspect: str | None = None,
                 audio: bool = False, hdr: bool = False, image: bool = False) -> dict[str, Any]:
    """Validated settings (the one place the per-model rules live)."""
    spec = model_spec(model)
    if mode and resolution:
        raise VPError("data", "give --resolution or --mode, not both")
    if mode:
        if mode not in MODE_TO_RESOLUTION:
            raise VPError("data", f"--mode must be one of {', '.join(MODE_TO_RESOLUTION)}")
        resolution = MODE_TO_RESOLUTION[mode]
    res = (resolution or spec["default_resolution"]).lower()
    if res not in spec["price"]:
        raise VPError("data", f"{model} makes {', '.join(spec['price'])} only (asked {res})")
    try:
        d = int(str(duration))
    except (TypeError, ValueError):
        raise VPError("data", "--duration must be whole seconds") from None
    lo, hi = spec["durations"]
    if not lo <= d <= hi:
        raise VPError("data", f"{model} makes clips of {lo}..{hi} s (asked {d})")
    if image and aspect:
        raise VPError("data", "a clip from a picture takes the picture's shape: drop --aspect")
    asp = None if image else (aspect or DEFAULT_ASPECT)
    if asp is not None and asp not in spec["aspects"]:
        raise VPError("data", f"{model} takes aspect ratios {', '.join(spec['aspects'])} (asked {asp})")
    if audio and spec["audio"] != "switch":
        audio = False                      # sound is part of these models; nothing to switch
    if hdr and res not in spec.get("hdr", {}):
        raise VPError("data", "HDR is only for kling-4.0 at 1080p or 4k")
    return {"model": model, "resolution": res, "duration_s": d, "aspect": asp,
            "audio": "included" if spec["audio"] == "always" else ("native" if audio else "off"),
            "hdr": bool(hdr), "image": bool(image)}


def price(s: dict[str, Any]) -> dict[str, Any]:
    """USD and units for validated settings (no network). Pictures do not change the price."""
    spec = model_spec(s["model"])
    table = spec["price_audio"] if s["audio"] == "native" else spec["price"]
    usd_s, units_s = table[s["resolution"]]
    if s["hdr"]:
        e_usd, e_units = spec["hdr"][s["resolution"]]
        usd_s, units_s = usd_s + e_usd, units_s + e_units
    d = s["duration_s"]
    return {**s, "usd_per_s": round(usd_s, 4), "units_per_s": round(units_s, 3),
            "usd": round(usd_s * d, 4), "units": round(units_s * d, 3),
            "price_source": PRICE_SOURCE,
            "note": "list price; a resource pack may make it cheaper — Kling reports the real charge "
                    "after the clip is made"}


def price_table() -> list[dict[str, Any]]:
    """Every model × resolution (× audio) at 5 s — for `vp kling price --all`."""
    rows = []
    for m, spec in MODELS.items():
        for res in spec["price"]:
            for audio in ((False, True) if spec["audio"] == "switch" else (False,)):
                s = settings_for(m, 5, res, audio=audio)
                rows.append(price(s))
    return rows


# ---- job, files, quote ----------------------------------------------------------------------

def _job_dir(job_dir: Any) -> Path:
    job = Path(job_dir).expanduser().resolve()
    if not job.is_dir():
        raise VPError("data", f"job folder not found: {job}")
    return job


def _out_path(job: Path, out: Any) -> Path:
    p = Path(out).expanduser()
    p = (p if p.is_absolute() else job / p).resolve()
    try:
        p.relative_to(job)
    except ValueError:
        raise VPError("data", f"{p} is outside the job folder: not written") from None
    if p.suffix.lower() != ".mp4":
        raise VPError("data", f"the output must be a .mp4 file: {p.name}")
    return p


def _image(path: Any) -> tuple[Path, bytes]:
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise VPError("data", f"picture not found: {p}")
    if p.suffix.lower() not in IMAGE_EXT:
        raise VPError("data", f"Kling takes .jpg, .jpeg or .png pictures: {p.name}")
    data = p.read_bytes()
    if not data:
        raise VPError("data", f"the picture is empty: {p.name}")
    if len(data) > IMAGE_MAX_BYTES:
        raise VPError("data", f"the picture is over 30 MB: {p.name}")
    return p, data


def _prompt(text: str) -> str:
    t = (text or "").strip()
    if not t:
        raise VPError("data", "the clip prompt is empty")
    return t


def _state(job: Path, name: str) -> Path:
    return job / STATE_DIR / name


def _load(job: Path, name: str) -> dict[str, Any]:
    doc = read_json(_state(job, name), default=None)
    return doc if isinstance(doc, dict) else {}


def _save(job: Path, name: str, doc: dict[str, Any]) -> None:
    write_json(_state(job, name), doc)


def _rel(job: Path, p: Path) -> str:
    return p.relative_to(job).as_posix()


def quote_id(job: Path, s: dict[str, Any], prompt: str, image_sha: str | None, dst: Path) -> str:
    """Binds the approval to exactly these inputs: settings, prompt, picture content, output."""
    return sha256_obj({"service": SERVICE, "settings": {k: s[k] for k in
                                                          ("model", "resolution", "duration_s",
                                                           "aspect", "audio", "hdr", "image")},
                       "prompt": prompt, "image_sha256": image_sha, "out": _rel(job, dst)})[:16]


def make_quote(job_dir: Any, s: dict[str, Any], prompt: str, out: Any,
               image: Any = None) -> dict[str, Any]:
    """The price of one clip in a job, recorded as a quote with `shown_at` (vp.gates.human)."""
    job = _job_dir(job_dir)
    prompt = _prompt(prompt)
    dst = _out_path(job, out)
    img_sha = hashlib.sha256(_image(image)[1]).hexdigest() if image else None
    p = price(s)
    qid = quote_id(job, s, prompt, img_sha, dst)
    doc = _load(job, QUOTES)
    doc.setdefault("quotes", {})[qid] = {"shown_at": human.now_precise(), "out": _rel(job, dst),
                                         "usd": p["usd"], "units": p["units"], "used_at": None,
                                         "settings": {k: s[k] for k in s}}
    _save(job, QUOTES, doc)
    return {**p, "quote_id": qid, "out": str(dst), "exists": dst.exists()}


# ---- generation -----------------------------------------------------------------------------

def request_body(s: dict[str, Any], prompt: str, image_bytes: bytes | None,
                 external_id: str) -> tuple[str, dict[str, Any]]:
    spec = model_spec(s["model"])
    settings: dict[str, Any] = {"resolution": s["resolution"], "duration": s["duration_s"]}
    if s["aspect"]:
        settings["aspect_ratio"] = s["aspect"]
    if s["hdr"]:
        settings["dynamic_range"] = "hdr"
    if spec["audio"] == "switch":
        settings["audio"] = s["audio"]
    if spec.get("multi_shot"):
        settings["multi_shot"] = False      # one shot per clip; the edit is ours
    body: dict[str, Any] = {"settings": settings, "options": {"external_task_id": external_id}}
    if image_bytes is not None:
        # Base64 without a data: prefix (older Kling docs asked for none; unverified live)
        body["contents"] = [{"type": "prompt", "text": prompt},
                            {"type": "first_frame", "url": base64.b64encode(image_bytes).decode()}]
        path = f"/image-to-video/{spec['path']}"
    else:
        body["prompt"] = prompt
        path = f"/text-to-video/{spec['path']}"
    return path, body


def _task_row(data: Any) -> dict[str, Any] | None:
    rows = data.get("result") if isinstance(data, dict) and isinstance(data.get("result"), list) else data
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return None
    return rows[0]


def query(key: str, task_id: str | None, external_id: str | None, *, opener: Any = None,
          environ: Any = None) -> dict[str, Any] | None:
    """One free GET /tasks. None = Kling does not know the task (yet)."""
    q = {"task_ids": task_id} if task_id else {"external_task_ids": external_id}
    data = _call("GET", f"{TASKS_PATH}?{urllib.parse.urlencode(q)}", key, opener=opener,
                 environ=environ)
    return _task_row(data)


def _video_url(row: dict[str, Any]) -> str | None:
    for o in row.get("outputs") or []:
        if isinstance(o, dict) and o.get("type", "video") == "video" and o.get("url"):
            return str(o["url"])
    res = row.get("task_result") if isinstance(row.get("task_result"), dict) else {}
    for v in res.get("videos") or []:
        if isinstance(v, dict) and v.get("url"):
            return str(v["url"])
    return None


def _billing(row: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for b in row.get("billing") or []:
        if isinstance(b, dict):
            out.append({k: b.get(k) for k in ("charge_type", "cash_type", "amount", "currency",
                                              "list_price", "package_type") if b.get(k) is not None})
    return out


def _journal(home: Any, job: Path, s: dict[str, Any], p: dict[str, Any]) -> None:
    try:
        CostJournal(Path(home).expanduser() if home else vp_home(), Job(job).job_id).add(
            "api", provider=SERVICE, estimate=True, op="video_clip", model=s["model"],
            units=s["duration_s"], usd=p["usd"], credits=p["units"])
    except OSError:
        pass   # bookkeeping; the file is already saved


def _finish(job: Path, rec: dict[str, Any], row: dict[str, Any], key: str, *, opener: Any,
            home: Any) -> dict[str, Any]:
    """A succeeded task -> the mp4 in the job + its provenance. Idempotent by the record."""
    dst = job / rec["out"]
    url = _video_url(row)
    if not url:
        raise VPError("contract", "Kling says the clip is ready but gave no video file")
    size = webapi.download(url, dst, opener=opener, secrets=(key,), service=SERVICE,
                           timeout_s=DOWNLOAD_TIMEOUT_S)
    head = dst.read_bytes()[:64] if dst.is_file() else b""
    s = rec["settings"]
    p = price(s)
    usage = row.get("usage") if isinstance(row.get("usage"), dict) else {}
    side = dst.with_name(dst.name + ".provenance.json")
    write_json(side, {
        "source": "generated", "service": SERVICE, "model": s["model"],
        "resolution": s["resolution"], "duration_s": s["duration_s"], "aspect": s["aspect"],
        "audio": s["audio"], "hdr": s["hdr"], "prompt": rec["prompt"],
        "image": rec.get("image"), "image_sha256": rec.get("image_sha256"),
        "created_at": now_iso(), "file": dst.name, "bytes": size,
        "looks_like_mp4": b"ftyp" in head,
        "billed_seconds": usage.get("output_duration"),
        "cost_estimate_usd": p["usd"], "units_estimate": p["units"], "price_source": PRICE_SOURCE,
        "kling_billing": _billing(row), "terms_url": TERMS_URL,
        "note": "generated with the person's own Kling account; its terms apply"})
    if not rec.get("journaled"):
        _journal(home, job, s, p)
        rec["journaled"] = True
    rec.update(status="done", finished_at=now_iso())
    return {"status": "done", "file": str(dst), "provenance_file": str(side),
            "model": s["model"], "duration_s": s["duration_s"], "resolution": s["resolution"],
            "cost_estimate_usd": p["usd"]}


def _update(job: Path, rec: dict[str, Any]) -> None:
    doc = _load(job, TASKS)
    doc.setdefault("tasks", {})[rec["out"]] = rec
    _save(job, TASKS, doc)


def _settle(job: Path, rec: dict[str, Any], row: dict[str, Any] | None, key: str, *,
            opener: Any, home: Any) -> dict[str, Any]:
    """One answer of GET /tasks -> plain status (and the file when it is ready)."""
    if row is None:
        if not rec.get("task_id") and rec.get("status") == "unknown":
            # the create answer was lost and Kling has no task under our own id: it never started
            rec.update(status="failed", reason="the clip never started at Kling",
                       finished_at=now_iso())
            _update(job, rec)
            return {"status": "failed", "file": str(job / rec["out"]), "reason": rec["reason"]}
        return {"status": "processing", "file": str(job / rec["out"]),
                "note": "Kling does not show the task yet"}
    if row.get("id") and not rec.get("task_id"):
        rec["task_id"] = str(row["id"])
    st = str(row.get("status") or row.get("task_status") or "").lower()
    if st in ("succeeded", "succeed"):
        res = _finish(job, rec, row, key, opener=opener, home=home)
        _update(job, rec)
        return res
    if st in ("failed", "fail"):
        reason = webapi.scrub(str(row.get("message") or row.get("task_status_msg") or ""), (key,))[:200]
        rec.update(status="failed", reason=reason, finished_at=now_iso())
        _update(job, rec)
        return {"status": "failed", "file": str(job / rec["out"]), "reason": reason}
    rec["status"] = "processing"
    _update(job, rec)
    return {"status": "processing", "file": str(job / rec["out"])}


def _wait(job: Path, rec: dict[str, Any], key: str, wait_s: float, *, opener: Any, home: Any,
          environ: Any, sleep: Callable[[float], None], clock: Callable[[], float],
          poll_s: float) -> dict[str, Any]:
    deadline = clock() + max(0.0, float(wait_s))
    while True:
        row = query(key, rec.get("task_id"), rec.get("external_id"), opener=opener, environ=environ)
        res = _settle(job, rec, row, key, opener=opener, home=home)
        if res["status"] != "processing" or clock() >= deadline:
            return res
        sleep(min(poll_s, max(0.0, deadline - clock())))


def generate(job_dir: Any, quote: str, s: dict[str, Any], prompt: str, out: Any,
             image: Any = None, wait_s: float = WAIT_DEFAULT_S, force: bool = False, *,
             opener: Any = None, home: Any = None, environ: Any = None,
             sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
             poll_s: float = POLL_EVERY_S) -> dict[str, Any]:
    """One paid Kling task for an approved quote: create, wait (bounded), download, provenance."""
    job = _job_dir(job_dir)
    prompt = _prompt(prompt)
    dst = _out_path(job, out)
    img_path, img_bytes = _image(image) if image else (None, None)
    img_sha = hashlib.sha256(img_bytes).hexdigest() if img_bytes is not None else None
    if not 0 <= float(wait_s) <= WAIT_MAX_S:
        raise VPError("data", f"--timeout must be 0..{WAIT_MAX_S} s")
    qid = quote_id(job, s, prompt, img_sha, dst)
    quotes = _load(job, QUOTES)
    q = (quotes.get("quotes") or {}).get(quote)
    if not q or quote != qid:
        raise VPError("data", "QUOTE_STALE:kling — no price was shown for exactly this clip (the "
                              "prompt, picture, settings or file changed): run `vp kling price` "
                              "with --job, show the price, ask again")
    if q.get("used_at"):
        raise VPError("data", "QUOTE_USED:kling — this approval already paid for one clip; a new "
                              "try needs a new price and a new yes")
    if dst.exists() and not force:
        raise VPError("data", f"{dst.name} already exists: nothing sent (--force replaces it and "
                              f"pays again)")
    task = _load(job, TASKS).get("tasks", {}).get(_rel(job, dst))
    if task and task.get("status") in ("processing", "unknown") and not force:
        raise VPError("data", f"a clip for {dst.name} is still being made at Kling: check it with "
                              f"`vp kling status <job> --out <file>` (free)")
    human.require_user_after([(f"kling-{qid}", q.get("shown_at"))])     # exit 4 when not answered
    key = keystore.require_key(SERVICE, home, environ)
    q["used_at"] = now_iso()                    # one approval = one paid task, even if it breaks
    _save(job, QUOTES, quotes)
    ext = uuid.uuid4().hex
    rec: dict[str, Any] = {"out": _rel(job, dst), "quote_id": qid, "external_id": ext,
                           "task_id": None, "status": "unknown", "created_at": now_iso(),
                           "settings": s, "prompt": prompt,
                           "image": img_path.name if img_path else None, "image_sha256": img_sha}
    _update(job, rec)
    path, body = request_body(s, prompt, img_bytes, ext)
    try:
        data = _call("POST", path, key, body=body, opener=opener, environ=environ,
                     timeout_s=CREATE_TIMEOUT_S)
    except VPError as e:
        if e.kind == "transport" and e.details.get("http_status") is None:
            # the answer was lost: the task may exist and may be charged; status finds it
            e.msg += (" — the clip may have started anyway (and may be charged): check with "
                      "`vp kling status <job> --out <file>`; do not start it again")
        else:
            rec.update(status="failed", reason=e.msg[:200], finished_at=now_iso())
            _update(job, rec)
        raise
    if not isinstance(data, dict) or not data.get("id"):
        raise VPError("contract", "Kling accepted the request but gave no task (check with "
                                  "`vp kling status <job> --out <file>`)")
    rec.update(task_id=str(data["id"]), status="processing")
    _update(job, rec)
    if float(wait_s) == 0:
        return {"status": "processing", "file": str(dst)}
    return _wait(job, rec, key, wait_s, opener=opener, home=home, environ=environ, sleep=sleep,
                 clock=clock, poll_s=poll_s)


def status(job_dir: Any, out: Any, wait_s: float = 0, *, opener: Any = None, home: Any = None,
           environ: Any = None, sleep: Callable[[float], None] = time.sleep,
           clock: Callable[[], float] = time.monotonic, poll_s: float = POLL_EVERY_S) -> dict[str, Any]:
    """Where a clip is: done (file), processing, failed (reason) or none. Free; downloads when ready."""
    job = _job_dir(job_dir)
    dst = _out_path(job, out)
    rec = _load(job, TASKS).get("tasks", {}).get(_rel(job, dst))
    if not rec:
        return {"status": "none", "file": str(dst), "exists": dst.exists()}
    if rec.get("status") == "done" and dst.is_file():
        return {"status": "done", "file": str(dst),
                "provenance_file": str(dst.with_name(dst.name + ".provenance.json"))}
    if rec.get("status") == "failed":
        return {"status": "failed", "file": str(dst), "reason": rec.get("reason") or ""}
    if not 0 <= float(wait_s) <= WAIT_MAX_S:
        raise VPError("data", f"--wait must be 0..{WAIT_MAX_S} s")
    key = keystore.require_key(SERVICE, home, environ)
    return _wait(job, rec, key, wait_s, opener=opener, home=home, environ=environ, sleep=sleep,
                 clock=clock, poll_s=poll_s)


# ---- key check (vp keys check kling) ----------------------------------------------------------

def account_packs(key: str, *, opener: Any = None, environ: Any = None,
                  now_ms: int | None = None, days: int = 365) -> list[dict[str, Any]]:
    """GET /account/costs — free, read-only: resource packs and what is left (12 h delay)."""
    end = int(now_ms if now_ms is not None else time.time() * 1000)
    start = end - days * 86_400_000
    data = _call("GET", f"{COSTS_PATH}?start_time={start}&end_time={end}", key, opener=opener,
                 environ=environ)
    if not isinstance(data, dict):
        raise VPError("contract", "kling GET /account/costs: no data in the answer")
    if data.get("code") not in (0, None):
        raise (error_for(200, int(data["code"]) if str(data["code"]).isdigit() else -1,
                         str(data.get("msg") or ""), "kling GET /account/costs")
               or VPError("data", f"kling GET /account/costs: code {data.get('code')}"))
    packs = []
    for p in data.get("resource_pack_subscribe_infos") or []:
        if isinstance(p, dict):
            packs.append({"name": webapi.scrub(str(p.get("resource_pack_name") or ""), (key,))[:80],
                          "status": p.get("status"), "remaining": p.get("remaining_quantity"),
                          "total": p.get("total_quantity"),
                          "models": webapi.scrub(str(p.get("resource_pack_applicable_models") or ""),
                                                 (key,))[:120] or None})
    return packs


def check(key: str, *, opener: Any = None, environ: Any = None) -> dict[str, Any]:
    base = api_base(environ)
    row: dict[str, Any] = {"service": SERVICE, "endpoint": f"GET {base}{COSTS_PATH}"}
    try:
        packs = account_packs(key, opener=opener, environ=environ)
    except VPError as e:
        code = getattr(e, "code", "")
        if e.kind == "auth":
            return {**row, "result": "bad_key", "code": f"BAD_KEY:{SERVICE}", "detail": e.msg}
        if e.kind == "transport":
            return {**row, "result": "network", "detail": e.msg}
        return {**row, "result": "unexpected", "detail": e.msg, **({"code": code} if code else {})}
    online = [p for p in packs if p.get("status") == "online"]
    detail = (f"key accepted; {len(online)} active resource pack(s)" if packs
              else "key accepted; no resource packs (pay-as-you-go balance, or none yet)")
    return {**row, "result": "ok", "detail": detail, "packs": packs}


# ---- CLI ------------------------------------------------------------------------------------

def _read_prompt(a: argparse.Namespace) -> str:
    if a.prompt_file:
        p = Path(a.prompt_file).expanduser()
        if not p.is_file():
            raise VPError("data", f"file not found: {p}")
        return p.read_text(encoding="utf-8")
    return a.prompt or ""


def _settings_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--model", default=DEFAULT_MODEL, choices=list(MODELS))
    p.add_argument("--duration", type=int, default=DEFAULT_DURATION, help="whole seconds")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--resolution", choices=("720p", "1080p", "4k"))
    g.add_argument("--mode", choices=list(MODE_TO_RESOLUTION), help="legacy names: std=720p, pro=1080p")
    p.add_argument("--aspect", help="text to video only: " + ", ".join(ASPECTS_WIDE))
    p.add_argument("--audio", action="store_true", help="kling-3.0: native sound (costs more)")
    p.add_argument("--hdr", action="store_true", help="kling-4.0 at 1080p/4k only")
    p.add_argument("--json", action="store_true")


def _input_args(p: argparse.ArgumentParser, required: bool) -> None:
    g = p.add_mutually_exclusive_group(required=required)
    g.add_argument("--prompt-file")
    g.add_argument("--prompt")
    p.add_argument("--image", help="a .jpg/.png picture: the clip starts from it")
    p.add_argument("--out", required=required, help="<job>/clips/<name>.mp4")


def _settings(a: argparse.Namespace) -> dict[str, Any]:
    return settings_for(a.model, a.duration, a.resolution, a.mode, a.aspect, a.audio, a.hdr,
                        image=bool(getattr(a, "image", None)))


def _emit(res: Any, as_json: bool, lines: list[str]) -> None:
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        for ln in lines:
            print(ln)


def _line(p: dict[str, Any]) -> str:
    sound = {"included": "sound as the model makes it", "native": "with sound",
             "off": "no sound"}[p["audio"]]
    return (f"{p['model']}, {p['duration_s']} s, {p['resolution']}"
            + (" HDR" if p["hdr"] else "") + f", {sound}: ≈ ${p['usd']:.3f} "
            f"(${p['usd_per_s']}/s; {p['units']:g} units)")


def main(argv: list[str] | None = None, *, opener: Any = None) -> int:
    ap = argparse.ArgumentParser(prog="vp kling", description="AI video clips with your Kling key")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("price", help="the price of a clip (no network); with --job: a quote")
    _settings_args(pr)
    pr.add_argument("--all", action="store_true", help="every model and resolution at 5 s")
    pr.add_argument("--job", help="the job folder: records the quote the person approves")
    _input_args(pr, required=False)
    ge = sub.add_parser("generate", help="one paid clip for an approved quote")
    ge.add_argument("job")
    ge.add_argument("--quote", required=True, help="quote_id from `vp kling price --job`")
    _settings_args(ge)
    _input_args(ge, required=True)
    ge.add_argument("--timeout", type=float, default=WAIT_DEFAULT_S,
                    help=f"seconds to wait for the clip (0..{WAIT_MAX_S}); later: `vp kling status`")
    ge.add_argument("--force", action="store_true", help="replace an existing file, pay again")
    st = sub.add_parser("status", help="a clip being made: ask Kling (free), download when ready")
    st.add_argument("job")
    st.add_argument("--out", required=True)
    st.add_argument("--wait", type=float, default=0, help="seconds to keep checking")
    st.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    def run() -> int:
        if a.cmd == "price":
            if a.all:
                rows = price_table()
                _emit(rows, a.json, [_line(r) for r in rows])
                return 0
            s = _settings(a)
            if a.job:
                if not (a.out and (a.prompt_file or a.prompt)):
                    raise VPError("data", "a quote needs --prompt-file (or --prompt) and --out")
                res = make_quote(a.job, s, _read_prompt(a), a.out, a.image)
                _emit(res, a.json, [_line(res), f"quote {res['quote_id']} — show this price, then "
                                                f"ask; generate only after the person's yes"])
                return 0
            res = price(s)
            _emit(res, a.json, [_line(res)])
            return 0
        if a.cmd == "generate":
            res = generate(a.job, a.quote, _settings(a), _read_prompt(a), a.out, a.image,
                           a.timeout, a.force, opener=opener)
            _emit(res, a.json, [f"{res['status']}: {res['file']}"
                                + (f" — {res['reason']}" if res.get("reason") else "")])
            return 0 if res["status"] in ("done", "processing") else 2
        res = status(a.job, a.out, a.wait, opener=opener)
        _emit(res, a.json, [f"{res['status']}: {res['file']}"
                            + (f" — {res['reason']}" if res.get("reason") else "")])
        return 0 if res["status"] in ("done", "processing") else 2

    try:
        return run()
    except UserInputRequired as e:
        note_failure(e, "user_input")
        print(f"REFUSED {e.message}")
        return RC_USER_INPUT
    except (keystore.NeedKey, NeedCredits, NeedPlan) as e:
        note_failure(e, e.code.split(":", 1)[0].lower())
        print(e.code + " — " + e.msg.split(" — ", 1)[-1])
        return 2
    except VPError as e:
        note_failure(e)
        print(f"ERROR {e}")
        return 3 if e.kind == "internal" else 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
