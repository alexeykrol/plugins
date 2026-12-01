#!/usr/bin/env python3
"""Download Instagram SAVED posts with gallery-dl (private venv), gently and resumably.

Instagram does not expose WHEN a post was saved. So:
- --days N filters by the post's PUBLISH date, among the --scan most recently saved posts;
- --new-only is exact: posts not downloaded before (gallery-dl archive), stops at the first
  run of already-downloaded items.

Output: progress lines "@@PROGRESS {...}" and a final "@@DONE {...}" on stdout
(also appended to <output>/.saved2md/last-fetch.log).

Exit codes: 0 ok, 2 not configured / not set up, 10 Instagram login problem (terminal),
11 rate limited (wait), 12 network failure, 13 other failure.
A failure is never reported as "0 posts": @@DONE carries status "failed" and the reason.
"""
import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import s2m_common as c  # noqa: E402

ABORT_AFTER = 10  # --new-only: stop after this many consecutive already-downloaded files

EXIT = {"auth": 10, "cookies": 10, "challenge": 10, "rate_limit": 11, "network": 12, "unknown": 13}

# (kind, patterns) in priority order; matched case-insensitively against gallery-dl error lines.
_RULES = [
    ("challenge", ("redirect to challenge page", "/challenge/", "checkpoint_required")),
    ("auth", (
        "redirect to login page", "/accounts/login/", "authrequired", "account credentials required",
        "authenticated cookies", "authorizationerror", "login required", "401 unauthorized",
        "403 forbidden", "redirect to home page",
    )),
    ("rate_limit", (re.compile(r"\b429\b"), "too many requests", "please wait a few minutes",
                    "rate limit")),
    ("network", (
        "connectionerror", "max retries exceeded", "failed to establish", "name or service not known",
        "nodename nor servname", "temporary failure in name resolution", "nameresolutionerror",
        "timed out", "readtimeout", "connecttimeout", "connection reset", "connection aborted",
        "network is unreachable", "unable to download data", "sslerror", "remote end closed",
    )),
]
_COOKIE_FATAL = ("database is locked", "operation not permitted")


def _hit(pattern, hay):
    return bool(pattern.search(hay)) if hasattr(pattern, "search") else pattern in hay


MESSAGES = {
    "cookies": ("Could not read Instagram cookies from the browser. Make sure the chosen browser is "
                "installed and you are logged in to instagram.com there. Firefox: close it and retry if "
                "its profile is locked. Chrome/Edge/Brave: allow keychain access when macOS asks. "
                "Safari: give the app running Claude Full Disk Access in System Settings."),
    "challenge": ("Instagram asks to confirm the account (security check). Open instagram.com in the "
                  "browser, complete the check, then try again later. Do not retry right away."),
    "auth": ("Not logged in to Instagram in that browser (or the session expired). Open instagram.com "
             "in the chosen browser, log in, then run again. Also check the username in settings."),
    "rate_limit": ("Instagram is rate-limiting requests (HTTP 429). Stop for now and try again in a "
                   "few hours. Already downloaded posts are kept; the next run resumes."),
    "network": ("Network failure while talking to Instagram. This is not 'no posts': check the "
                "internet connection and run again; downloaded posts are kept."),
    "unknown": "gallery-dl failed. See 'details'. Downloaded posts are kept; the next run resumes.",
}


def classify_failure(returncode, stderr_text):
    """Classify a gallery-dl run. Returns None if the run is clean, else a dict:
    {"kind", "terminal", "message", "details"}. kind "partial" = some files failed, run usable."""
    lines = (stderr_text or "").splitlines()
    low = [ln.lower() for ln in lines]
    error_lines = [ln for ln, lo in zip(lines, low) if "[error]" in lo]
    if returncode == 0 and not error_lines:
        return None
    cookie_lines = [ln for ln, lo in zip(lines, low)
                    if "cookies:" in lo and ("[warning]" in lo or "[error]" in lo)
                    and "will expire" not in lo]
    every = "\n".join(low)
    details = "\n".join((cookie_lines + error_lines)[-5:] or lines[-5:])
    if cookie_lines or any(p in every for p in _COOKIE_FATAL):
        return {"kind": "cookies", "terminal": True, "message": MESSAGES["cookies"],
                "details": details}
    hay = "\n".join(lo for lo in low if "[error]" in lo) or "\n".join(low[-20:])
    for kind, pats in _RULES:
        if any(_hit(p, hay) for p in pats):
            return {"kind": kind, "terminal": True, "message": MESSAGES[kind], "details": details}
    if error_lines and all("failed to download" in lo for lo in low if "[error]" in lo):
        return {"kind": "partial", "terminal": False,
                "message": "Some files could not be downloaded; the rest are fine.",
                "details": details}
    return {"kind": "unknown", "terminal": True, "message": MESSAGES["unknown"], "details": details}


