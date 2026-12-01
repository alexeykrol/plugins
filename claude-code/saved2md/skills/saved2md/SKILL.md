---
name: saved2md
description: Downloads the user's Instagram SAVED posts (only new since the last run, or the latest N saved) and turns each post into a Markdown file — caption, speech transcript (OpenAI), text visible on the images and a short description of what the images show (written by Claude). Use when the user asks to download, export, archive or convert Instagram saved posts / bookmarks to Markdown or notes, e.g. "download my Instagram saved posts", "export saved Instagram posts to markdown", "saved2md", «скачай сохранёнки из инстаграма», «сохранённые посты в markdown», «выгрузи сохранённое из инсты», «сделай заметки из сохранённых постов Instagram».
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

## 2. What to take (always ask before downloading)

The saved feed is ordered by when the user saved each post, newest first, but Instagram does not give the save date. So the choice is by position in the saved feed, never by date. Do not offer "last 24 hours / 7 days" and do not filter by publish date: a post saved yesterday may have been published long ago, and a date filter would silently drop it.

Ask with AskUserQuestion (labels in the user's language):

- if `config.downloaded_before` is true: "Only new since last run" (first, recommended), "Latest 10 saved", "Latest 50 saved", "Choose a number";
- if false (first run): "Latest 10 saved", "Latest 50 saved", "Latest 200 saved", "Choose a number".

Add one short line: the saved feed is in the order you saved posts, so "latest N" are the N you saved most recently; "only new" picks up exactly what was saved since the last run. If "Choose", ask for the number. If the user asks for a time span ("this week", «за неделю»), say in one line that Instagram does not give the save date and offer these choices instead.

Map: only new → `--new-only`; latest N → `--scan N`. Never pass `--days` (kept only for scripts).

## 3. Download

Run `RUN fetch.py <period flags>` with `run_in_background: true` (it is slow on purpose: pauses keep Instagram calm) and wait for the completion notification. Progress lines are `@@PROGRESS {...}`; mention progress briefly only if the user asks. The result is the `@@DONE {...}` line (also in `<output_dir>/.saved2md/last-fetch.log`).

- `status: "failed"`: tell the user `error.message` in their language and stop. Never describe a failure as "no posts". Do not retry login (exit 10) or rate-limit (exit 11) errors yourself.
- `new_posts` empty and `already_downloaded` empty with status ok: nothing new to take; say so and stop.
- Posts to process = `new_posts` + `already_downloaded`.

## 4. Transcribe

`RUN transcribe.py <shortcodes>` (Bash timeout 600000; for more than ~20 videos run in background). It makes video frames and, if a key exists, transcripts. Exit 3 = OpenAI rejected the key or quota is exhausted: tell the user, continue without transcripts. Exit 4 = network: continue, transcripts can be added later with `--all-pending`.

## 5. Build Markdown

`RUN build_md.py <shortcodes>`, then `RUN build_md.py --pending` → JSON list of files still to fill, each with `images` (every photo of the post, then video frames) and `total_images`.

## 6. Fill the image sections (your job)

For each pending item: open every listed image with the Read tool (all of them — a carousel of 20 cards is read to the last card; never stop at the first few), then use Edit on the md file to replace the placeholder line `<!-- saved2md:claude-fill -->`:

- under `## Text on images` — the visible text verbatim, in its original language, one image per paragraph (prefix `Image N:` when there are several); `_No text_` if there is none;
- under `## What's in the images` — 2–5 plain sentences on what the images show, in the language of the post's caption (user's language if no caption).

Do not add `#` headings inside these sections. Never edit other sections. With more than ~15 pending posts or more than ~60 images in all, hand them to subagents in batches (about 10 posts or 40 images each), give each the exact rules of this step, and keep going without asking; re-run `--pending` to see what is left.

## 7. Summary

One short message: how many posts were saved as Markdown, the output folder path, how many have transcripts, and any errors or skipped steps (no key, no ffmpeg, failed posts).

## Settings later

The user can change settings any time: `RUN setup.py --user …`, `--browser …`, `--output …`, `--openai-key-file …`, `--scan N`; `--show` prints them (the key is only reported as found / not found).
