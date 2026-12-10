[![English](https://img.shields.io/badge/lang-English-blue?style=for-the-badge)](README.md) [![Русский](https://img.shields.io/badge/lang-%D0%A0%D1%83%D1%81%D1%81%D0%BA%D0%B8%D0%B9-red?style=for-the-badge)](README.ru.md)

# AI Movie Company

**How to install:** copy the text in the grey block below (the copy icon is at the block's top
right) and paste it into the Claude app on your Mac. Claude explains the rest by itself.

```
Install the AI Movie Company plugin for me. I am not a technical person; I have a Mac.
It can only be installed from the Code mode of the Claude app: there you run commands right on my Mac.
If you are in Chat or Cowork now and cannot run commands right on my Mac (your own sandbox does
not count), run nothing. Give me one action at a time. In the Claude app, point to the </> icon
of the two-icon switch at the top right of the left column. Code needs Claude Pro or higher.
Next, point to "New" below the switch. Under the input field I need "This computer". In the folder
picker, have me click "New Folder", name the new folder "Elsa", and open it. If Claude asks whether
to trust the workspace, have me click the black "Trust workspace" button instead of pressing Return.
Then have me paste this text using Edit → Paste and press Enter.
If you are in Code, tell me when Claude asks for permission to run a command and which button to press.
Then run this command (allow up to 10 minutes). Tell me briefly when a step finishes:
curl -fsSL https://raw.githubusercontent.com/alexeykrol/plugins/main/claude-code/ai-movie-company/install.sh | ELSA_LANG=en bash
The last line says what comes next:
- STATUS: OK — if there is a RESTART: line, tell me Claude will close and reopen with "Elsa" already
  typed, then run that command yourself. If the new tab has no folder selected, help me select the
  same Elsa folder before I press Enter. If there is no RESTART: line, no restart is needed.
- STATUS: FAILED — explain the reason and ask with buttons if I need to do something. If the
  connection dropped, retry once without asking me. Don't ask me to run commands.
```

Everything else on this page is for those who are curious.

**A video production team inside Claude Code.** Give it a recorded lecture or interview (with
subtitles or without) — it returns a reviewed series for YouTube: reels and long fragments with burned-in
captions, intro and outro cards, thumbnails, titles, descriptions with chapters and cross-links.
Everything is uploaded as **private** drafts; nothing is published until you approve each video
in the chat.

You do not operate a tool: you talk to **Elsa, the editing director** — a professional with a point of
view who works with the recording you select, agrees the task with you, proposes fragments and says
where her own proposal is weak. The decisions and the channel stay yours.

## Quick start (after the install)

Whatever did not work, Elsa writes down and puts together a report — one file you can send to the
author at support@alexeykrol.com. Stuck anywhere — ask Elsa right in the chat, in words or with a screenshot.

1. Open the Claude app → **Code**, start a new conversation.
2. Choose a folder for the project. For a video from a recording, put the video (`.mp4`, `.mov`,
   `.mkv`) and any `.srt` subtitles in that folder. No subtitles — Elsa transcribes the speech
   first (a paid outside service, ElevenLabs, with your own key; she names the price in advance).
   For a video from a text, you can paste the text into the chat.
3. Write **"Elsa"** (or `/elsa`).
4. Select the project folder when Elsa asks. You can also drag in the exact recording you want her
   to use. Elsa checks only the project folder you choose and asks which recording to take if there is more than
   one. She reads the beginning of the subtitles, proposes a name for the series, and asks **one open question:
   what you want from this recording** — who the videos are for, what to look for, what to avoid.
   Your answer is the task the fragments are picked for; "make something" gives the average.
   Lengths, the number of fragments ("one" is fine for a test) and names to spell right — only if
   you bring them up. Then she says in two lines what will be made and asks «Запускаем?».
5. Wait. She proofreads the subtitles and picks fragments; on a long recording this takes a while.
6. **Review the fragments**: for each one you get a card and a preview video to open. Answer
   Accept / Reject / Adjust (say in words where it should start or end).
7. Claude cuts, renders, makes thumbnails, titles and descriptions.
8. **Watch and approve**: everything is uploaded to YouTube as private drafts (titles,
   descriptions, thumbnails, subtitles, playlist) and Claude opens a browser tab per video. Watch
   them there and answer in the chat: publish all, schedule, go one by one, or "not now" (they
   stay private). Nothing becomes public without your word.

YouTube is connected once when you sign in to your Google account. The director offers it at the
start. Not connected or just trying? Choose a rehearsal for that job. Nothing is uploaded, and you
get local video files. YouTube's default quota is 100 video uploads per project per day, shared by
everyone using Elsa's Google project. Other YouTube API actions have a separate quota.

Stopped halfway? Open a new session and type `/ai-movie-company:run <the same folder>`: it continues
where it stopped. `/ai-movie-company:status <folder>` shows where a job is.

## The editing director

While you work with the plugin, Claude speaks as its editing director, Elsa («Эльза»), and the
interface shows it, so you always know whom you are talking to:

- her **name and picture** where each reply opens;
- a **band above the prompt** with her name and a **Leave** button;
- her own words in the progress indicator («Думаю над монтажом»);
- the **"Cutting room" colours** of the whole window (Claude Desktop and the mobile app).

She comes on stage when you type any conversational command of the plugin (`start`, `run`, `review`,
`approve`, `status`, `help`, `connect`) or `/director`, and **only in that session**: other sessions and
projects stay plain Claude. The technical commands (`doctor`, `learn`) do not call her. To get plain
Claude back, press **Leave** or type `/director-off`; the colours go back to yours.

What is drawn where: Claude Desktop — everything; the terminal — the name and the band (no picture,
no colours); VS Code — the name and picture and a status line (no band, no colours). The words on
the interface are Russian or English: your system language the first time, then the language you
and the director actually talk in.

The voice never outranks the rules: she still publishes only what you watched and never decides for
you. She says plainly what she has not seen (she works from the transcript, not from the picture) and
does not claim to remember earlier sessions beyond what the job folder shows.

For scripts and clients that call the plugin without a person, set `AI_MOVIE_COMPANY_DIRECTOR=off`:
no face, a plain neutral voice.

## What it does

1. **Proofreads the subtitles** and re-times them to the speech.
2. **Proposes fragments**: short reels (30–90 s) and long pieces (10–40 min), each with a working
   title, thesis and why it is strong.
3. **You review them in the chat** — one card per fragment, buttons *Accept / Reject / Adjust
   boundaries*, a low-res preview you can open locally. Your verdicts teach the selection: the
   plugin accumulates criteria, rules and cases (no model fine-tuning).
4. **Renders** the clips (vertical crop for reels, captions, cards, loudness normalisation),
   designs thumbnails, writes metadata and chapters. Black bars of the recording are cropped away,
   and every video is checked twice before upload: by code (bars, size, black or frozen frames,
   silence, loudness) and on a sheet of frames (face in frame, nothing personal on screen,
   readable subtitles). A failed check stops the video and is shown to you.
5. **Uploads private drafts** to YouTube, links the videos of the series to each other.
6. **You approve in the chat** — per video: *Publish now / Schedule / Reject*. Only approved
   videos are published, and only in the exact version you saw.

Model judgment (proofreading, selection, texts) is done by your Claude session itself; code does
all the bookkeeping (timecodes, files, uploads, checks).

**Optional design look.** Ask the director in plain words — "beautiful captions", "highlight the
words", "an intro card" — and he renders a sample of one fragment with
[Remotion](https://www.remotion.dev), shows it right in the chat and asks before switching: reels
get animated burned-in captions (the current word lights up) and drawn intro/outro cards; long
videos get the drawn cards only and keep their subtitles as a YouTube track. Needs Google Chrome;
a reel takes a minute or two instead of seconds. The cards and an optional transparent captions
track are also written as separate files for editors (`clips/<id>/layers/`, see `docs/LAYERS.md`
in the source repository). Remotion has its own license: free for individuals, companies of up to
3 people and non-profits; larger companies need a Remotion Company License
(remotion.dev/license). The plain look does not use Remotion at all.

## Commands

| Command | What it does |
|---|---|
| `/ai-movie-company:start [path]` | meet the editing director: you choose the source or folder, she agrees the task with you, writes the request and runs the job |
| `/ai-movie-company:run <job>` | runs the pipeline to the end or to the next gate; conducts the gates in the dialog |
| `/ai-movie-company:review <job>` | fragment review (gate 1) |
| `/ai-movie-company:approve <job>` | publish approval (gate 2) |
| `/ai-movie-company:status <job>` | where the job stands |
| `/ai-movie-company:help [question]` | the director answers "how / why / what if" about her own work |
| `/ai-movie-company:connect` | connect YouTube (or switch channels) with the director, one small step at a time |
| `/director` | calls the editing director into this session |
| `/director-off` | she leaves: plain Claude and your own colours again |
| `/ai-movie-company:learn <subcommand>` | learning loop of the fragment selection |
| `/ai-movie-company:doctor` | checks Python, ffmpeg and settings |
| `/ai-movie-company:vet` | checks outside code (a package, a plugin, a script) before it is installed — the guard calls it by itself |

A **job** is the working folder with `request.yaml`. For a new project, it is the `Elsa/` subfolder
of the project folder you choose. The source video, subtitles and optional word timings stay in the
project folder. Existing jobs with `request.yaml` and sources together can still run in place. Example `request.yaml`:

```yaml
enabled: true
platforms: [youtube]
profile: lecture
title: "Agents in production — lecture"
brief: "For people who are just starting with agents: places where the speaker explains on an example. No inside jokes."
```

`brief` is optional: the director's task in plain words (at most 2000 characters). It reaches the
selection of fragments; changing it re-runs the selection only.

## Examples

- `/ai-movie-company:run /path/to/2026-11-17-agents/Elsa` — "continue making reels from this lecture"
- "Show me the fragments of yesterday's lecture one by one" → the review in the chat
- "Which videos of the agents series are waiting for my approval?" → `/ai-movie-company:approve`
- "Why did you take this fragment and not the one about pricing?" → she answers with her reason

## Requirements

- **Claude Code** (terminal) or the **Code mode of the Claude desktop app**, macOS or Linux.
  Not for claude.ai Chat or Cowork (the plugin works with local video files and ffmpeg).
  The director's face is a mod — an early-access part of Claude Code, tested on 2.1.325; update
  Claude Code and the desktop app if you do not see it.
- **Python 3.12 or newer** — the installer adds it if needed. The Mac installer needs macOS 13 or
  newer, Apple silicon, and at least 500 MB free.
- **FFmpeg with subtitles and text drawing** — required for rendering. If it is missing, Elsa asks
  before installing it when a job first needs it.
- A YouTube channel. Without connecting it, a job can run as a rehearsal (nothing is uploaded).
- The design look uses Node.js, a headless Chrome and Remotion. Elsa installs these optional
  add-ons only when you explicitly ask.

Run `/ai-movie-company:doctor` after installing: it shows what is missing.

## Installation — details

How to install is at the top of this page ("How to install"). No Terminal, no passwords, no GitHub or
Google Cloud accounts.

**Update** — when Elsa finds a newer release in the public store and work is idle, she says so in
one line; you install it in her panel: Settings → Update → **Install update**. A local-folder store
is refreshed only when you press it. If the new release is already on
disk, she offers **Restart Claude** instead. You can also rerun the installer.

The installer uses the Claude command line already on your Mac. If it cannot find it, install
the Claude app and open its Code tab once. On a fresh install it downloads Elsa from the
`alexeykrol/plugins` store over HTTPS and registers a local folder at `~/.ai_video_pipeline/store`.
Git is not required. It adds Python 3.13 via uv if you do not already have Python 3.12 or newer,
then sets up Elsa's private environment with pinned, hash-checked Python libraries. Nothing else
is installed by this command.

## Safety, terms and permission questions

**The install guard (on by default).** Wherever the plugin is enabled, a hook stops every command
that would bring outside code onto your computer — `npm`/`npx`/`pnpm`/`yarn`/`bun` installs,
`pip`/`pipx`/`uv`/`uvx`, `brew`, `cargo`, `gem`, `go install`, `claude plugin install`,
`claude plugin marketplace add`, `claude mcp add`, a script downloaded and piped into a shell or
run right after downloading, a macOS `installer -pkg` — whoever suggested it. Elsa says what it
was, vets it (exact name and version, a release at least 14 days old, fresh incident reports,
install scripts, look-alike names), tells you her verdict and asks **«Ставим» / «Не ставим»**.
Only after your own «Ставим» does that exact command run, once, within 30 minutes; any other
command is a new check. The plugin's own pinned installs pass without a stop: the installer from
this store, `vp ffmpeg install`, `vp extras install` and `npm ci --ignore-scripts` of its own lockfile. The guard
works in **every Claude session where the plugin is enabled** — any folder, any task, not only
while Elsa makes a video.

**If the guard itself breaks, it fails safe.** Should its check crash or take too long, a command
that looks like an install is stopped anyway (with a plain reason), while ordinary commands —
reading files, git, ffmpeg, the plugin's own engine — go through, so a guard bug never stops your
normal work. If it keeps failing, the way out is the switch in Elsa's panel (Settings tab →
«Проверка установок»); Elsa tells you this herself when it happens.

The guard also keeps its own records (your acceptance of the terms, approvals, its settings, the
record of your answers) out of reach of Claude's file tools. **All of Elsa's settings except accepting the terms change only in
her panel**, on the Settings tab (owner decision 2026-12-09): the install check, withdrawing the terms, fewer permission
questions, the invite code and the Telegram link, memory and telemetry, notifications and
installing an update. In the chat Elsa only says in one line where to click; the guard refuses her
settings commands. What the guard does not catch: code you install outside Claude, a repository
cloned and built by hand, a program that downloads more code by itself after it was approved.

**The terms.** On the first start Elsa shows a short summary of [TERMS.md](TERMS.md) (Russian:
[TERMS.ru.md](TERMS.ru.md)) in the chat with three buttons: «Принимаю» / «Прочитать полностью» /
«Не сейчас» — the one setting accepted in the chat (owner decision 2026-12-10). After «Принимаю»
Elsa never returns to the terms in that chat: the guard and the engine refuse every consent
command and terms form once they are accepted. Withdrawing is only in the panel: Settings →
«Условия» → «Отозвать согласие», with a confirmation (the panel can accept too). The version and date of your acceptance are stored only on your computer
(`~/.ai_video_pipeline/consent.json`). Elsa and her Python runtime are already installed at this
point. Until you accept, Elsa does not install FFmpeg or upload or publish anything. The terms
are a **draft** until a lawyer has read them.

**Fewer permission questions — only in the folder you choose.** If your session asks before every
command (the Manual mode), the panel switch «Меньше вопросов в папке проекта» reduces prompts for
Elsa's own commands in the project folder you chose with her (the panel names it); Elsa only
mentions where the switch is. Only when you turn it on does the plugin write
`<project folder>/.claude/settings.json`
(`defaultMode: acceptEdits` and allow rules for the plugin's engine), and the guard hook lets a
plain call of the plugin's engine through there without Claude's card. Your global
`~/.claude/settings.json` and your mode selector are never touched. Turning the switch off
restores that file byte for byte, or removes it if it was not there. Why not Auto: Claude Code
does not accept `defaultMode: auto` from a folder's settings, only from your own user settings or
the selector — which stay your choice.

## Connecting YouTube (once)

Type `/ai-movie-company:connect` (or choose "Connect now" when the director asks). Pick your channel
and sign in to Google in your browser. Elsa's sign-in service handles the connection. There is
no file to download and no Google Cloud setup.

If you see "Google hasn't verified this app", Google has not finished reviewing Elsa. If you
want to continue, choose "Advanced" → "Go to … (unsafe)", then select the requested permissions
and choose "Continue". The director shows these screens in advance and can help from a screenshot.

**Start on a test channel.** The channel is whichever one you sign in to, any of yours. We advise
not to start on a channel with a real audience: create a small separate channel (the director shows
how), do the first jobs there and switch when you like the result. Uploads are private drafts
anyway. **To switch channels**, ask the director to connect another one: the new login replaces
the old.

You enter your password only on Google's page. Elsa's service exchanges the sign-in code and
handles token renewal, but does not store your tokens. The tokens are saved only on your computer
(`~/.ai_video_pipeline/`), and files upload directly from your Mac to YouTube. Until YouTube is
connected, `doctor` reports that YouTube is not ready, and a rehearsal still works.

If you already have your own Google Desktop client, you can use it instead. Drag its JSON file into
the chat or give Elsa the exact file path. Elsa does not look for it in other folders. It takes precedence
over Elsa's service when configured under `youtube.client_secrets_path` in
`~/.ai_video_pipeline/config.yaml`. Existing connections made with your own client keep working.

## Connections Elsa remembers

Elsa keeps a list of the services she has worked with and how each one was connected: your own
key, a Claude connector (for example ElevenLabs inside Claude), a Google login or the Telegram
link. The list is `~/.ai_video_pipeline/connections.json`. It keeps only the service, the way it
was connected and the dates. It never holds a key, a token, an account name, an e-mail or a link.
It stays in place when the plugin updates. Before Elsa says a service is missing, she checks this
list and tells you how it worked before.

- `vp connections status` shows each service: connected or not, how, since when, and when it last
  worked. "Remembered only" means it worked before, but nothing on this Mac proves it now (a
  connector lives inside Claude, not on the Mac).
- Keys, the YouTube login and the Telegram link are recorded by themselves. Elsa records a
  connector after it works with `vp connections note <service> --via connector --ok`.
- Removing a key, the YouTube login or the Telegram link marks that way as removed; the dates stay.

## What it writes to disk

- **`~/Applications/Elsa.app`**, only if you turn notifications on.
- **`<project folder>/Elsa/`** for new projects: proofread subtitles, `script.md`, fragment lists,
  review and approval files, rendered clips, thumbnails, metadata, `report.md`, a status journal.
  Your sources stay in the project folder unchanged. Existing jobs stay where they are.
- **No default project search or output folder.** Elsa does not browse or use Movies, Downloads,
  Desktop, Documents, Pictures, Music or the root of your home folder by default. Choose the folder
  for each project. Elsa remembers folders you have already chosen.
- **CapCut's drafts folder** (`~/Movies/CapCut/User Data/Projects/com.lveditor.draft`), only when
  you ask for a CapCut project (`vp capcut export <job> [clip ...]`, CapCut closed): a NEW project
  folder per clip (a copy of the cut — CapCut is sandboxed and cannot read the job folder — on a
  video track, one editable text segment per subtitle) and a line in
  CapCut's project list (`root_meta_info.json`, backed up first to
  `~/.ai_video_pipeline/capcut/backups/`). Existing CapCut projects are never touched. The CapCut
  draft format is undocumented; the writer follows CapCut 9.8.0 for macOS.
- **A rough cut for DaVinci Resolve / Final Cut Pro**, only when you ask for one
  (`vp resolve export <job> [clip ...]`): a NEW folder `<job>/exports/edit/<clip>/` with an FCPXML 1.10
  timeline (intro card, cut, outro card; card texts as editable titles), the subtitles as `.srt` and
  the card backgrounds. It refers to the cut in the job folder; nothing is copied elsewhere. Import
  in Resolve: File → Import → Timeline…, then File → Import → Subtitle…. Final Cut Pro is untested.
- **`~/.ai_video_pipeline/`** (or `VP_HOME`): `config.yaml`, the selection knowledge (versions,
  your verdicts), cost and notification journals; the animation add-ons in `extras/` and `remotion/` (the
  design tools, ~500 MB) and, in the job folder, `design.yaml`, `previews/design/` and
  `clips/<id>/layers/`; `connections.json`, the list of services Elsa has connected and how (no
  keys or accounts in it).
- **The feedback report**, only when you ask for it: one Markdown file in
  `<project folder>/Elsa/feedback/`. If there is no current project, Elsa asks which folder to use.
  A Finder window opens with the file selected.
- **Safety records** in `~/.ai_video_pipeline/`: `consent.json` (the version and date of the
  accepted terms), `guard/` (the install guard's stops, one-time approvals, vet reports, its
  on/off setting, a log), `mode.json` (whether "fewer questions" is on, and a byte copy of the
  settings file it replaced); with "fewer questions" on — `<project folder>/.claude/settings.json`.
  The guard hook also notes this session's permission mode (`session_modes.json` in the plugin
  data folder).
- **The plugin data folder** (`${CLAUDE_PLUGIN_DATA}`, else `~/.ai_video_pipeline/runtime`): a
  Python virtual environment with the pinned packages. Deleted when you uninstall the plugin.
- **The plugin's own store** (a JSON file under your Claude Code configuration folder), written by
  the director's face: the ids of the sessions where she is on stage (at most 50) and the language
  of the interface words (`ru` / `en`). Nothing about you or your recordings. To pick that
  language the first time, it reads your system language once (on a Mac:
  `defaults read -g AppleLanguages`; elsewhere the `LANG` / `LC_*` variables).

What the director's face changes in a session, and nothing else: it adds the contract page to the
text of the plugin's own commands and to the system prompt while she is on stage; draws her name,
picture, band and progress words; sets the window colours; and, when you press Leave, adds one
hidden note to the conversation saying that she left. Your `brief` is kept in the job folder.

## What it sends to the network

- **At install**: GitHub for uv and Python if needed, and the public Elsa store over HTTPS.
- **PyPI** (pypi.org), when setting up Elsa's private Python environment: pinned, hash-checked
  packages from `requirements.lock`.
- **FFmpeg** (ffmpeg.martin-riedl.de), only after you accept the terms and agree to install it.
  The downloads are checked against pinned checksums.
- **The animation add-ons**, only when you ask: Node.js from nodejs.org and Chrome Headless Shell
  from storage.googleapis.com, both checksum-checked. The Remotion plugin for Claude comes from
  the Anthropic plugin directory.
- **npm registry** (registry.npmjs.org), for the same optional install: pinned Remotion packages
  with integrity checks and install scripts off. Remotion's telemetry is off and its local
  servers listen only on 127.0.0.1.
- **YouTube Data API** (Google), only with `publisher: youtube`: uploads private videos,
  captions, thumbnails, playlists; publishes what you approved.
- **Elsa's YouTube sign-in service** (api.alexeykrol.com), for Google sign-in and token renewal
  unless you use your own Desktop client. It does not store your tokens or receive any videos.
- **Telegram Bot API**, only if you switch `notifier: telegram` on (off by default).
- **The authors' receiver** (api.alexeykrol.com), during the test period: usage logs and errors
  (engine steps, errors, timings, dead-end notes; keys and tokens removed), kept in
  `~/.ai_video_pipeline/telemetry/` and sent in the background; the same address gives messages
  from the authors. `AIMC_TELEMETRY=off` turns the sending off.
- **Interactions with Elsa and project texts** (api.alexeykrol.com/elsa/base), only after you
  accept terms `2026-12-08-alpha4` and link the plugin with Elsa's Telegram bot, and only from that
  moment: your messages to Elsa and her replies, the texts of your projects (task, brief, script,
  storyboard, subtitles, your edits and approvals), and related metadata, used for cross-channel
  memory, personalization, and recursive self-improvement (RSI). Secrets, emails, phone numbers,
  contact and YouTube links and the user name in paths are removed first; video, sound and pictures
  stay on the Mac. `vp base show` shows what would be sent; the panel switch «Память и улучшение Эльзы» stops it and deletes the
  local queue (features depending on memory or personalization are unavailable when off). See
  `TERMS.md` and `https://alexeykrol.com/elsa/privacy/`.
- **Published version check** for the public `krol` store, after you accept the terms: reads fixed
  manifest and build paths on `raw.githubusercontent.com`. The check sends no install ID or
  personal data and works with telemetry off. It is skipped for the private store. Pressing
  **Install update** in Elsa's panel asks Claude Code to refresh the plugin's store and download the update.
- **Services you connect with your own key**, only when a job needs them: ElevenLabs
  (api.elevenlabs.io: speech recognition, voice, music), Gemini (generativelanguage.googleapis.com)
  or OpenAI (api.openai.com) for pictures, Pexels and Pixabay for stock footage and images. Only the
  text, audio or search words of that job go there; the key stays in `~/.ai_video_pipeline/keys/`.
- **Knowledge data** (api.alexeykrol.com), only under terms that allow it and only as data: the
  catalogue of cases and scenarios, hints, word lists. A pack is signed and checked against a closed
  schema; it can never bring instructions, commands or new skills — those come only with a plugin
  update. After an update you see «Knowledge updated to vN». Off today (no terms allow it yet).
- **Elsa's Telegram bot** (aikrol.questtales.com), used to redeem an invite after accepting
  the terms, send start and ready milestones once linked, and unlink. No project content or
  telemetry install ID is sent there.
- Nothing else. Model judgment runs in your own Claude session. The full list of hosts is in
  `network.hosts` of `.claude-plugin/plugin.json`.

## Support

support@alexeykrol.com