def days_filter(days, now=None):
    """gallery-dl --filter expression: post published within the last N days (UTC)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is not None:
        now = now.astimezone(dt.timezone.utc).replace(tzinfo=None)
    since = now - dt.timedelta(days=days)
    return "date >= datetime(%d, %d, %d, %d, %d, %d)" % (
        since.year, since.month, since.day, since.hour, since.minute, since.second), since


def gallery_dl_config(cfg):
    return {
        "extractor": {
            "base-directory": str(c.media_dir(cfg)) + "/",
            "archive": str(c.archive_path(cfg)),
            "sleep-request": [2.0, 4.0],
            "retries": 4,
            "timeout": 30.0,
            "instagram": {
                # "merged": take the direct video file. True would first try a DASH
                # stream through yt-dlp, which is not installed, and log an error.
                "videos": "merged",
                "directory": ["{post_shortcode}"],
                "filename": "{post_shortcode}_{num}.{extension}",
                "postprocessors": [
                    {"name": "metadata", "mode": "json"},
                    {
                        "name": "metadata",
                        "mode": "custom",
                        "filename": "caption.txt",
                        "content-format": ("{description}\n\n---\nURL: {post_url}\n"
                                           "User: {username} ({fullname})\nDate: {date}\n"),
                    },
                ],
            },
        },
        "output": {"mode": "pipe", "log": "[{name}][{levelname}] {message}"},
        "downloader": {"http": {"rate": None}},
    }


def build_command(cfg, conf_file, start, end, filter_expr=None, new_only=False):
    cmd = [str(c.gallery_dl_bin()), "--config-ignore", "-c", str(conf_file),
           "--cookies-from-browser", "%s/.instagram.com" % cfg["browser"],
           "--post-range", "%d-%d" % (start, end)]
    if filter_expr:
        cmd += ["--filter", filter_expr]
    if new_only:
        cmd += ["-A", str(ABORT_AFTER)]
    cmd.append("https://www.instagram.com/%s/saved/" % cfg["instagram_user"])
    return cmd


class Log:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(str(path), "w", encoding="utf-8")

    def emit(self, tag, obj):
        c.emit(tag, obj)
        self.fh.write("@@%s %s\n" % (tag, json.dumps(obj, ensure_ascii=False)))
        self.fh.flush()


def run_window(cmd, media_root, log, state):
    """Run one gallery-dl window; returns (returncode, stderr_text, downloaded, skipped)."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", bufsize=1)
    err_lines = []

    def read_err():
        for ln in proc.stderr:
            err_lines.append(ln.rstrip("\n"))
            low = ln.lower()
            if "waiting" in low or "429" in low:
                log.emit("PROGRESS", {"event": "waiting", "message": ln.strip()[:200]})

    t = threading.Thread(target=read_err, daemon=True)
    t.start()
    downloaded = skipped = 0
    for ln in proc.stdout:
        ln = ln.rstrip("\n")
        if not ln:
            continue
        is_skip = ln.startswith("# ")
        path = Path(ln[2:] if is_skip else ln)
        try:
            rel = path.resolve().relative_to(media_root.resolve())
            shortcode = rel.parts[0]
        except (ValueError, IndexError, OSError):
            continue
        if is_skip:
            skipped += 1
            state["skipped_posts"].add(shortcode)
            continue
        downloaded += 1
        if shortcode not in state["new_posts"]:
            state["new_posts"].append(shortcode)
            log.emit("PROGRESS", {"event": "post", "shortcode": shortcode,
                                  "new_total": len(state["new_posts"])})
    rc = proc.wait()
    t.join(timeout=10)
    return rc, "\n".join(err_lines), downloaded, skipped


