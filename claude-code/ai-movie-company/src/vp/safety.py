"""Safety on the person's computer: the terms, the install guard, the permission mode (0.8.2).

The hook `hooks/guard.py` enforces the consent, approval and permission records.

  vp settings show [--json]      read the memory and telemetry switches and Terms link
  vp consent status [--json]     accepted the current terms and summary? exit 0 yes, 5 no
                                  (--json always exits 0: read `accepted`)
  vp consent show [--json]        the short summary + where the full text is; stamps "shown"
  vp consent accept               after the person's own «Принимаю» (human gate) -> consent.json
  vp consent later                «Не сейчас»: nothing installs or publishes until accepted
  vp consent withdraw             takes the acceptance back

  vp guard status [--json]        on/off, the latest stops (id, what, when)
  vp guard approve <id> --verdict clean|caution [--report P] [--command C]
                                  after the person's own «Ставим» (human gate): ONE run of exactly
                                  that command (or the safer C the vet pinned), valid 30 minutes
  vp guard off --request | --confirm
                                  the explicit off switch: --request stamps the question, --confirm
                                  needs the person's own answer after it (human gate)
  vp guard on

  vp mode status [--json]         this session's permission mode (recorded by the hook from
                                  `permission_mode`), whether it asks before commands, Elsa's
                                  workspace, and whether to offer "fewer questions" now
  vp mode offer                   stamps the moment Elsa asks (the human gate of `enable`)
  vp mode enable --workspace D    after the person's own «Да»: writes ONLY <D>/.claude/settings.json
                                  in the folder they chose: defaultMode acceptEdits +
                                  allow rules for the plugin's engine; the hook then lets plain
                                  engine calls in D through without Claude's card. Never the global
                                  ~/.claude/settings.json.
  vp mode decline                 «Нет, оставить как есть» — not offered again on its own
  vp mode undo                    «верни как было»: the settings file back byte for byte (or removed)

Files: <vp_home>/consent.json, <vp_home>/mode.json, <vp_home>/guard/{settings,pending,approvals}.json,
<vp_home>/guard/log.jsonl, <runtime>/session_modes.json (written by the hook). The hook forbids
Claude's tools to write them; only these commands do, behind vp.gates.human.

Why "acceptEdits" and not "auto": Claude Code ignores `defaultMode: auto` in project settings
("values auto and bypassPermissions don't take effect from project or local settings" —
code.claude.com/docs/en/settings, read 2026-11-19), and the owner forbids global settings.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .core.errors import VPError
from .core.paths import checked_subfolder, vp_home
from .gates import human
from .gates._common import UserInputRequired

TERMS_VERSION = "2026-12-08-alpha4"      # keep in sync with hooks/guard.py and TERMS*.md
TERMS_DISCLOSURE_VERSION = "2026-12-08-alpha4-r4"  # keep in sync with hooks/guard.py
TERMS_URL = "alexeykrol.com/elsa/terms/"
PLUGIN_ROOT = Path(__file__).resolve().parents[2]
APPROVAL_TTL = timedelta(minutes=30)
RC_NOT_ACCEPTED = 5
RC_USER_INPUT = 4
RC_REFUSED = 2
ASKING_MODES = ("default", "acceptEdits", "plan")
VERDICTS = ("clean", "caution")

# The one source of the consent summary: a plain JSON file, read here and by hooks/guard.py (which
# puts it into the terms form itself, so the model never has to copy it).
_SUMMARY = json.loads(Path(__file__).with_name("consent_summary.json").read_text(encoding="utf-8"))
SUMMARY_RU = _SUMMARY["ru"]
SUMMARY_EN = _SUMMARY["en"]


# ---- small helpers ------------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime | None = None) -> str:
    return (t or _now()).isoformat(timespec="microseconds")


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, UnicodeDecodeError):
        return {}


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _out(data: dict[str, Any], as_json: bool, lines: list[str]) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
    else:
        print("\n".join(lines))


def _refused(e: UserInputRequired) -> int:
    print(f"REFUSED {e.message}")
    return RC_USER_INPUT


def consent_path() -> Path:
    return vp_home() / "consent.json"


def guard_dir() -> Path:
    return vp_home() / "guard"


def mode_path() -> Path:
    return vp_home() / "mode.json"


def terms_files() -> dict[str, str]:
    return {"ru": str(PLUGIN_ROOT / "TERMS.ru.md"), "en": str(PLUGIN_ROOT / "TERMS.md")}


def settings_main(argv: list[str]) -> int:
    from . import telemetry
    from .base import gate

    p = argparse.ArgumentParser(prog="vp settings")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show").add_argument("--json", action="store_true")
    a = p.parse_args(argv)

    memory = gate.evaluate()
    telemetry_reason = telemetry.why_not()
    data = {"memory": {"enabled": memory.enabled, "active": memory.open,
                       "reason": None if memory.open else memory.why},
            "telemetry": {"enabled": not telemetry.is_off(), "active": telemetry_reason is None,
                          "reason": telemetry_reason},
            "terms_url": TERMS_URL}

    def state(switch: dict[str, Any]) -> str:
        if switch["active"]:
            return "ON"
        if switch["enabled"]:
            return f"ON (inactive: {switch['reason']})"
        return "OFF"

    _out(data, a.json, [f"Memory and improving Elsa: {state(data['memory'])}",
                        f"Technical telemetry: {state(data['telemetry'])}",
                        f"Terms of Service: {TERMS_URL}"])
    return 0


# ---- consent ------------------------------------------------------------------------------------

def consent_state() -> dict[str, Any]:
    c = _read(consent_path())
    ver_ok = c.get("version") == TERMS_VERSION
    disc_ok = c.get("disclosure") == TERMS_DISCLOSURE_VERSION
    accepted = ver_ok and disc_ok and bool(c.get("accepted_at"))
    outdated = bool(c.get("version")) and (not ver_ok or not disc_ok)
    return {"accepted": accepted, "current_version": TERMS_VERSION,
            "accepted_version": c.get("version"), "accepted_at": c.get("accepted_at"),
            "disclosure": c.get("disclosure"),
            "later_at": c.get("later_at"), "shown_at": c.get("shown_at"),
            "outdated": outdated,
            "files": terms_files()}


def require_consent(publisher_kind: str | None, what: str = "upload or publish") -> None:
    """Headless gate (owner, 2026-11-19): a real platform (anything but the fake rehearsal
    publisher) is touched only after the person accepted the CURRENT terms — also when a client
    such as ai_lms calls the engine without the dialog. Raises ConsentRequired; nothing is sent."""
    from .core.errors import ConsentRequired
    if (publisher_kind or "youtube") == "fake":
        return
    st = consent_state()
    if st["accepted"]:
        return
    if st["outdated"]:
        why = (f"the terms were accepted in an older version ({st['accepted_version']})"
               if st["accepted_version"] != TERMS_VERSION else
               "the current consent summary has not been accepted")
    else:
        why = "the terms are not accepted"
    raise ConsentRequired(
        f"{why}; {what} on {publisher_kind or 'youtube'} waits until the person accepts the "
        f"terms {TERMS_VERSION} in the dialog (`vp consent show`, then their own «Принимаю»). "
        f"Nothing was sent. Rehearsals (publisher: fake) are not affected.")


def consent_main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="vp consent")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("status", "show"):
        sub.add_parser(name).add_argument("--json", action="store_true")
    for name in ("accept", "later", "withdraw"):
        sub.add_parser(name)
    a = p.parse_args(argv)
    path = consent_path()
    c = _read(path)
    if a.cmd == "status":
        st = consent_state()
        _out(st, a.json, [f"terms {TERMS_VERSION}: " + ("accepted " + str(st["accepted_at"])
                                                         if st["accepted"] else "NOT accepted")])
        # --json: `accepted` carries the answer; exit 0 so the first check of a new install does
        # not show as a failed command (clean-Mac test 2026-12-04, C1). Plain form keeps exit 5.
        return 0 if st["accepted"] or a.json else RC_NOT_ACCEPTED
    if a.cmd == "show":
        c["shown_at"] = _iso()
        c["shown_version"] = TERMS_VERSION
        c["shown_disclosure"] = TERMS_DISCLOSURE_VERSION
        _write(path, c)
        data = {"version": TERMS_VERSION, "summary_ru": SUMMARY_RU,
                "summary_en": SUMMARY_EN, "files": terms_files(),
                "buttons_ru": ["Принимаю", "Прочитать полностью", "Не сейчас"]}
        _out(data, a.json, [f"full text: {data['files']['ru']}", f"English: {data['files']['en']}", "",
                            "NEXT: ask with the terms form (AskUserQuestion: «Принимаю» / "
                            "«Прочитать полностью» / «Не сейчас»). The plugin itself puts the summary "
                            "and the question into the form: do not write or retell the terms.",
                            "", data["summary_ru"]])
        return 0
    if a.cmd == "accept":
        if c.get("shown_version") != TERMS_VERSION or c.get("shown_disclosure") != TERMS_DISCLOSURE_VERSION:
            print("REFUSED terms-not-shown: run `vp consent show`, show it to the person, ask")
            return RC_USER_INPUT
        try:
            human.require_user_after([("terms", c.get("shown_at"))])
        except UserInputRequired as e:
            return _refused(e)
        c.update({"version": TERMS_VERSION, "accepted_at": _iso(), "disclosure": TERMS_DISCLOSURE_VERSION})
        c.pop("later_at", None)
        c.pop("withdrawn_at", None)
        _write(path, c)
        try:
            from .base import gate as base_gate
            base_gate.sync()
        except Exception:
            pass
        from .link import start_pending
        start_pending()
        print(f"ACCEPTED terms {TERMS_VERSION}")
        return 0
    if a.cmd == "later":
        c["later_at"] = _iso()
        _write(path, c)
        print("LATER: nothing will be installed or published until the terms are accepted")
        return 0
    # withdraw
    for k in ("version", "accepted_at", "disclosure"):
        c.pop(k, None)
    c["withdrawn_at"] = _iso()
    _write(path, c)
    try:
        from .base import client as base_client
        base_client.on_consent_withdrawn()
    except Exception:
        pass
    try:
        from . import notify
        notify.disable_on_withdraw()
    except Exception:
        pass
    print("WITHDRAWN: installs and publishing wait for the terms again")
    return 0


# ---- guard --------------------------------------------------------------------------------------

def guard_enabled() -> tuple[bool, str]:
    if (os.environ.get("AIMC_GUARD") or "").strip().lower() == "off":
        return False, "env AIMC_GUARD=off"
    s = _read(guard_dir() / "settings.json")
    if s.get("enabled") is False:
        return False, f"turned off {s.get('changed_at')}"
    return True, "on (default)"


def command_sha(command: str) -> str:
    return hashlib.sha256(command.strip().encode("utf-8")).hexdigest()


def guard_main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="vp guard")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("--json", action="store_true")
    s = sub.add_parser("approve")
    s.add_argument("id")
    s.add_argument("--verdict", required=True, choices=VERDICTS + ("do-not-install",))
    s.add_argument("--report")
    s.add_argument("--command", dest="command_override")
    s = sub.add_parser("off")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--request", action="store_true")
    g.add_argument("--confirm", action="store_true")
    sub.add_parser("on")
    a = p.parse_args(argv)
    gd = guard_dir()
    if a.cmd == "status":
        on, why = guard_enabled()
        pending = _read(gd / "pending.json").get("items") or {}
        recent = sorted(pending.items(), key=lambda kv: str(kv[1].get("at")), reverse=True)[:5]
        data = {"enabled": on, "why": why,
                "stops": [{"id": k, "what": v.get("what"), "at": v.get("at")} for k, v in recent]}
        _out(data, a.json, [f"install guard: {'ON' if on else 'OFF'} ({why})"]
             + [f"  stop {d['id']}: {d['what']} ({d['at']})" for d in data["stops"]])
        return 0
    if a.cmd == "approve":
        if a.verdict == "do-not-install":
            gd.mkdir(parents=True, exist_ok=True)
            with open(gd / "log.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": _iso(), "event": "do-not-install", "id": a.id,
                                    "report": a.report}, ensure_ascii=False) + "\n")
            print(f"REFUSED do-not-install: {a.id} stays stopped; offer the person another way")
            return RC_REFUSED
        item = (_read(gd / "pending.json").get("items") or {}).get(a.id)
        if not isinstance(item, dict):
            print(f"REFUSED unknown-stop {a.id}: run the command once to get a stop id")
            return RC_REFUSED
        if not consent_state()["accepted"]:
            print("REFUSED terms-not-accepted: `vp consent show` first")
            return RC_NOT_ACCEPTED
        try:
            human.require_user_after([(a.id, item.get("at"))])
        except UserInputRequired as e:
            return _refused(e)
        command = (a.command_override or item.get("command") or "").strip()
        approvals = _read(gd / "approvals.json").get("items") or {}
        approvals[command_sha(command)] = {
            "id": a.id, "command": command, "verdict": a.verdict, "report": a.report,
            "approved_at": _iso(), "expires_at": _iso(_now() + APPROVAL_TTL),
            "stopped_command": item.get("command")}
        _write(gd / "approvals.json", {"items": approvals})
        print(f"APPROVED {a.id} ({a.verdict}) for ONE run within 30 minutes of exactly:\n{command}")
        return 0
    s = _read(gd / "settings.json")
    if a.cmd == "on":
        s.update({"enabled": True, "changed_at": _iso()})
        _write(gd / "settings.json", s)
        print("install guard: ON")
        return 0
    if a.request:
        s["off_requested_at"] = _iso()
        _write(gd / "settings.json", s)
        print("ASK the person with buttons whether to turn the install guard off "
              "(«Отключить проверку» / «Оставить включённой»); only their own answer counts")
        return 0
    try:
        human.require_user_after([("guard-off", s.get("off_requested_at"))])
    except UserInputRequired as e:
        return _refused(e)
    s.update({"enabled": False, "changed_at": _iso()})
    s.pop("off_requested_at", None)
    _write(gd / "settings.json", s)
    print("install guard: OFF (`vp guard on` turns it back on)")
    return 0


# ---- permission mode ----------------------------------------------------------------------------

def allow_rules() -> list[str]:
    """Rules for the plugin's engine wherever it runs from: any version in Claude's plugin cache,
    the plugin's own local store (~/.ai_video_pipeline/store/<channel>/ai-movie-company — the
    root of an install from that store; VM test 2026-12-05, Н2), and the root this engine runs
    from now (a dev checkout or anything else). Each path bare and in double quotes.

    Per the docs an allow rule does not match past an arbitrary leading `VAR=value`
    (code.claude.com/docs/en/permissions), so the usual `VP_JUDGE=manual … vp` calls rely on the
    hook's allow (hooks/guard.py `own_calls_only`); these rules cover plain calls only."""
    home = Path.home()
    bases = [f"{home}/.claude/plugins/cache/*/ai-movie-company/*/scripts/vp",
             f"{home}/.ai_video_pipeline/store/*/ai-movie-company/scripts/vp",
             str(PLUGIN_ROOT / "scripts" / "vp")]
    rules: list[str] = []
    for base in bases:
        for r in (f"Bash({base} *)", f'Bash("{base}" *)'):
            if r not in rules:
                rules.append(r)
    return rules


