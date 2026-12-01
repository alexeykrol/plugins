# Changelog

All notable changes to saved2md. Versions follow [semver](https://semver.org/).

## 0.1.0 — 2026-11-30
- First version: download Instagram saved posts for a period (by publish date among the latest N saves) or only new since the last run, through the user's own browser session (cookies of `.instagram.com` only).
- Gentle to Instagram: 2–4 s between requests, batches of 50 posts with pauses, resumable via an archive file.
- Login, security-check, rate-limit and network failures are reported as such and stop the run; never shown as "no posts".
- Speech transcription through the OpenAI audio API (optional key), 3 preview frames per video.
- One Markdown file per post; Claude fills "Text on images" and "What's in the images". Rebuilds never overwrite filled sections.
- gallery-dl and its dependencies installed into a private venv from pinned, hash-locked wheels.
