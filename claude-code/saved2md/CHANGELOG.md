# Changelog

All notable changes to saved2md. Versions follow [semver](https://semver.org/).

## 0.1.2 — 2026-11-30
- Long carousels are described in full: `build_md.py --pending` now lists every photo and video frame of a post (it used to stop at 6, so a 28-card carousel lost 22 cards). `--max-images N` still caps the list when asked.

## 0.1.1 — 2026-11-30
- The choice before a download is now "only new since the last run" or "the latest N saved" (10, 50, 200 or your number). The saved feed is in the order you saved posts, so both are exact. "Last 24 hours / 7 days" is gone: Instagram gives no save date, and filtering by publish date silently dropped posts saved recently but published earlier.
- "Only new" is offered once something has been downloaded (`setup.py --show` reports `downloaded_before`).
- Videos are taken from the direct file (no yt-dlp attempt that marked good runs as failed); "only new" returns only new posts.

## 0.1.0 — 2026-11-30
- First version: download Instagram saved posts for a period (by publish date among the latest N saves) or only new since the last run, through the user's own browser session (cookies of `.instagram.com` only).
- Gentle to Instagram: 2–4 s between requests, batches of 50 posts with pauses, resumable via an archive file.
- Login, security-check, rate-limit and network failures are reported as such and stop the run; never shown as "no posts".
- Speech transcription through the OpenAI audio API (optional key), 3 preview frames per video.
- One Markdown file per post; Claude fills "Text on images" and "What's in the images". Rebuilds never overwrite filled sections.
- gallery-dl and its dependencies installed into a private venv from pinned, hash-locked wheels.
