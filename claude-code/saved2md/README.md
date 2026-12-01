[![English](https://img.shields.io/badge/lang-English-blue?style=for-the-badge)](README.md) [![Русский](https://img.shields.io/badge/lang-%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-red?style=for-the-badge)](README.ru.md)

# saved2md — Instagram saved posts to Markdown

You save posts on Instagram to come back to them, and they get lost in an endless feed. saved2md
downloads your **saved** posts — only the new ones, or the latest ones you saved — and turns each one into a Markdown note you
can search, keep in Obsidian or any notes app, and feed to AI:

- the **caption**;
- a **transcript of the speech** in videos (through your own OpenAI key, optional);
- the **text visible on the images** and video frames, written out verbatim by Claude;
- a short **description of what the images show**, written by Claude;
- links to the downloaded photos, videos and frames.

Works in the **Code** tab of the Claude app and in Claude Code (terminal, VS Code): it needs to run
programs on your computer.

## Installation

Marketplace: `alexeykrol/plugins`. The plugin runs programs on your computer, so use the **Code**
tab of the Claude app with a session **on this computer (Local)**, not in the cloud, or Claude Code
in the terminal or VS Code.

```
/plugin marketplace add alexeykrol/plugins
/plugin install saved2md@krol
```

Or from the terminal:

```
claude plugin marketplace add alexeykrol/plugins
claude plugin install saved2md@krol
```

Restart the session after installing.

## How to use

Say "download my Instagram saved posts" (or `/saved2md:saved2md`). On the first run Claude asks for
your Instagram username, the browser where you are logged in to Instagram, and the folder for the
notes. Before every download it asks what to take:

- only new posts since the last run (exact: everything you saved after the previous download);
- the latest 10, 50 or any number of posts you saved.

**Why not "the last 7 days".** Instagram does not tell anyone *when* you saved a post, only when
its author published it. A date filter would silently drop a post you saved yesterday if it was
published last month. Your saved feed is, however, in the order you saved posts, so "the latest N
saved" and "only new" are always exact.

Three example prompts:

1. "Download my latest 20 saved Instagram posts as Markdown."
2. «Скачай сохранёнки из инстаграма, только новые с прошлого раза».
3. "Export my latest 100 saved Instagram posts to ~/Notes/Instagram."

## Requirements

- macOS or Linux; `python3` (3.10 or newer is used for the downloader; macOS: `brew install python`).
- `ffmpeg` (macOS: `brew install ffmpeg`; Debian/Ubuntu: `sudo apt install ffmpeg`).
- Being logged in to instagram.com in Firefox, Chrome, Safari, Edge, Brave or Chromium on this
  computer. Chrome-family browsers may ask for keychain access; Safari needs Full Disk Access for the
  app running Claude.
- Optional: an OpenAI API key for speech transcription — either the `OPENAI_API_KEY` environment
  variable or a file with a line `OPENAI_API_KEY=...`. Never paste the key into the chat. Without a
  key everything else works; transcripts are marked "not transcribed".

## What it writes to disk

- Notes: `<output folder>/<YYYY-MM-DD>_<post code>.md` (default `~/Documents/Instagram-Saved`).
- Media, metadata, transcripts, video frames and the download archive (so the next run continues
  where it stopped): `<output folder>/.saved2md/`.
- Settings and a private Python environment with the downloader (gallery-dl, pinned versions with
  checked hashes): the plugin data folder, or `~/.saved2md` if Claude does not provide one. The key
  itself is never stored — only the path to your key file, if you give one.

## What it sends over the network

- **Instagram**: requests go to instagram.com with **your own browser session** (cookies of
  instagram.com only — no other sites), slowly: 2–4 seconds between requests and pauses between
  batches of 50 posts.
- **OpenAI**: the audio track of videos, only if you set a key.
- One-time install of the downloader from PyPI (pypi.org).
- Nothing else. No analytics, no data to the plugin's author.

## Things to know

- **Instagram's terms.** Automated downloading may conflict with Instagram's Terms of Use, and
  heavy use could get your account rate-limited or asked to verify itself. The plugin is deliberately
  slow, uses only your own session and only your own saved posts. Use it at your own risk.
- **It can break.** When Instagram changes its site, downloading may stop working until the
  downloader is updated.
- Login problems, security checks, rate limits and network errors stop the run with an explanation;
  they are never shown as "no posts". Already downloaded posts are kept, and the next run resumes.
- Image text and descriptions are written by Claude in your conversation, so they use your Claude
  plan; transcription uses your OpenAI account.

## Support

Ideas and bugs: support@alexeykrol.com. License: MIT.