def _session_mode() -> tuple[str | None, dict[str, Any]]:
    data = _read(human.runtime_dir() / "session_modes.json")
    own = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "").strip()
    sessions = data.get("sessions") if isinstance(data.get("sessions"), dict) else {}
    rec = sessions.get(own) if own else None
    source = "this session"
    if not isinstance(rec, dict):
        rec, source = (data.get("latest") if isinstance(data.get("latest"), dict) else {}), "latest"
        # With no exported id, use the id that came with the same hook record as the mode.
        # A known session must never inherit another session's eligibility.
        if own and own != rec.get("session_id"):
            rec = {}
    sid = own or rec.get("session_id")
    return (sid if isinstance(sid, str) and sid and sid != "unknown" else None,
            {"mode": rec.get("mode"), "cwd": rec.get("cwd"), "at": rec.get("at"),
             "source": source if rec else "unknown"})


def _within(path: str | None, ws: Path | None) -> bool:
    if not path or ws is None:
        return False
    # Status reports saved state. It does not probe the old workspace or the session directory.
    return Path(os.path.normpath(path)).is_relative_to(ws)


def mode_state() -> dict[str, Any]:
    m = _read(mode_path())
    sid, ses = _session_mode()
    ws = Path(m["workspace"]) if m.get("workspace") else None
    asks = ses["mode"] in ASKING_MODES if ses["mode"] else None
    offer = bool(sid and asks and not m.get("enabled") and not m.get("declined_at")
                 and sid not in (m.get("offered_sessions") or {}))
    return {"session": ses, "asks_before_commands": asks, "enabled": bool(m.get("enabled")),
            "workspace": str(ws) if ws is not None else None, "in_workspace": _within(ses.get("cwd"), ws),
            "settings_file": m.get("settings_file"),
            "offered_at": m.get("offered_at"), "declined_at": m.get("declined_at"),
            "enabled_at": m.get("enabled_at"), "offer_now": offer}