def main(argv=None):
    ap = argparse.ArgumentParser(description="Download Instagram saved posts")
    ap.add_argument("--days", type=float, help="posts published within the last N days (UTC)")
    ap.add_argument("--new-only", action="store_true", help="only posts not downloaded before")
    ap.add_argument("--scan", type=int, help="look at most at M most recently saved posts")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, do not download")
    args = ap.parse_args(argv)

    cfg = c.load_config()
    missing = [k for k in ("instagram_user", "browser") if not cfg.get(k)]
    if missing:
        c.emit("DONE", {"status": "failed", "error": {"kind": "not_configured", "missing": missing,
               "message": "Run setup.py with --user and --browser first."}, "new_posts": []})
        return 2
    scan = int(args.scan or cfg.get("scan_limit") or 200)
    batch = max(1, int(cfg.get("batch_size") or 50))
    pause = max(0, int(cfg.get("batch_pause") if cfg.get("batch_pause") is not None else 20))
    filter_expr, since = (None, None)
    if args.days is not None:
        if args.days <= 0:
            c.emit("DONE", {"status": "failed", "error": {"kind": "bad_argument",
                   "message": "--days must be > 0"}, "new_posts": []})
            return 2
        filter_expr, since = days_filter(args.days)

    wd = c.work_dir(cfg)
    conf_file = wd / "gallery-dl.json"
    windows = [(s, min(s + batch - 1, scan)) for s in range(1, scan + 1, batch)]
    plan = {
        "event": "start", "user": cfg["instagram_user"], "browser": cfg["browser"],
        "scan": scan, "days": args.days, "since_utc": since.isoformat() + "Z" if since else None,
        "new_only": args.new_only, "windows": len(windows), "output_dir": str(c.output_dir(cfg)),
    }
    if args.dry_run:
        plan["commands"] = [build_command(cfg, conf_file, s, e, filter_expr, args.new_only)
                            for s, e in windows]
        plan["gallery_dl_config"] = gallery_dl_config(cfg)
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    if not c.gallery_dl_bin().exists():
        c.emit("DONE", {"status": "failed", "error": {"kind": "not_set_up",
               "message": "gallery-dl is not installed. Run setup.py first."}, "new_posts": []})
        return 2

    c.media_dir(cfg).mkdir(parents=True, exist_ok=True)
    conf_file.write_text(json.dumps(gallery_dl_config(cfg), indent=2), encoding="utf-8")
    log = Log(wd / "last-fetch.log")
    log.emit("PROGRESS", plan)

    state = {"new_posts": [], "skipped_posts": set()}
    errors, failure = [], None
    for i, (s, e) in enumerate(windows, 1):
        log.emit("PROGRESS", {"event": "window", "window": i, "of": len(windows),
                              "range": "%d-%d" % (s, e)})
        cmd = build_command(cfg, conf_file, s, e, filter_expr, args.new_only)
        rc, err, downloaded, skipped = run_window(cmd, c.media_dir(cfg), log, state)
        verdict = classify_failure(rc, err)
        if verdict and verdict["terminal"]:
            failure = verdict
            break
        if verdict:
            errors.append(verdict)
        if args.new_only and downloaded == 0 and skipped > 0:
            break  # reached posts downloaded earlier: nothing newer is left
        if downloaded == 0 and skipped == 0 and not filter_expr:
            break  # end of the saved feed
        if i < len(windows) and pause:
            log.emit("PROGRESS", {"event": "pause", "seconds": pause})
            time.sleep(pause)

    done = {
        "status": "failed" if failure else "ok",
        "new_posts": state["new_posts"],
        "skipped": len(state["skipped_posts"]),
        # "only new" means only new: posts met again on the way are not handed back.
        "already_downloaded": ([] if args.new_only else
                               sorted(state["skipped_posts"] - set(state["new_posts"]))),
        "errors": [{"kind": v["kind"], "message": v["message"], "details": v["details"]}
                   for v in errors],
        "output_dir": str(c.output_dir(cfg)),
    }
    if failure:
        done["error"] = {"kind": failure["kind"], "message": failure["message"],
                         "details": failure["details"]}
    log.emit("DONE", done)
    return EXIT.get(failure["kind"], 13) if failure else 0


if __name__ == "__main__":
    sys.exit(main())
