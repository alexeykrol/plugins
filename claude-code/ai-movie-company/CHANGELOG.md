# Changelog

All notable changes to ai-movie-company. Versions follow [semver](https://semver.org/).

From the release after 0.8.7 on, a release heading reads
`X.Y.Z alpha — build N — YYYY-MM-DD HH:MM UTC`: the version, the stage of the product (`alpha`
during the test period), a build number that grows by one with every release, and the date and
time of the release. The same line is on Elsa's band and in `vp version`. The build and the time
are written by the release script (`scripts/stamp_build.py`), never by hand: a new entry starts
under a plain `X.Y.Z` heading. Earlier headings keep their form.

## 0.14.0 alpha — build 88 — 2026-12-11 06:53 UTC

- Cases on rails, first one in beta: «Рилсы из стрима» (Reels from a stream), version 0.1. From a
  stream or Zoom recording with one host: reels in the approved «Живой стрим» style, the full video
  (hook, a visible cut of the best moments, chapters with a lead-in and the chapter title on top,
  the body not re-encoded), three covers, the whole upload package and private drafts on YouTube.
  Manual mode: Elsa goes step by step with the case's own fixed tools, you accept or correct after
  the steps you approve, and every correction is recorded for the case or for this recording only.
- Private things on a shared screen are found and shown; what to keep, crop or blur is your choice.
  Nothing is masked on Elsa's own decision.
- New panel tab «Кейсы» (Cases): what each case gives, what it needs, its steps, and a button that
  starts a project with it. In the chat, «Новый проект» → «Готовый кейс» does the same.
- `vp case list|show|use|step|tool|done|note|passes`; a journal of passes and corrections.

## 0.13.21 alpha — build 87 — 2026-12-11 02:14 UTC

- Conversations with Elsa have one home: the folder `~/Elsa`, created by the plugin. The Elsa icon
  in the Dock (added once at install; removing it is respected) opens a new Claude Code conversation
  right in that folder with «Эльза» typed in — no «choose an environment» list. Notifications open
  the same way.
- Started in a code folder, Elsa no longer explains settings: she offers one button that opens a new
  conversation in her folder.
- Video descriptions are written in the first person or impersonally, never in the third person
  about the channel owner.

## 0.13.20 alpha — build 86 — 2026-12-11 01:59 UTC

- Videos that Elsa builds with her own scripts now go to YouTube the same way as the pipeline's:
  `vp upload-set <job> <manifest.json>` shows the plan, `--send` uploads them as private drafts with
  titles, descriptions, tags, playlists, thumbnails and captions, through the same checks as the
  pipeline's upload (file check, interrupted uploads resumed, quota counted).
- Elsa uploads ready, approved videos to the connected channel by herself: no question how to upload,
  no «by hand in YouTube Studio». Without a connected channel she starts the connection; a job left in
  rehearsal while YouTube is connected is switched to YouTube with one line.

## 0.13.19 alpha — build 85 — 2026-12-11 00:36 UTC

- YouTube works again for everyone. Since 0.13.2 the engine refused every YouTube request in the
  alpha (a "rehearsal lock"); the lock is gone. Elsa uploads the finished videos with their titles,
  descriptions, captions and thumbnails as private drafts, makes the changes the person asks for,
  and publishes them, now or on a schedule, only on the person's word.
- Publishing needs an answer with buttons: Elsa shows what goes out and when, and asks. A typed
  message alone no longer counts as consent to publish. Uploading private drafts needs no extra
  question.
- Before changing a video that is already on YouTube, the engine reads its real status there. A
  video the person published or scheduled in YouTube Studio is no longer overwritten; changes wait
  for an approved package.
- Publishing checks the approved package and the local files before it writes anything to YouTube;
  on a mismatch nothing is written and the item goes back to approval.
- An interrupted upload resumes only at a Google upload address; any other saved address is dropped
  and the upload starts again.

## 0.13.18 alpha — build 84 — 2026-12-10 03:42 UTC

- The terms are accepted in the chat again, as before 0.13.17: at her start Elsa shows the form
  «Принимаю» / «Прочитать полностью» / «Не сейчас» with the exact summary. This is the one setting
  taken in the chat; every other setting still changes only in the panel.
- After «Принимаю» the chat has nothing more to do with the terms: Elsa never shows them again,
  never asks about them and never withdraws or rolls back anything. The install guard refuses every
  consent command and every terms form once the current terms are accepted, and the engine holds
  the same line on its own.
- Withdrawing consent is only in the panel: «Настройки» → «Условия» → «Отозвать согласие». A
  withdrawal from the chat is always refused.
- The panel no longer opens on «Настройки» by itself when the terms are not accepted. Its
  «Условия» block stays: the state, «Принимаю» and «Отозвать согласие».
- Help pages, tester instructions, tutorials, the README and the start pages describe the terms
  form in the chat again.

## 0.13.17 alpha — build 82 — 2026-12-10 02:55 UTC

- The terms no longer appear by themselves inside a conversation. They are asked when Elsa
  starts and before an install, upload or publication.
- All of Elsa's settings now change only in her panel, on the «Настройки» tab. The chat is for
  project work: when you ask to change a setting, Elsa says in one line where to click and changes
  nothing herself.
- The terms are read, accepted and withdrawn in the panel («Настройки» → «Условия»). While they
  are not accepted, the panel opens on that tab by itself. After «Принимаю» Elsa goes on in the
  chat. Withdrawing asks once more, right in the panel.
- New in «Настройки»: the install check switch, «Меньше вопросов в папке проекта» (it shows the
  folder it applies to), Telegram (status, a field for the invite code, «Отвязать») and
  «Обновление» with «Установить обновление». The restart after an update is offered above the
  prompt, as before.
- Elsa no longer runs settings commands in the chat (terms, install check, fewer questions,
  memory, telemetry, notifications, Telegram link, update install): the install guard stops them.
  Approving a stopped install with «Ставим» still happens in the chat.
- Mentioning Elsa in another conversation no longer starts her journal: only a plugin command,
  her name alone or with a greeting, or an installer restart draft does.

## 0.13.15 alpha — build 80 — 2026-12-10 02:07 UTC

- The Telegram bot's «video ready» now comes when Elsa has finished her turn and waits for the
  person, not when she marks the video shown. After that mark she still sends the file, exports
  the CapCut project and checks frames: the notice came 1.5 minutes early on a short clip and could
  come tens of minutes early on a long job. Inside a turn the notice waits for the session's Stop
  hook; outside a turn it goes at once; if no turn end comes, it goes after 30 minutes.
- A new Telegram link tells the bot the accepted terms by itself (`/link/terms`), as an existing
  link already did; the bot no longer has to infer them from the plugin version.

## 0.13.14 alpha — build 78 — 2026-12-10 01:23 UTC

- The engine now prompts Elsa to offer fewer questions as soon as the person chooses a project
  folder, for recordings and text alike. A folder preview does not trigger it. The mode still
  changes only after the person chooses to enable it.

## 0.13.13 alpha — build 77 — 2026-12-10 00:12 UTC

- The "send conversations" switch now covers Elsa's Telegram bot too: when it is off, the plugin tells the
  bot, and the bot stops sending this person's texts to the center. "On" is told to the bot only after the
  person turned the switch on, so a fresh install or another Mac never silently undoes an "off".

## 0.13.12 alpha — build 75 — 2026-12-09 23:57 UTC

- Telegram: once the terms are accepted and Telegram is linked, the plugin tells Elsa's bot which terms
  were accepted (once per link and version), so the bot no longer asks for consent again.

## 0.13.11 alpha — build 74 — 2026-12-09 23:30 UTC

- Feedback: Elsa now asks for it right here in the conversation when it reaches us (`vp base show` says
  collecting), and names the panel's «Отзыв» chat and the bot in one line; Telegram / file only when the
  conversation does not reach us. The «Отправить отзыв» button is no longer described as a way to Telegram.
- Tester pages brought to 0.13.10: the terms form, staying in the same conversation after an update, the
  three places for feedback, the eight colours and the three switches in the panel settings.

## 0.13.10 alpha — build 73 — 2026-12-09 23:12 UTC

- Feedback right in the panel: «Отправить отзыв» opens a new chat in the panel marked «Отзыв» (it used to
  send the person to Telegram). An intro line says what to write; a small link still offers Telegram. In a
  feedback chat Elsa thanks briefly, asks at most one clarifying question and starts no project work.
- The panel's chats reach the information center again: every message now carries its own time, and only
  dated messages written after the person's consent are sent; a feedback chat is marked `topic: feedback`.
  Older undated messages never leave the Mac.
- Four new pastel colours for Elsa — Peach, Rose, Lemon, Daylight — that stay light even when the Mac is in
  dark mode. The four earlier colours are unchanged.

## 0.13.9 alpha — build 72 — 2026-12-09 22:33 UTC

- The terms form is shown again. 0.13.7–0.13.8 put the right text into it but answered the form with
  "allow", which Claude takes as already answered: the form closed unseen with no answers. The hook now
  answers "ask", so the person sees the rewritten form.
- After an update Elsa says only «Я обновилась до версии …», nothing about conversations or reopening.

## 0.13.8 alpha — build 71 — 2026-12-09 21:51 UTC

- After an update, a conversation that was already open no longer asks the person to start a new one,
  and no longer blocks the terms flow. Elsa says in one line that she was updated, and if the terms
  changed she shows them right there with the form (the plugin fills it, so the text is exact).
- The reminder about terms not yet accepted comes once per conversation and plugin version, so an
  open conversation hears it again after an update.

## 0.13.7 alpha — build 69 — 2026-12-09 21:12 UTC

- The terms screen is now filled by the plugin, not by the model. A hook on the question form puts the
  exact summary (one source: `src/vp/consent_summary.json`) and a fixed question into the form: one line
  ("Before we start…" on a first install, "The terms have been updated" after an earlier acceptance),
  the summary, «Принимаете условия альфа-теста?». Elsa no longer copies or retells the terms; her
  instructions say so. Found in a live run: she had paraphrased the summary three times.

## 0.13.6 alpha — build 68 — 2026-12-09 07:51 UTC

- The consent screen is now three short lines: the closed alpha (18+) and that video, sound and sources stay
  on the Mac; that memory, personalization and improving Elsa collect interaction data and technical
  telemetry, adjustable any time in the panel's Settings; and the Terms link. Disclosure revision
  `2026-12-08-alpha4-r4`: an earlier acceptance does not count, the screen is shown again.

## 0.13.5 alpha — build 67 — 2026-12-09 07:11 UTC

- The consent screen is shorter: a closed alpha "as is", two switches (memory and improving Elsa;
  technical telemetry) and one line with the Terms link. The Terms and the Privacy Policy are rewritten
  in the owner's wording. The panel's two switches carry the same captions, and its Terms link opens the
  Russian text in Russian.
- Disclosure revision `2026-12-08-alpha4-r3`: an earlier acceptance does not count, the screen is shown again.
- `vp settings show` prints both switches and their state; `vp base show` and `vp telemetry show` still
  print exactly what would be sent.

## 0.13.4 alpha — build 66 — 2026-12-09 04:44 UTC

- A conversation resumed after the plugin was updated (or started before this version) — Elsa says
  first that the new rules work only in a new conversation and does not run the terms there.
- A conversation opened in a working folder (home, a git folder, one with CLAUDE.md, AGENTS.md,
  creds or .env) — Elsa recommends a new conversation in a separate folder for videos.
- `vp consent accept` works only after `vp consent show` ran in this same conversation since it
  started; a show from an earlier conversation no longer counts.

## 0.13.3 alpha — build 65 — 2026-12-09 04:04 UTC

Fix: Elsa now copies the short summary of the terms into the chat word for word before «I accept».
Before, she was told to retell it in five lines of her own and could drop the line about what is sent
to us (found in the live run on 2026-12-09).

## 0.13.2 alpha — build 64 — 2026-12-09 02:47 UTC

First-wave safety release.
- Conversations with Elsa reach us only after you accept the terms (with the corrected summary shown)
  and link the plugin with Elsa's Telegram bot, and only text written from then on; side-panel chats
  are not collected in this wave; the local queue is wiped on an account change; `vp base off` stops
  sending at once.
- YouTube is in rehearsal mode in the alpha: no upload or publishing request reaches YouTube.
- The install guard closes six ways around it; add-ons install only after the terms are accepted.
- Help, README and Elsa's own rules say plainly what is sent and how to turn it off.

## 0.13.1 alpha — build 63 — 2026-12-08 09:33 UTC

Fix: the short summary of the terms that Elsa shows before «I accept», and some help pages, still said
that conversations are never sent. They now say what the full terms `2026-12-08-alpha4` say: after you
accept and link the plugin with the Telegram bot, conversations with Elsa and project texts are sent,
with secrets and contacts removed; `vp base off` stops it. What is sent has not changed.

## 0.13.0 alpha — build 62 — 2026-12-08 09:00 UTC

New terms `2026-12-08-alpha4`: Elsa asks you to accept them once more.

- After you accept them and link the plugin with Elsa in Telegram, your conversation with Elsa and
  your project's texts (brief, script, subtitles, fragments, report, your edits) go to the
  developers, so we can see where it is hard and improve Elsa. Keys, passwords, e-mail addresses,
  phone numbers, contact links, your user name in paths and YouTube links are removed on your Mac
  first. Video, sound and pictures stay on your Mac; nothing from before is sent.
- See what would go out: `vp base show`. Stop it at any time: tell Elsa «не отправляй разговоры» or
  run `vp base off`; the local queue is deleted and Elsa keeps working.

## 0.12.9 alpha — build 61 — 2026-12-06 07:06 UTC

- A progress bar on Elsa's band under the working line, on every step longer than a few seconds.
  It shows the real share when the work reports it, and otherwise keeps moving.
- Kling video clips: Elsa saves your Kling key, names the price of a clip before making it, and
  makes one clip only after your «Сгенерировать». She picks a model your Kling package covers.
- A finished file is shown in Finder and named by its full path, so the link always opens.
- Material without a folder of its own (a text pasted into the chat) goes to `~/Elsa`, never into a
  folder with someone's code.
- The disk space is stated honestly: about 1 GB for Elsa herself with the animation kit.

## 0.12.8 alpha — build 59 — 2026-12-06 00:35 UTC

Fewer permission cards for a newcomer (found on a clean Mac in Claude's standard mode).

- "Fewer questions in this folder" now covers all of Elsa's own commands, including several in a
  row and an install from the public store. Before, Claude still asked about most of them.
- Claude's permission cards describe Elsa's commands in your language.
- Before the «Принимаю» form Elsa writes a short summary of the terms in the chat.
- Every line Elsa writes in the chat is in your language, short status lines included.
- The animation kit offer has a plain line about Remotion's licence.
- The panel names the notification buttons in both languages: «Параметры» (Options), «Разрешить» (Allow).
- The install guard reads shell comments the way the shell does, so a comment can no longer hide a
  command behind it.

## 0.12.7 alpha — build 58 — 2026-12-04 09:04 UTC

Fixes from a newcomer's install on a clean Mac.

- The first conversation after installing no longer shows "failed" or "blocked" commands. Elsa now
  knows exactly where her engine and her data folder are from the first message.
- On a first install Elsa asks for your yes to the terms. She no longer calls them "updated".
- Elsa's band shows plain words ("Elsa is waiting for your answer", "Elsa is working") instead of
  tool names.
- Elsa speaks only your language, including the short notes while she works.
- Asked where the invite code goes, Elsa says: a personal link from the bot already carries it;
  otherwise just write it to her in the chat.
- ElevenLabs prices now say what share of the free monthly credits a step takes, or that a paid
  plan is needed.
- A step that waits for a key or a tool reads "not set up yet", not "won't work".
- The form "Where do we start?" has a "Back" button too.
- If the animation kit installs without its optional Remotion guide (it needs git), Elsa says so in
  one line; sketches work anyway. When offering the kit, she mentions Remotion's own licence.
- Panel: turning on notifications explains where macOS hides "Allow" (Options). After you allow,
  the panel waits 30 seconds, not the rest of 100. If it fails, it says where to turn them on.
- Learning: Elsa can now offer three new short tutorials at the right moment: Telegram link,
  answering her questions, updates.

## 0.12.6 alpha — build 57 — 2026-12-04 07:33 UTC

- When Elsa asks you something with buttons, your project now shows "waiting for you" by itself.
  Before, this worked only if Elsa remembered to mark it, and she sometimes forgot. If you don't
  answer within 10 minutes, the Telegram bot reminds you. When you press a button or type an
  answer, the project goes back to normal.
- This also works on a finished project, for example when Elsa asks about a new version of a
  video. The finished steps stay finished.
- A question left without an answer for more than a day no longer keeps a project "waiting"
  forever.
- When the plugin's terms change, Elsa now shows them in any session where she works, not only at
  the start. She shows them once per session. Until you accept them, the Telegram link sends
  nothing.
- "Покажи условия" ("show the terms") now always shows the terms and the buttons to accept them.
- The panel's Projects tab says «Telegram на паузе: примите новые условия» ("Telegram paused:
  accept the new terms") when Telegram is linked but the new terms are not accepted yet.

## 0.12.5 alpha — build 54 — 2026-12-04 06:22 UTC

- Elsa remembers the services she has connected and how: your key, ElevenLabs inside Claude, the
  YouTube login, the Telegram link. Before, a new project could ask for an ElevenLabs key even
  though the voice had already been made through ElevenLabs in Claude. Now she says the voice is
  made the same way as before. If that way is not available now, she says what worked before and
  what is missing. The list keeps no keys or accounts, and it survives plugin updates.
- New command `vp connections status` shows the list.
- When Elsa connects a service (ElevenLabs, YouTube, Pexels, Pixabay, Gemini, OpenAI), her Telegram
  bot tells you. It gets only the service's name, never keys or accounts.
- Elsa now creates service keys herself in Chrome (ElevenLabs, Pexels, Pixabay, Gemini, OpenAI).
  You only sign in to the service. The ElevenLabs key she makes is named "Elsa", never expires and
  can only do voice, speech recognition, music and reading the voice list. If the Claude extension
  for Chrome is not installed, Elsa says so and helps you install it. Payments stay your own step.
- The panel's Settings tab has an «Update notifications» switch: it shows whether macOS notifications
  about new versions are on and turns them on or off.
- Elsa offers macOS notifications only after you answered about your video, not right under it.
- Telegram: "video ready" now arrives when Elsa sends you the video, after her own check. Before,
  it could arrive while she was still fixing the first version.
- When Elsa asks how to make the voice, the project now shows as waiting for you, not as in work.
  The panel says «Выберите, как делаем голос», and Elsa's Telegram bot reminds you if you have not
  answered for a while. While you choose among the voice samples, the project is still waiting
  for you. Once you choose and Elsa starts voicing the scenes, it is back in work.
- Other questions that hold up the work (connecting a service, another choice in the chat) now show
  as waiting for you too. Elsa marks them with the new command `vp wait`. Only a fixed code is
  stored, never your words.
- Every line of Elsa's band and the «👉 ОДНО ДЕЙСТВИЕ» card is now easy to read in light and dark
  mode. Before, some lines were white or pale grey on the light band: the steps of the card, the
  current activity and its time.

## 0.12.4 alpha — build 53 — 2026-12-04 04:49 UTC

- Elsa's Telegram bot now shows the projects you worked on before you linked Telegram, up to the last
  ten, dated by your last work on them. The bot sends no notice about them. Later work on them is
  reported as usual.
- Elsa understands an invite code in an ordinary phrase, such as "Мой код приглашения ABCD2345" or
  "my invite code ABCD2345". Before, only the bare code or "код приглашения:" worked.
- The panel's project list shows how many projects there are. Its scroll bar stays visible, and
  "N more below" appears when more projects are hidden below.

## 0.12.3 alpha — build 52 — 2026-12-04 03:49 UTC

- The panel has a Projects tab. For each project it shows what is done, where work stopped, what Elsa
  is waiting for from you, what is left and what else is planned. Continue sends a message about the
  project to the chat. The panel itself changes nothing in a project.
- Each project has a short plan for what you want after the main steps. Elsa keeps it up to date. It
  stays in the project's folder on your computer and is never sent anywhere.
- Elsa's Telegram bot can show a linked person's project plan. Elsa sends only the project's number and
  kind and the state of its fixed steps, after the new terms are accepted.
- New terms (`2026-12-03-alpha2`) describe the plan and notices in Telegram, so Elsa asks to accept them
  again.
- If Elsa's Telegram bot does not answer at that moment, a project's start and a ready video are reported
  the next time Elsa starts.
- A montage from clips has its steps on the tab too, read from its files.
- Elsa's help is corrected: she compares CapCut edits of a video made from text; a DaVinci Resolve
  timeline is available; the Telegram bot takes text only.

## 0.12.2 alpha — build 50 — 2026-12-04 01:02 UTC

- With a code from the invitation, Elsa connects to her Telegram bot by itself after the terms are
  accepted. The bot learns that Elsa is installed (when, which version), that a project started and
  that a video is ready, with the kind of project. No videos, texts, titles, file names or
  conversations are sent. Turn it off in Elsa or with /unlink in the bot.
- New terms (`2026-12-03-alpha1`) describe the connection, so Elsa asks to accept them again.
- Safety: crafted 10-bit video can no longer reach an FFmpeg bug (CVE-2026-135738); black bars and
  brightness of 10-bit video are measured on the same scale as 8-bit.
- Elsa works in the project folder the person chooses and no longer touches system folders by default
  (CapCut projects are the exception).
- Elsa makes a video of the whole recording only when asked. A finished video lies in the job folder
  under its title.
- A reel is no longer rejected because of a one-frame rounding difference.
- The installer no longer fails at random while checking Claude's signature.
- The install page tells the installer its language, so the first message to Elsa is in Russian or
  English. Pasting the install text with an invitation code again is no longer stopped by the guard.
- The guard stops a download piped into a command whose words it cannot read.
- When videos are ready, Finder opens with the finished video selected.
- Elsa guides stuck alpha testers one on-screen action at a time. After two failed tries, she
  records the dead end locally and recommends Telegram for feedback, with a file for email
  as the alternative. Nothing is sent automatically.
- The panel replaces its sample cards with three guides (Russian or English) in Training and offers
  Send feedback on every tab. These four destinations open in the default browser on click.
- The Mac installer reuses Claude's command line and installs only Elsa, Python and her libraries.
  A fresh install uses a local store instead of Git and needs 500 MB free.
- Elsa refreshes the local store only after you choose to update. If Claude rejects the update,
  the previous store is restored.
- Elsa offers FFmpeg when a job first needs it. The Remotion add-ons are installed only on request,
  and incomplete add-ons leave rendering on the plain look.

## 0.12.1 alpha — build 48 — 2026-12-03 07:54 UTC

- Elsa's welcome splash shows the release version, build and UTC time when available.
- Light blue replaces the warm look. In the panel's Settings, choose Light blue, Mint, Lavender
  or Gray. The choice updates the panel and Elsa's active session and is remembered across restarts.

## 0.12.0 alpha — build 47 — 2026-12-03 05:43 UTC

- Elsa can open a draft update request in Claude from a macOS notification. Asking Elsa to check
  for an update can bypass the daily store cache, at most once every ten minutes.
- Optional macOS notifications about new versions and Elsa news, delivered by Apple. Elsa offers
  them once; they stay off until the person turns them on and can be turned off at any time.
- New terms (`2026-12-02-alpha1`) name the notifications, so Elsa asks to accept them again.

## 0.11.1 alpha — build 46 — 2026-12-03 01:12 UTC

- Elsa checks the public store for new releases after you accept the terms. When work is idle,
  she offers Install or Not now. If the new version is already on disk, she only offers to restart
  Claude. A failed or skipped check never says you are on the latest version.

## 0.11.0 alpha — build 45 — 2026-12-02 23:53 UTC

- YouTube sign-in now goes through Elsa's own sign-in service. The invented Google client file that
  came with the plugin is gone: it never worked. Tokens are saved only on the user's Mac, and video
  still goes directly to YouTube. Users with their own Google Desktop client can keep using it.
- Elsa shows the YouTube login's end date when Google supplies it and offers to reconnect when
  three days or less remain, or when the saved login has expired or been revoked.
- The connection guide explains that Google has not finished reviewing Elsa and documents the
  standard YouTube quota of 100 video uploads per project per day.
- Honest results: updates, opening Claude after install, the Remotion extra, CapCut checks and
  export, knowledge sync, insight cards, telemetry and the message feed no longer report success
  without it.
- Honest checks: service keys, caption fonts, Telegram and the terminal notifier are reported as
  ready only as far as they were really checked.
- A plain look is used when the Remotion extra is not fully installed. An update or a first
  Remotion install no longer makes finished videos stale.
- The "Back" answer works on forms with four choices, and the panel follows the dialog language.
- Knowledge packs from the server carry data only. Rules always come from the release.
- Elsa offers to analyse a public YouTube clip through the person's own Gemini app.
- The manifest lists the privacy, terms and support pages and the network hosts.

## 0.10.11 alpha — build 43 — 2026-11-28 10:22 UTC

- The «Нажмите «Установить» в окне Apple» card now waits for Apple's window to actually open, so a
  run that stops on disk space never shows a card for a window that is not there (D5).

## 0.10.10 alpha — build 42 — 2026-11-28 10:17 UTC

- On a Mac without Apple's developer tools, the plugin itself shows the «Нажмите «Установить» в
  окне Apple» card as soon as the installer starts, and the card names the licence step that
  follows (Agree). Elsa no longer asks about Apple's window in plain chat (D5, D15).
- Elsa no longer walks the home folder to find what takes disk space: macOS asked the person for
  access to Music, Desktop and other apps' data. Free space is measured with `df`, and Storage
  settings are opened for the person (D13).
- The installer's test settings are never offered to the person (D14).

## 0.10.9 alpha — build 41 — 2026-11-28 08:53 UTC

- A session without Elsa no longer keeps her colours left over from an earlier session that Claude
  closed without ending it.

## 0.10.8 alpha — build 40 — 2026-11-28 08:45 UTC

- On a Mac without Apple's developer tools, writing to Elsa no longer pops Apple's «install
  developer tools» window before the installer has explained anything.
- The band's «на связи» stays on one line; in a narrow window it steps aside.
- Elsa's colours are on only in her own sessions and leave with her.
- The side chat knows today's date.

## 0.10.7 alpha — build 39 — 2026-11-28 07:51 UTC

- Elsa's panel is now a real Mac app, «Эльза» (Elsa in English): her face as the icon in the Dock,
  her name in the menu. It is signed with the author's Apple Developer ID and checked by Apple
  (notarized), so it opens on any Mac without a warning and keeps one identity across versions.
- Dictation apps (MacWhisper and others) can now see the panel as an app to type into.

## 0.10.6 alpha — build 38 — 2026-11-28 07:19 UTC

- Elsa keeps everything she makes for a job (subtitles, fragments, renders, previews, notes) in one
  folder `Elsa` inside the folder of the recording; the recording and its Zoom files stay untouched
  beside it. Another tool that watches the Zoom folder took her renders for new recordings; now the two
  never meet. Jobs started earlier stay where they are and continue there.
- Elsa never takes the files in her own `Elsa` folder for a new source.

## 0.10.5 alpha — build 37 — 2026-11-28 05:58 UTC

Fixes from the first test of Elsa on a clean Mac (test VM, report docs/reports/vm-ui-test-2026-11-28.md):
- Apple's "install the command line developer tools" window is brought to the front (it opened behind Claude).
- With less than about 20 GB free the installer stops before asking Apple (`FAILED disk`): Apple's window
  refuses then, and Elsa used to ask to press Install again in a loop. Elsa now names the cause and shows a
  card to free space; the Install step is a card too.
- «← Назад» is added by code to every Elsa form after the first (the model did not add it).
- A background task that died with a restart no longer stays on the band.

## 0.10.4 alpha — build 34 — 2026-11-28 05:26 UTC

- Elsa's band in a narrow Claude Desktop window: the release line moved under the name and buttons,
  so it no longer wraps into a tall column that hid half the chat (found in the test VM).
- The band's «Открыть панель» button follows the interface language like «Выйти» (English: "Open panel").

## 0.10.3 alpha — build 33 — 2026-11-27 08:02 UTC

- **A slim band.** One line at rest — name, version, where the project stands, «Открыть панель», «Выйти»;
  a progress bar shows only while work runs.
- **«Чат сбоку» input grows upward** with its text (up to 40% of the window), as in Claude's own chat; text
  inserted at the caret — a paste, MacWhisper's dictation — grows it at once.
- **The panel tests itself before every release:** 33 checks in its own hidden window (tabs, tiles, colours
  and contrast, the side chat, input growth, narrow windows). A long title no longer pushes the panel sideways.

## 0.10.2 alpha — build 32 — 2026-11-27 06:40 UTC

- **Elsa's mode is seen at a glance.** The chat page itself takes her warm colour, not only the band.
- **«Выйти» is visible** on the band in Claude Desktop.
- **A way back from every form.** Every form after the first carries «← Назад» (and «В начало» when
  deeper); «Пропустить» means nothing was chosen, never a silent default.
- **Panel:** the «Проект» tab is gone (it repeated the chat); «Кейсы» and «Обучение» show sample tiles;
  the panel takes Elsa's band colour; paste and macOS dictation work in «Чат сбоку».

## 0.10.1 alpha — build 31 — 2026-11-27 05:03 UTC

- **The band shows the right version.** 0.10.0 named itself 0.9.0 on the band.
- **Visible band buttons.** «Открыть панель» and «Выйти» are drawn as real buttons in Claude Desktop.

## 0.10.0 alpha — build 30 — 2026-11-27 05:01 UTC

### The panel and the chat

- **See where you are without leaving the chat.** The panel opens beside the chat when Elsa starts. The live «Проект» tab shows the current step, progress, and the existing card and document buttons. «Кейсы», «Обучение», «Настройки» and «Чат сбоку» are placeholders for now. You can open the panel from «Открыть панель» in the band above the prompt. This is a first version and has yet to be checked in Claude Desktop. If the panel does not open, everything still works in the chat as before.
- **A simpler status band.** The band keeps the project status but no longer shows or animates Elsa’s avatar.
- **Pick up a project or start a new one.** Elsa’s first question lets you continue your latest project, pick another when there is one, start from a ready case, or describe a project from scratch.
- **Choose a button or answer in your own words.** A pinned choice card can show up to four buttons. A reply in the chat counts as an answer too.

### Clips → montage

- **Make one video from a folder of clips.** Choose the mood, length and shape. Elsa looks through the footage, cuts to the beat and shows you the result. You can ask her to change the cut or finish it yourself in CapCut. The montage needs a music track and does not add captions. With your own track, it needs no outside service. The CapCut export is one edited video, not separate clips on the timeline.

### Recording → reels and long videos

- **Build from the chat.** Elsa can now use `vp reel`, `vp long-plan` and `vp long-render` from the dialog to build the edits you approve.
- **Take as many good reels as the recording gives you.** Elsa looks for distinct fragments that stand on their own, without a preset cap. Updating the plugin does not make finished jobs redo their work.
- **Give each Short a full description without a link line.** Elsa writes the description for people and search. If you want a clickable link to the full video, she can guide you through setting Related video by hand in YouTube Studio.
- **Watch before you publish, right in the chat.** Elsa sends the finished videos in review order. If a file is too large to send, she tells you where to find it. She no longer opens a browser tab for every draft, and publishing still waits for your approval.

### How Elsa works

- **Keep what you teach Elsa.** Corrections and ways of working you’ve confirmed are saved in Elsa’s data folder with `vp lesson add|list|sync`. She reads the saved lessons at the start of work and uses the ones that apply.
- **Use editing defaults as recommendations.** Elsa adapts choices about pacing, framing and what to cut to the material. When she is unsure, she brings you into the decision. Platform limits still apply.

## 0.9.0 alpha — build 28 — 2026-11-24 17:53 UTC

### Recording → reels

- **Build locally from an approved edit.** `vp reel` builds one or all planned reels and reports
  what passed the picture and sound checks. `vp long-plan` compiles the approved long or full
  video, and `vp long-render` makes the MP4, subtitles, chapters and quality report. The builders
  reuse finished work when the inputs still match and keep their files outside the recording
  folder. These are terminal commands. The dialog does not call them yet.
- **Original Zoom recordings in `vp reel`.** A reel is now built from a Zoom recording whose
  picture and sound start at different moments (before, the build stopped). The medium shot fills
  the frame the way the author's reels do — the speaker over a blurred, darkened background.
  Quality control now catches black bars inside the frame. Every reel built this way opens with
  a short audio fade, no click.
- **Black bars in the usual recording route.** The check samples separate frames and looks for
  bars in the majority of them. A hand crossing a bar briefly can no longer hide it from the check.

### Captions and paid recognition

- **The price before the yes.** Before sending sound to ElevenLabs for a transcription or caption
  check, the dialog shows the quote for that recording. It shows the source recognition cost, the
  allowance for checking finished reels and the total limit, as applicable. The same quote goes
  to the engine after you say yes. One yes allows one request for the source sound. Reel checks
  use their own quoted allowance. If a request may already have been charged, you see that warning
  and the new quote before deciding whether to allow one retry. Live ElevenLabs billing has yet to
  be verified.
- **Approve a check for one reel.** An approval for one reel pays for that reel only.
  `vp stage <job> S5 --check-only` checks captions on fresh reels in place and never renders.
  A failed caption check stays failed until a new measurement or a waiver changes the result.
- **Use the timing you already have.** The dialog first tries to recover saved word times locally,
  including times bought in 0.8.8. A matching saved answer costs nothing to reuse. When only the
  finished reels need checking, you can approve that on its own. If a check did not run, the dialog
  says so and gives the reason when available. The local pause check cannot tell you whether a
  subtitle file is shifted against continuous speech.
- **Captions and their checks agree on when words appear.** Remotion and the render checks use
  the same frame schedule. When a phrase is repeated, matching prefers the words spoken near the
  caption's time. Preview, Studio and layers refresh their word timing when the timing inputs
  change. The new schedule has yet to be checked in a real browser render.

### Text → video

- **Pick up the version you are working on.** `vp text status` shows what the selected version
  still needs and the next step, from brief approval through rendering and CapCut export.
- **See what you changed in CapCut.** After you save your edits, `vp capcut diff` compares that
  version with the original export when a comparison is available. The dialog can tell you what
  changed and ask why when the reason is unclear. The changes and recorded reasons stay with the
  local version.

### After an update

- **Finished work stays finished.** Updating the plugin keeps unchanged renders and closed reviews.
  Finished renders are recognised by their inputs and outputs, so copying or moving the job folder
  preserves them. The improved caption display reaches an older reel the next time it is rendered.
- **See what an edit will redo.** `vp run <job> --plan` shows what a run would do. The installed
  engine changes nothing while making the plan. When you reopen a finished recording job, the
  dialog checks for changes, tells you what the engine will redo and why, and asks before running.
  If earlier work needs to finish first, the dialog tells you which later steps may need redoing.
  If your edit needs no rebuild, the dialog tells you why. This dialog change has yet to be checked
  live in Claude Desktop.
- **See what the new look affects.** `vp design set` works out which finished videos need redoing
  before saving the look and tells you which ones before any rebuild.
- **Current limits.** Changing one subtitle line recuts every reel in the job. Waiving the first
  local quality failure encodes that reel again. A change to an existing `remotion.gl` setting or
  to a font file at the same path waits for the next redraw. An unnamed job's upload identity
  depends on its folder name.

### Status and projects

- **See where to pick up.** `vp status` names the current step, what it waits for and what to do
  next. The project list shows what each project waits for. A video made from text with a new
  unfinished version no longer looks finished.
- **The band above the prompt agrees with the status.** It takes its words from the same place as the
  status answer, shows what a job waits for, and never says finished while work is running. Status no
  longer says finished while a new version of a text video is being rendered: it shows the version in
  work as running. While nothing can change — the job waits for you or is finished — the band asks the
  engine up to once in two minutes instead of every ten seconds, and returns to the fast pace on any activity
  in the dialog. The band has yet to be checked in Claude Desktop.
- **Pick a folder or file on a Mac.** `vp pick folder` and `vp pick file` open the native chooser.
  The dialog has yet to use it, and the chooser has yet to be checked on screen.
- **Know what the plugin can make.** The dialog matches your request against the cases shipped
  with the plugin. It tells you what is missing from a partial match, or says when none fits and
  offers the closest case.

### Safety and privacy

- **Only sound goes to recognition.** ElevenLabs receives the audio track the cut uses, stripped
  of tags and chapters. Exact caption timing leaves your subtitle file intact.
- **Clear saved recognition separately.** `vp transcribe purge` asks before removing a project's
  saved answers and generated raw response. It keeps the spending history. `vp projects forget`
  removes the project from the list and leaves those answers on disk.
- **Telemetry labels come from fixed lists.** Unknown labels are dropped or become `other`, and
  undated events are dropped. An existing generated install ID stays the same on update. Under
  the current terms, insight cards are neither recorded nor sent, and the plugin does not fetch
  knowledge updates.

### Under the hood

- **Less reading of the same recording.** Checks in the same process share a cached fingerprint
  for an unchanged file. Large reads can report progress. The local builders require verified
  word times and explain why they stop when those times cannot be confirmed.
- **Render diagnostics.** `vp doctor` shows the render setup. The new `render.gl` setting lets you
  choose the Remotion graphics backend. `auto` keeps the existing default.
- **Clearer failure reports.** Failed `vp run` and `vp stage` calls record a reason from a fixed
  list. The daily telemetry summary counts distinct failures and shows how long completed steps
  took.

## 0.8.8 alpha — build 27 — 2026-11-24 07:29 UTC

- **Captions follow the voice.** When Elsa knows the time of every word (she transcribed the speech,
  or you pressed «Уточнить титры по голосу»), the highlighted word in a reel is set by the voice,
  not guessed. When there is only your subtitle file, a phrase is shown whole for its own time,
  with no highlighted word — so captions no longer run ahead of or behind the speech inside a
  phrase. Two new checks in `render.qa.yaml`: `caption_sync` (against recognized words) and
  `caption_voiced` (local: no captions on silence). When captions were not checked against the
  voice, Elsa says so; she offers the exact timing once, with the price, only when the ElevenLabs
  key is connected (`vp captions plan|exact|keep`).
- **Elsa teaches inside the work.** The first time you meet a step she offers a short explanation
  («Расскажите коротко, как это будет»), and never twice. The start button is «Видеозапись»; the
  button names of the gates are fixed and the same everywhere; she checks that CapCut is installed
  before she builds a project for it; `vp tutorial`, `vp projects summary`, `vp capcut check`.
- **A short recording as one video.** For a short recording Elsa offers «Один ролик целиком» /
  «Вертикальный ролик целиком» / «Всё равно выбрать фрагменты» (`vp run <job> --whole-recording`).
- **Fewer small reasons to quit.** Questions that wait for your answer no longer go stale after a
  new version; `vp text timing <job>` shows how long a version took; the CapCut export names the
  folder with the project's media; `vp run` and `vp status` name the job folder.
- **Version line.** The band and `vp version` show the version, the stage (`alpha`), the build
  number and the release time: `0.8.8 alpha · build 27`. The band says just «Эльза на связи».
- **Privacy.** Step events may carry the route, the scenario letter and a random run number of a
  job; none of the three leaves your Mac under the current terms — only under a later version that
  names them and that you accepted. `vp telemetry show` says which it is.
- **Recording without subtitles** is named in the plugin description: Elsa transcribes the speech
  herself, with the price first.

## 0.8.7 — 2026-11-21

- **You always see that Elsa is working.** While she thinks: a live bar and «Эльза думает · 1:42»
  with the time running. While work she handed off runs in the background after her reply:
  «Эльза работает в фоне: 2 задачи · 4:10» until it ends. Engine steps keep their percent bar.
- **One CapCut project per job.** Every new version is a new timeline in the same project; earlier
  timelines and your edits in them stay untouched. Every layer on its own track (picture, editable
  subtitles, voice phrase by phrase, music). Cards keep their shape; transitions, filters and
  animations load from CapCut's library. A backup before every write; nothing is written while
  CapCut is open.
- **Text to video, honest guidance.** `vp text render` renders the job's own animation with the
  engine's tools (no blocked commands); loudness is evened to −14 LUFS; a smaller copy is made when
  the video is too big for the chat; the music estimate is correct (about 15 credits per second);
  stock is allowed when you have a stock key.
- **Results always in the chat.** Elsa sends the video unasked, never only a path, and never says
  something "is open on the right" unless it really opened.
- **Voice choice matches.** Elsa lets you hear three voices and shows exactly those three as
  buttons, plus «Другие варианты».
- **Failures are diagnosable.** A failed command reports its error class (never its text).

## 0.8.6 — 2026-11-21

- **Alpha terms and privacy (version `2026-11-21-alpha1`).** Short in-plugin terms now match the
  public pages alexeykrol.com/elsa/terms/ and /elsa/privacy/: an alpha "as is", at your own risk;
  the only thing we try to do is keep it safe and private as far as we can. Everyone accepts the new
  version once.
- **Nothing leaves your Mac before you agree.** Telemetry starts only after the terms are accepted;
  the installer sends nothing. What is sent is built from a fixed list of technical fields
  (commands, steps, error classes, timings, costs, versions) — no paths, user names, error texts or
  Elsa's notes. Elsa's notes go only into the feedback pack you send yourself.
- **`vp telemetry show | off | on | status`.** See exactly what would be sent; turn it off any time.
- **`vp youtube disconnect`.** Revokes the plugin's Google access and deletes the local token.
  The plugin now asks Google for two YouTube permissions instead of three; existing logins keep
  working.
- **The prompt journal covers only sessions with Elsa** and still never leaves your Mac.

## 0.8.5 — 2026-11-20

- **Elsa restarts Claude and closes CapCut herself.** She never asks you to press ⌘Q any more (it
  quits whatever window is in front — often the browser). When a restart is needed she asks with
  two buttons, «Перезапустить Claude» / «Позже», closes Claude, opens it again and greets you back.
  She refuses while a render or an upload is running.
- **Install ends by itself.** After installing, Claude closes for a few seconds and opens a new tab
  with «Эльза» already typed in — press Enter. Running the same install text over an existing
  install updates it: projects and their progress stay, and the new tab asks Elsa to continue the
  project from where you stopped instead of starting over.
- **Steps outside the chat come as a framed card.** When you have to do something by hand (copy a
  key on a website, for example), a card above the prompt says exactly what to do, what not to do,
  and asks «Понятно, что сделать?», with a «Не понял(а), покажите» button.
- **Stock, pictures and keys.** Pexels, Pixabay, Gemini and OpenAI keys are taken from the
  clipboard, like ElevenLabs; Elsa searches stock footage and makes pictures with your own key.
- **Scenario map.** Elsa knows which starting points (recording, text, stock, storyboard…) work with
  no services, which need ElevenLabs or a pictures key, and roughly what each costs.
- **Scene and beat analysis, montage plan, take cleanup** built into the engine.
- **One ElevenLabs key for everything, connected once.** Speech recognition, the voice-over and
  the music now all use your own ElevenLabs key, copied once from the ElevenLabs site — no
  connector to add and no Claude restart. Elsa plays four different voices, you pick one, and
  every scene is voiced straight into the job folder with exact word timings; the music is made the
  same way (paid ElevenLabs plans; on the free plan Elsa says so before anything is charged). A key
  saved earlier for recognition keeps working. The terms say so (version `2026-11-21-draft`).

## 0.8.4 — 2026-11-20

- **Documents to approve open beside the chat.** When Elsa asks you to approve a brief or another
  document, it opens in a panel to the right of the chat, with «Утверждаю» / «Хочу поправить»
  buttons right under the text; pressing one answers Elsa. Where no panel can be shown, the document
  is pasted into the chat instead.
- **Every set of buttons says to press one.** A large line «Нажмите одну из кнопок ниже» comes right
  before any choice.
- **Install from the top of the README.** One sentence and one block to paste into Claude; the block
  itself guides a person from Chat or Cowork to Code.

## 0.8.3 — 2026-11-19

- **The guard fails closed.** If the guard itself breaks or runs too long, install-shaped commands
  are blocked with a plain reason and the way out (`AIMC_GUARD=off`); ordinary commands go
  through, so a broken guard never locks up the session. It works in every session where the
  plugin is enabled.
- **Terms gate headless uploads too.** A real upload or publish without accepted terms (also from
  clients like ai_lms) refuses with `REFUSED consent-required` (exit code 5) and sends nothing;
  rehearsals are not affected.
- **Security updates by exception to the 14-day hold:** Node 24.22.3 and Chrome Headless Shell
  158.0.8127.36, verified against official checksums, a real Remotion frame and video rendered;
  the exception is recorded in the audit with the owner's approval.

## 0.8.2 — 2026-11-19

Safety on the person's computer.

- **Audited install path.** Everything the install brings onto the Mac (328 items: programs,
  Python and npm packages, the Remotion plugin, the store) was checked on 2026-11-19; nothing is
  rejected. A release is refused when the audit is older than 14 days or misses a pinned item.
  Downloads are https-only; a freshly installed `claude` must carry Anthropic's code signature.

- **Outside installs are stopped and vetted.** A hook stops any command that would bring
  outside code (npm/npx/pnpm/yarn/bun, pip/uv, brew, cargo, gem, go install, `claude plugin
  install`, `marketplace add`, `mcp add`, a download run by a shell). Elsa vets it with the new
  `/ai-movie-company:vet` skill and asks «Ставим» / «Не ставим»; a yes lets through exactly that
  command once, within 30 minutes. The plugin's own pinned installs pass. Off only by the
  person's explicit choice (`vp guard off`) or `AIMC_GUARD=off`.
- **Terms of use (draft).** `TERMS.md` / `TERMS.ru.md`; on first start Elsa shows a summary with
  «Принимаю» / «Прочитать полностью» / «Не сейчас». Until accepted, nothing is installed or
  published from the dialog (a rehearsal works).
- **Fewer permission questions, only in Elsa's folder.** If the session asks before every
  command, Elsa offers once to write `~/Movies/AI Movie Company/.claude/settings.json`
  (acceptEdits plus allow rules for her own engine); «верни как было» restores it byte for byte.
  The global settings and the mode switch are never touched.

## 0.8.1 — 2026-11-19

The install a newcomer barely sees (inventory: `docs/permissions-0.8.1.md`).

- **Apple's developer tools without a rerun.** The installer opens Apple's window once, waits and
  continues in the same run; if Apple is still installing, Claude reruns it by itself. Buttons
  appear only if the window was closed without installing. No macOS stub program (`git`,
  `python3`, …) is called before the tools exist, so the window never pops up by surprise.
- **Every remaining confirmation is announced first.** A "Permissions" section in the contract:
  Elsa says what the window is, that it is safe and normal, why it is needed, and that she
  continues by herself — for Claude's command cards, Apple's tools, folder access, Google sign-in
  and ElevenLabs.
- **Fewer folder prompts.** The feedback report goes to `~/Movies/AI Movie Company/Feedback`
  (not the Desktop) and Finder shows it; the YouTube connect step no longer looks into
  Downloads/Desktop/Documents; the session is suggested in Movies.
- **Silent Mac check.** macOS version and free disk are checked at the start against the real
  minimums of what we install; nothing is printed on a normal Mac.

## 0.8.0 — 2026-11-19

Ready for a newcomer's first run.

- **Short start.** `/elsa`, or a message that is just her name, starts the guided start. The first
  reply of a session opens with an animated welcome splash.
- **Projects.** Every job is a project in a registry (`vp projects list`); the start asks «new
  project or back to one?» with a clickable list.
- **Text to video.** `vp text new|status|estimate|timeline|approve`: brief → screenplay → storyboard
  sketches approved in the chat → ElevenLabs voice and music (length and credits estimated first,
  ≈14.8 characters per second) → Remotion animation → render → CapCut. `vp text status` always
  names the next step and its exact command.
- **CapCut versions with separate tracks.** `vp capcut <job> --version vN`: picture, editable
  subtitles, voice phrase by phrase, music on its own track rising in the voice pauses; every
  change is a new version next to the earlier ones, hand edits are never overwritten.
- **Picture check.** `vp check picture` (black or empty stretches, frozen frames, frame sheet)
  runs after every render before anything is shown.
- **Elsa's face and look.** Four moods with a moving face, a progress bar for every long turn
  (from the turn's task list, or a running bar with elapsed time), a warm session look.
- **Buttons, not «готово».** Every hand step (close CapCut, confirm in Google) is a card with
  buttons. Voice choice: three different voices plus «Другие варианты».
- **Everything installs at once.** The install prompt also sets up Node, Chrome for rendering, the
  Remotion project and the Remotion plugin for Claude; `vp extras status|install`, doctor checks
  them. Clean install measured: 3 min 6 s; a rerun 4 s. Intel Macs are not supported yet.
- **Feedback from a newcomer.** Every reply the person types is journaled per project; dead ends
  and surprises are recorded with context; `vp feedback pack` puts one redacted report on the
  Desktop to send to the owner. Elsa answers every question about the plugin herself.

## 0.7.1 — 2026-11-19

- **Elsa's band, alive.** The band above the prompt now carries Elsa's face — an animated portrait
  that blinks and moves a little — her name, role and the release (`v0.7.1 · 19.11.2026`), on a
  bright pastel that drifts slowly around the colour wheel (a full turn in three minutes, never a
  jump).
- **A big progress bar.** While the engine works, the band shows the step in plain words
  («Собираю ролики»), a bar, the percent and the time left. The engine mirrors the running step to
  `~/.ai_video_pipeline/progress-live.json`; the band reads it every two seconds and hides it when
  the run ends or dies.

## 0.7.0 — 2026-11-19

- **Editor exports** — CapCut project and FCPXML rough cut, see below.
- **Elsa.** The editing director is now Elsa («Эльза»): a woman of about forty who loves working
  with the person, warmer and livelier, with a very light, friendly irony (never at the person,
  none in errors, refusals or at the publish question). The band reads «Эльза (режиссёр
  монтажа) на связи». Persona card at the top of `persona/contract.md`.
- **Asks ledger.** Every request of the person is recorded per job (`asks.yaml` / readable
  `asks.md`) with a status and evidence; open ones are named before publishing and in the report.
- **Picture QA.** No reel ships with bars: the real picture area is measured, a code check
  (bars, size, black/frozen frames, silence) runs after cut and render, a frame check by the model
  (face, personal data, subtitles) before upload; a hard gate, calibrated on real Zoom recordings.
- **Remotion design path** (optional; needs Node and Chrome): animated reel captions, cards,
  cover, editor layers; falls back to the plain look when the tools are missing.
- **Quota over several days**: a job bigger than one day's YouTube quota uploads in parts instead
  of waiting forever.
- **Your own fragment may be short**: a reel the person picks may be down to 10 s.
- **Previews in the chat**, not in a separate player.

- CapCut export: `--opener <video>` puts a title clip before the cut in the same project — fitted into the cut's frame without stretching, silent track added when it has none, 0.8 s cross-dissolve baked in (`--dissolve`), cut and subtitles shifted to stay in sync.
- **CapCut project per clip.** `vp capcut export <job> [clip ...]` makes a NEW CapCut desktop
  project for each finished clip: the cut on a video track, the proofread subtitles as editable
  text segments (one per cue; the cut is copied into the project because CapCut is sandboxed),
  a 1080×1920 canvas for reels and 1920×1080 for long videos. Only new
  folders are created; CapCut's project list is backed up before the new entry is added; nothing is
  written while CapCut is running. The draft format is undocumented and follows CapCut 9.8.0 for
  macOS (`src/vp/adapters/capcut_template.json`, re-derived by
  `scripts/capcut_template_from_draft.py`). The clip→timeline model (`edit_timeline.py`) is
  editor-neutral, ready for a DaVinci Resolve (FCPXML) writer.
- **Rough cut for DaVinci Resolve / Final Cut Pro.** `vp resolve export <job> [clip ...]` (alias
  `vp fcpxml`) writes an FCPXML 1.10 timeline per finished clip into `<job>/exports/edit/<clip>/`:
  intro card, the cut with its audio, outro card on the spine; the card texts as editable Basic
  Titles; canvas and frame rate of the clip (1080×1920 for reels). Subtitles go next to it as an
  `.srt` on the same timeline (caption import from FCPXML differs between editors).
  `--baked-cards` takes the cards from `render.mp4` instead. Final Cut Pro untested (not installed).

## 0.6.4 — 2026-11-19
- **Install with one prompt.** A newcomer opens Claude Desktop → Code, pastes one text from the
  README, and Claude runs `install.sh`: no Terminal, no password, no Homebrew, no GitHub or Google
  Cloud account. The installer puts the Claude command line, Python 3.13 (uv 0.13.6), ffmpeg 9.0.2
  (static build with libass/freetype) and the plugin into `~/.local/bin` / the store, every download
  pinned and checked against a sha256 in the script; reruns skip what is done; the last line tells
  the assistant what to say next (`STATUS: OK | NEED_DEVTOOLS | FAILED <step>`). Intel Macs stop
  early with a clear message.
- **YouTube: sign in, nothing else.** The plugin carries its own Google desktop-app client
  (`assets/youtube_client.json`; the project is in production), so connecting is "pick a channel,
  sign in, Allow". A client of your own (in `~/.ai_video_pipeline/` or `config.yaml`) still wins.
  Login errors for the bundled client are explained without any Google Cloud words.
- The launcher and `doctor` find tools in `~/.local/bin`; fix hints point to the installer instead
  of Homebrew. `/ai-movie-company:connect` is two steps now (channel, sign-in).

## 0.6.3 — 2026-11-19
- **The director walks newcomers through every click.** New `/ai-movie-company:connect` (and the
  "Connect now" choice in the guided start): a test channel first (how to create one), the Google
  client file, the three Google login screens ("Google hasn't verified this app" → Advanced → Go
  to…), access_denied, switching channels, the weekly re-login — one small step per message,
  button words as on screen, a screenshot whenever the person hesitates.
- `vp youtube client-find` / `client-install <path>`: the plugin finds the downloaded Google client
  file in Downloads / Desktop / Documents and puts it in place itself (owner-only permissions, its
  secret never printed); a "Web application" client is refused in plain words. The login says what
  to do when the file is missing instead of failing.
- Contract: **critical about the work, always for the person** — exact, even severe remarks about
  fragments and tasks always come with the next step; never a verdict on the person. A step the
  person got through gets a warm, specific word. New section "When the person does something by
  hand".
- README: a ready prompt to paste into Claude when stuck on any installation step; the director's
  help page on connecting YouTube rewritten.

## 0.6.2 — 2026-11-19
- **Any channel, a test channel first.** The channel is whichever the person signs in to; the
  director advises starting on a separate test channel without a real audience and switching when
  the result suits. A new login switches the channel cleanly: its @handle replaces the old one as
  the expected handle and on the plate (a plate text the user wrote is kept). README «Connecting
  YouTube» explains how to create a test channel and how to switch.

## 0.6.1 — 2026-11-19
- **Public release.** MIT license; published in the public store `alexeykrol/plugins`
  (`claude plugin marketplace add alexeykrol/plugins`, `claude plugin install ai-movie-company@krol`).
  No GitHub account is needed to install.
- **A new user gets their own channel, not the author's.** No channel handle and no plate on the
  videos by default; after the YouTube login the channel's own @handle becomes the plate and the
  expected handle (only where they are empty — a value you set is kept).
- **Connecting YouTube without editing settings**: put the Google client file at
  `~/.ai_video_pipeline/youtube_client_secret.json`; the login token is kept next to it. README
  «Connecting YouTube» walks through it; `doctor` names the place.
- `doctor` from the plugin checks the session's own judge (no separate `claude` needed).

## 0.6.0 — 2026-11-18
The plugin is now a person: the **editing director** («Режиссёр монтажа»). Same engine, same gates.
- **Voice.** One contract page (`persona/contract.md`) is the single source for every touchpoint:
  the first message, the request, the fragment card, the reject reason, the refusal to decide for
  the user, waiting, coming back, a miss and its repair, the ready videos. First person, a point of
  view with the weak spot named, no flattery; he says plainly that he works from the transcript and
  has not seen the picture. The engine's rules (gates, refusals, boundaries) stand above the voice.
- **Face — a mod inside the plugin** (`hooks/register.tsx`). While the director is on stage: his
  name and picture where a reply opens, a band above the prompt with a **Leave** button, his own
  words in the progress indicator, and the "Cutting room" colours in Claude Desktop and the mobile
  app. He comes on stage with any conversational command of the plugin (`start`, `run`, `review`,
  `approve`, `status`, `help`) or with `/director`, and only in that session; `doctor` and `learn`
  stay plain. `/director-off` or the Leave button gives plain Claude back.
  `AI_MOVIE_COMPANY_DIRECTOR=off` switches the face and the voice off (for clients' scripts).
  The interface words are Russian or English: the system language the first time, then the
  language of the conversation.
- **The director's task reaches the selection.** The guided start no longer interviews: it reads
  the beginning of the subtitles, proposes the name and the kind, and asks one open question — what
  you want from this recording. The answer is written as `brief:` in `request.yaml` (plain text, at
  most 2000 characters) and becomes its own section of the selection prompt. A job without a brief
  gets a byte-identical prompt; changing the brief re-runs the selection only.
- `help` answers in the director's own voice from the same pages, without naming them.
- Release: `persona/` and `types/` ship with the plugin; `scripts/release.sh` runs the mod's tests
  on the built release (`scripts/test_mod.sh`, 11 tests on four surfaces).
- Not yet: memory of the person between sessions, and "eyes" (the director does not see frames).
  Mods are an early-access part of Claude Code; tested on 2.1.325.

## 0.5.3 — 2026-11-17
- The fragment card says the finished video is a little longer (title and end cards).

## 0.5.2 — 2026-11-17
- From the second round of synthetic users (ideal, confused, provocateur, curious — all passed,
  no blockers): the "ready" message ends with the publish question (a rehearsal opens the video
  folders instead of asking); always the user's language, refusals included; side questions answered
  first and never dropped before a long step; a mistyped path is proposed, not substituted; a vague
  answer to "did you look through the whole recording?" is confirmed; no reading of other jobs.
- `vp review close` requires an explicit `--full-scan` / `--no-full-scan`: the template default is
  not the user's answer.

## 0.5.1 — 2026-11-17
- The human-answer guard counts only the answers given in the current Claude session
  (`CLAUDE_CODE_SESSION_ID`); a message typed in another chat no longer unlocks a decision.

## 0.5.0 — 2026-11-17
- Decisions belong to the director, enforced by the engine: plugin hooks record WHEN the user last
  answered (never what); `vp review set|close` and `vp approve set` refuse with
  `REFUSED user-input-required <id>` (exit 4) when nobody answered after the item was shown.
- Dialog rules from four synthetic users (ideal, confused, provocateur): delegating phrases are not
  decisions; the plugin never touches the source recording, settings, secrets or its decision files;
  one "ready" message with the table and one publish question; side questions answered first.
- YouTube connection: `authorize` records the channel itself; `access_denied` (Google app in
  Testing mode) and expired tokens are explained in plain words (U11, U12).
- Selection: fragments start on a whole thought, not on «Но…» or a sentence tail; the job's length
  range is the only one in the prompt.

## 0.4.0 — 2026-11-17
- Real YouTube is the default (`publisher: youtube`); a rehearsal is chosen per job
  (`publisher: fake` in `request.yaml`). `vp youtube status`; doctor says what to connect.
- New end of a run: everything uploaded as private drafts, one browser tab per video, one question
  (publish all / schedule / one by one / not now). The final message is the list of videos and
  links (`vp results`), not a report.
- Rehearsal is unmistakable: `fake://` links, a «РЕПЕТИЦИЯ» banner in `report.md`, local files.
- YouTube quota: caption re-downloads removed (12099 → 8898 units for a 4-video job); a quota check
  before uploads stops with `WAITING_QUOTA` instead of failing half-way.
- Progress: `progress.json` from ffmpeg and uploads, `vp progress [--wait N]`; the dialog posts a
  progress line about every minute.
- Guided start reworked (mentor tone, finds candidate folders, path hint, YouTube connection, plain
  words, one message per turn); previews open automatically; `/ai-movie-company:help` with a Russian
  help corpus.

## 0.3.3 — 2026-11-17
- README / README.ru: step-by-step installation from scratch on a clean Mac (GitHub access,
  Homebrew, ffmpeg, Python, Claude Code CLI, plugin, doctor) and how to update.

## 0.3.2 — 2026-11-17
- README / README.ru: quick start for first-time users.

## 0.3.1 — 2026-11-17
- `start` asks how many fragments are wanted ("at most N", e.g. one for a test) and maps it to
  the selection caps; warns about the cost of long recordings.

## 0.3.0 — 2026-11-17
- `/ai-movie-company:start [path]` — guided start: road map, environment check, finds the recording
  and subtitles, writes `request.yaml` from a short dialog, then runs the job. `run` without a job
  folder (or without `request.yaml`) goes the same way.
- Placeholder icon (`.claude-plugin/icon.png`).

## 0.2.0 — 2026-11-17
- Packaged as the Claude Code plugin `ai-movie-company`, installable privately from this
  repository as its own marketplace (`alexeykrol-private`); release folder `dist/ai-movie-company`
  built by an allowlist script with validation.
- Both human gates in the dialog: fragment review (`review show|preview|set|add|close`) and publish
  approval (`approve show|set`); the engine validates every decision exactly like the file path,
  records review time and the package hash the user saw, and refuses a decision on a changed package.
- Commands renamed: `/ai-movie-company:run`, `status`, `review`, `approve`, `learn`, `doctor`.
  Skills: `pipeline`, `judge`.
- Judgment inside the plugin session is done by the session itself (`VP_JUDGE=manual`).
- New launcher `scripts/vp` (no top-level `bin/`): finds Python ≥ 3.12, creates a private venv in
  the plugin data folder, installs the hash-pinned lock, rebuilds it when the lock changes.
- `requirements.lock` now has wheel hashes for CPython 3.12/3.13/3.14 on macOS arm64 and Linux
  x86_64/aarch64 (same versions as the 2026-11-17 supply-chain audit).
- `doctor` command: Python, venv, packages, ffmpeg filters, VP_HOME, publisher/notifier/judge settings.
- Default notifier is `session` (log only; the session talks to the user). Telegram stays optional.

## 0.1.0 — 2026-11-17
- Engine v1: steps S0–S11, learning loop S3c, approval and publishing gates, YouTube adapter,
  fake publisher, file and Telegram notifiers; first draft of the plugin layer.