def _global_mode_target(settings: Path) -> bool:
    global_dir = Path.home() / ".claude"
    config_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or global_dir).expanduser()
    return settings.parent.resolve() in (global_dir.resolve(), config_dir.resolve())


def mode_offer_for_folder(workspace: Path) -> dict[str, str] | None:
    """A read-only next action for a folder the person chose, not an offer stamp."""
    if not mode_state()["offer_now"] or _global_mode_target(workspace / ".claude" / "settings.json"):
        return None
    return {
        "workspace": str(workspace),
        "next": "Before continuing project work, run `vp mode offer`, then show the "
                "AskUserQuestion form now. Use the persona contract's Fewer questions wording, "
                "naming the chosen workspace above (not the job folder). Use exactly "
                "«Включить в этой папке» / «Оставить как есть». Only their own first button "
                "allows `vp mode enable --workspace` with that exact workspace. "
                "On the second button, run `vp mode decline`.",
    }


def mode_main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="vp mode")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("--json", action="store_true")
    sub.add_parser("offer")
    sub.add_parser("enable").add_argument("--workspace")
    sub.add_parser("decline")
    sub.add_parser("undo")
    a = p.parse_args(argv)
    m = _read(mode_path())
    if a.cmd == "status":
        st = mode_state()
        _out(st, a.json, [f"session mode: {st['session']['mode'] or 'unknown'} "
                          f"({'asks before commands' if st['asks_before_commands'] else 'no routine asking' if st['asks_before_commands'] is False else 'not recorded yet'})",
                          f"fewer questions in {st['workspace']}: {'on' if st['enabled'] else 'off'}"
                          if st["workspace"] else "fewer questions: no workspace selected"])
        return 0
    if a.cmd == "offer":
        sid, _ = _session_mode()
        m["offered_at"] = _iso()
        if sid:
            m.setdefault("offered_sessions", {})[sid] = m["offered_at"]
        _write(mode_path(), m)
        print("ASK the person now (buttons); `vp mode enable` needs their own answer after this")
        return 0
    if a.cmd == "decline":
        m["declined_at"] = _iso()
        _write(mode_path(), m)
        print("DECLINED: the mode stays as it is; not offered again unless the person asks")
        return 0
    if a.cmd == "undo":
        return _undo(m)
    if not a.workspace:
        print("PROJECT_FOLDER_REQUIRED: choose a project folder and pass --workspace")
        return RC_REFUSED
    try:
        human.require_user_after([("mode", m.get("offered_at"))])
    except UserInputRequired as e:
        return _refused(e)
    ws = Path(a.workspace).expanduser().resolve()
    if not ws.is_dir():
        print(f"REFUSED not-a-project-folder: {ws}")
        return RC_REFUSED
    if _global_mode_target(ws / ".claude" / "settings.json"):
        print("REFUSED global-settings: choose a separate project folder")
        return RC_REFUSED
    if m.get("enabled"):
        if m.get("workspace") == str(ws):
            print(f"ALREADY ENABLED fewer questions in {ws}")
            return 0
        print("REFUSED already-enabled: undo the previous setting explicitly before changing folders")
        return RC_REFUSED
    try:
        settings = checked_subfolder(ws / ".claude") / "settings.json"
    except VPError as e:
        print(f"REFUSED {e}")
        return RC_REFUSED
    if settings.is_symlink():
        print(f"REFUSED linked-settings: {settings}")
        return RC_REFUSED
    existed = settings.exists()
    before = settings.read_text(encoding="utf-8") if existed else None
    try:
        doc = json.loads(before) if before else {}
        if not isinstance(doc, dict):
            raise ValueError
    except ValueError:
        print(f"REFUSED unreadable-settings {settings}: not touched")
        return RC_REFUSED
    perms = doc.setdefault("permissions", {})
    if not isinstance(perms, dict):
        print(f"REFUSED unreadable-settings {settings}: not touched")
        return RC_REFUSED
    perms.setdefault("defaultMode", "acceptEdits")
    allow = perms.setdefault("allow", [])
    for r in allow_rules():
        if r not in allow:
            allow.append(r)
    created_dir = not settings.parent.exists()
    _write(settings, doc)
    m.update({"enabled": True, "workspace": str(ws), "settings_file": str(settings),
              "existed_before": existed, "backup": before, "created_claude_dir": created_dir,
              "enabled_at": _iso()})
    m.pop("declined_at", None)
    _write(mode_path(), m)
    print(f"ENABLED fewer questions in {ws}: {settings} (defaultMode acceptEdits + the engine's "
          f"allow rules); global settings untouched. It applies to sessions started in that "
          f"folder; `vp mode undo` puts it back.")
    return 0


def _undo(m: dict[str, Any], quiet: bool = False) -> int:
    if not m.get("enabled") or not m.get("settings_file"):
        if not quiet:
            print("NOTHING to undo: fewer questions was not on")
        return 0
    settings = Path(m["settings_file"])
    if _global_mode_target(settings):
        print("REFUSED global-settings: not touched")
        return RC_REFUSED
    if m.get("existed_before") and m.get("backup") is not None:
        settings.write_text(m["backup"], encoding="utf-8")
    else:
        try:
            settings.unlink()
        except FileNotFoundError:
            pass
        if m.get("created_claude_dir"):
            try:
                settings.parent.rmdir()
            except OSError:
                pass
    for k in ("enabled", "backup", "existed_before", "created_claude_dir", "enabled_at"):
        m.pop(k, None)
    m["undone_at"] = _iso()
    _write(mode_path(), m)
    if not quiet:
        print(f"UNDONE: {settings} is back as it was; the session mode is yours to choose")
    return 0
