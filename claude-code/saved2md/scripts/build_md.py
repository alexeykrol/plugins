#!/usr/bin/env python3
"""Build one Markdown file per downloaded post.

    build_md.py SHORTCODE [SHORTCODE ...]   build/refresh these posts
    build_md.py --all                       build/refresh every downloaded post
    build_md.py --pending                   JSON list of md files Claude still has to fill,
                                            with every photo and video frame of each post

File: <output_dir>/<YYYY-MM-DD>_<shortcode>.md (date = publish date, UTC).
Sections "Text on images" and "What's in the images" start with the placeholder
<!-- saved2md:claude-fill --> and are filled by Claude. Rebuilding never overwrites a section
Claude already filled (placeholder gone); only front matter, caption, transcript and media
are refreshed. Extra sections added by hand are kept.
"""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import s2m_common as c  # noqa: E402

PH = c.PLACEHOLDER
FILL_SECTIONS = ("Text on images", "What's in the images")
ORDER = ("Caption", "Transcript") + FILL_SECTIONS + ("Media",)
MAX_IMAGES = 0  # 0 = every photo and video frame; a long carousel must be read in full


def yq(value):
    """YAML-safe scalar (JSON strings are valid YAML double-quoted strings)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if value is None:
        return '""'
    return json.dumps(str(value), ensure_ascii=False)


def parse_date(value):
    if not value:
        return None
    s = str(value).replace("T", " ").rstrip("Z")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s[:26], fmt)
        except ValueError:
            continue
    return None


def escape_md_block(text):
    """Keep user text from creating headings that would break section parsing."""
    lines = []
    for ln in text.splitlines():
        lines.append("\\" + ln if ln.lstrip().startswith("#") else ln)
    return "\n".join(lines).strip()


def split_sections(md_text):
    """Return (front_matter_and_title, {heading: body}, [heading order])."""
    parts = re.split(r"(?m)^## (.+)$", md_text)
    head = parts[0]
    sections, order = {}, []
    for i in range(1, len(parts) - 1, 2):
        name = parts[i].strip()
        sections[name] = parts[i + 1].strip("\n")
        order.append(name)
    return head, sections, order


def existing_front_value(head, key):
    m = re.search(r"(?m)^%s:\s*(.+)$" % re.escape(key), head)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return m.group(1).strip()


def md_path_for(cfg, post_dir, meta):
    date = parse_date(meta.get("date") or meta.get("post_date"))
    day = date.strftime("%Y-%m-%d") if date else "undated"
    return c.output_dir(cfg) / ("%s_%s.md" % (day, post_dir.name))


def transcript_body(post_dir, has_video, key_found):
    if not has_video:
        return "_No video_"
    t = post_dir / "transcript.txt"
    if t.exists():
        body = t.read_text(encoding="utf-8").strip()
        return body if body else "_No speech_"
    return "_Not transcribed yet_" if key_found else "_Not transcribed: no OpenAI key_"


def render(cfg, post_dir, key_found, now=None):
    meta = c.load_meta(post_dir)
    files = c.media_files(post_dir)
    out_dir = c.output_dir(cfg)
    md_path = md_path_for(cfg, post_dir, meta)
    shortcode = meta.get("post_shortcode") or post_dir.name
    date = parse_date(meta.get("date") or meta.get("post_date"))
    username = meta.get("username") or ""
    fullname = meta.get("fullname") or ""
    url = meta.get("post_url") or "https://www.instagram.com/p/%s/" % shortcode
    has_video = bool(files["videos"])

    old_head, old_sections, old_order = "", {}, []
    if md_path.exists():
        old_head, old_sections, old_order = split_sections(md_path.read_text(encoding="utf-8"))
    downloaded = existing_front_value(old_head, "saved2md_downloaded") or (
        now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")

    front = [
        "---",
        "shortcode: " + yq(shortcode),
        "url: " + yq(url),
        "author_username: " + yq(username),
        "author_full_name: " + yq(fullname),
        "published: " + yq(date.strftime("%Y-%m-%dT%H:%M:%SZ") if date else ""),
        "saved2md_downloaded: " + yq(downloaded),
        "media_count: " + yq(len(files["images"]) + len(files["videos"])),
        "has_video: " + yq(has_video),
        "---",
        "",
        "# @%s — %s" % (username or "unknown", date.strftime("%Y-%m-%d") if date else "undated"),
        "",
    ]

    caption = escape_md_block(str(meta.get("description") or "")) or "_No caption_"
    media_lines = []
    for kind, label in (("images", "image"), ("videos", "video"), ("frames", "video frame")):
        for p in files[kind]:
            rel = p.relative_to(out_dir).as_posix()
            media_lines.append("- %s: [%s](<%s>)" % (label, p.name, rel))
    sections = {
        "Caption": caption,
        "Transcript": transcript_body(post_dir, has_video, key_found),
        "Media": "\n".join(media_lines) or "_No media files_",
    }
    for name in FILL_SECTIONS:
        old = old_sections.get(name)
        sections[name] = old.strip() if old and PH not in old else PH

    body = []
    for name in ORDER:
        body += ["## " + name, "", sections[name], ""]
    for name in old_order:  # keep sections added by hand
        if name not in ORDER:
            body += ["## " + name, "", old_sections[name].strip(), ""]
    text = "\n".join(front + body).rstrip() + "\n"
    return md_path, text, files


def pending(cfg, max_images=MAX_IMAGES):
    out = []
    for md in sorted(c.output_dir(cfg).glob("*.md")):
        try:
            text = md.read_text(encoding="utf-8")
        except OSError:
            continue
        if PH not in text:
            continue
        m = re.search(r"(?m)^shortcode:\s*(.+)$", text)
        shortcode = json.loads(m.group(1)) if m else md.stem.split("_", 1)[-1]
        post_dir = c.media_dir(cfg) / shortcode
        files = c.media_files(post_dir) if post_dir.is_dir() else {"images": [], "frames": []}
        imgs = files["images"] + files["frames"]
        listed = imgs[:max_images] if max_images and max_images > 0 else imgs
        out.append({"md": str(md), "shortcode": shortcode,
                    "images": [str(p) for p in listed], "total_images": len(imgs)})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build Markdown files for downloaded posts")
    ap.add_argument("shortcodes", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--pending", action="store_true")
    ap.add_argument("--max-images", type=int, default=MAX_IMAGES,
                    help="list at most N images per post (default 0 = all)")
    args = ap.parse_args(argv)

    cfg = c.load_config()
    if args.pending:
        items = pending(cfg, args.max_images)
        print(json.dumps({"count": len(items), "pending": items}, ensure_ascii=False, indent=2))
        return 0
    if not args.shortcodes and not args.all:
        ap.error("give shortcodes, --all or --pending")
    key, _ = c.resolve_openai_key(cfg)
    c.output_dir(cfg).mkdir(parents=True, exist_ok=True)
    created, updated, unchanged, missing = [], [], [], []
    if args.shortcodes:
        missing = [s for s in args.shortcodes if not (c.media_dir(cfg) / s).is_dir()]
    for d in c.post_dirs(cfg, args.shortcodes or None):
        if not c.sidecars(d):
            missing.append(d.name)
            continue
        md_path, text, _files = render(cfg, d, key is not None)
        old = md_path.read_text(encoding="utf-8") if md_path.exists() else None
        if old == text:
            unchanged.append(str(md_path))
            continue
        tmp = md_path.with_suffix(".md.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(md_path)
        (updated if old is not None else created).append(str(md_path))
    c.emit("DONE", {"created": created, "updated": updated, "unchanged": len(unchanged),
                    "missing": missing, "output_dir": str(c.output_dir(cfg))})
    return 0


if __name__ == "__main__":
    sys.exit(main())
