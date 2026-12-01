---
name: saved2md
description: Downloads the user's Instagram SAVED posts for a chosen period and turns each post into a Markdown file — caption, speech transcript (OpenAI), text visible on the images and a short description of what the images show (written by Claude). Use when the user asks to download, export, archive or convert Instagram saved posts / bookmarks to Markdown or notes, e.g. "download my Instagram saved posts", "export saved Instagram posts to markdown", "saved2md", «скачай сохранёнки из инстаграма», «сохранённые посты в markdown», «выгрузи сохранённое из инсты», «сделай заметки из сохранённых постов Instagram».
---

# saved2md — Instagram saved posts to Markdown

Talk to the user in their language (labels, questions, summaries). Keep messages short. Never ask the user to paste an API key or password into the chat, and never print a key.

All commands below use this prefix (call it `RUN`):

```
CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" python3 "${CLAUDE_PLUGIN_ROOT}/scripts/
```

e.g. `CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" python3 "${CLAUDE_PLUGIN_ROOT}/scripts/setup.py" --show`.

## 1. Setup

Run `RUN setup.py` (Bash timeout 600000: the first run creates a private Python environment and installs gallery-dl). It prints JSON.

- Exit 2 / `ffmpeg_missing`: tell the user how to install ffmpeg (macOS: `brew install ffmpeg`) and stop.
- Exit 3: Python 3.10+ is needed (macOS: `brew install python`). Exit 4: show the error tail and stop.
- If `config.missing` is not empty (first run), ask with AskUserQuestion in one go:
  - Instagram username whose saved posts to download (offer "Other" for free text);
  - which browser is logged in to instagram.com: Firefox, Chrome, Safari, Edge, Brave, Chromium;
  - output folder (default `~/Documents/Instagram-Saved`).
  Save with `RUN setup.py --user NAME --browser BROWSER --output PATH`.
- If `config.openai_key_found` is false, ask once how to enable speech transcription: (a) the `OPENAI_API_KEY` environment variable is already set for Claude, (b) a path to a file that contains `OPENAI_API_KEY=...` → `RUN setup.py --openai-key-file PATH`, (c) skip transcription. Then `RUN setup.py --show` must report `openai_key_found` true, else say transcription will be skipped.

## 2. Period (always ask before downloading)

Ask with AskUserQuestion (labels in the user's language): "Last 24 hours", "Last 7 days", "Choose number of days", "Only new since last run". Add one short line: Instagram does not say when a post was saved, so a period means the post's publish date among the latest N saves (N = `scan_limit`, default 200); "only new since last run" is exact. If "Choose", ask for the number of days.

Map: 24 h → `--days 1`; 7 days → `--days 7`; N days → `--days N`; new only → `--new-only`.

## 3. Download

Run `RUN fetch.py <period flags>` with `run_in_background: true` (it is slow on purpose: pauses keep Instagram calm) and wait for the completion notification. Progress lines are `@@PROGRESS {...}`; mention progress briefly only if the user asks. The result is the `@@DONE {...}` line (also in `<output_dir>/.saved2md/last-fetch.log`).

- `status: "failed"`: tell the user `error.message` in their language and stop. Never describe a failure as "no posts". Do not retry login (exit 10) or rate-limit (exit 11) errors yourself.
- `new_posts` empty and `already_downloaded` empty with status ok: no posts in that period; say so and stop.
- Posts to process = `new_posts` + `already_downloaded`.

## 4. Transcribe

`RUN transcribe.py <shortcodes>` (Bash timeout 600000; for more than ~20 videos run in background). It makes video frames and, if a key exists, transcripts. Exit 3 = OpenAI rejected the key or quota is exhausted: tell the user, continue without transcripts. Exit 4 = network: continue, transcripts can be added later with `--all-pending`.

## 5. Build Markdown

`RUN build_md.py <shortcodes>`, then `RUN build_md.py --pending` → JSON list of files still to fill, each with `images` (at most 6 paths: photos first, then video frames).

## 6. Fill the image sections (your job)

For each pending item: open every listed image with the Read tool, then use Edit on the md file to replace the placeholder line `<!-- saved2md:claude-fill -->`:

- under `## Text on images` — the visible text verbatim, in its original language, one image per paragraph (prefix `Image N:` when there are several); `_No text_` if there is none;
- under `## What's in the images` — 2–5 plain sentences on what the images show, in the language of the post's caption (user's language if no caption).

Do not add `#` headings inside these sections. Never edit other sections. With more than ~15 pending posts, work in batches of 10 and keep going without asking; re-run `--pending` to see what is left.

## 7. Summary

One short message: how many posts were saved as Markdown, the output folder path, how many have transcripts, and any errors or skipped steps (no key, no ffmpeg, failed posts).

## Settings later

The user can change settings any time: `RUN setup.py --user …`, `--browser …`, `--output …`, `--openai-key-file …`, `--scan N`; `--show` prints them (the key is only reported as found / not found).
