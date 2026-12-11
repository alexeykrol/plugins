# Tools of the case `reels-from-stream` (v0.1)

Fixed, shipped scripts. Python 3 stdlib + ffmpeg/ffprobe + Google Chrome (graphics and covers).
The engine runs them as `sys.executable -I tools/<name>.py <job> [args]` with cwd = the job folder;
each tool puts its own folder on `sys.path`, so `_common.py`, `_plan.py`, `fxlib.py` load from it.

- `<job>` = the job folder `…/<recording>/Elsa`; its parent holds exactly one `*_cut.mp4` (the recording).
- Inputs of the engine read by the tools: `<job>/_cut.json` (measured word times),
  `<job>/subtitles.srt` (proofread subtitles, cue numbers), `<job>/fragments.yaml` (reels after review).
- Work files and outputs: only `<job>/case/`. The recording is never written.
- ffmpeg/ffprobe: env `VP_FFMPEG` / `VP_FFPROBE`, else `PATH`. Chrome: env `VP_CHROME`, standard macOS
  places, then `google-chrome`/`chromium` on `PATH`; a plain error if absent.
- Exit codes: **0** ok · **1** check failed (the printed lines say what) · **2** cannot run (missing
  input, program, decision). Messages are plain Russian lines; `СТОП: …` precedes a stop.
- Checks wired in `case.yaml` (`vp case done`) are called with `<job>` only: `verify-reels` (step 12),
  `full-plan-check` (13), `verify-full` (14); exit 0 = pass.

Sources: style «Живой стрим» v1 (`~/.ai_video_pipeline/styles/zhivoy-strim-v1/`), run 14.09
(`build_full.py`, `verify_full.py`, `build_thumbs.py`, `upload_package.py`), run 05.10 (chapter title
on top; per-reel window crop, freeze, forced screen layout). Speaker cut-out and automatic masking of
run 05.10 are not taken: the person decides about the shared screen (owner, 2026-12-10).

---

## params

`params <job> [--speaker NAME] [--alias NAME]… [--channel NAME] [--channel-line TEXT] [--full-title TEXT]
[--series TEXT] [--hot-playlist NAME] [--hot-playlist-id ID] [--language ru] [--category 28]
[--camera-crop w,h,x,y] [--speaker-crop w,h,x,y]`

Writes/validates `case/params.json` (merges with an existing file; run without options to re-check).

| field | meaning |
| --- | --- |
| `speaker_name`, `speaker_aliases` | name on the reel hook card; all forms go to tags and to the third-person check |
| `channel_name` | channel name (tags) |
| `channel_line` | end-card line, e.g. «на канале Анны Ивановой» (default `на канале «<channel>»`) |
| `full_title` | full-video title on the reel end card |
| `series_playlist` (default `full_title`), `hot_playlist` (default «Горячее»), `hot_playlist_id` | playlists |
| `language`, `category_id` | upload fields (`ru`, `28`) |
| `frame`, `fps` | measured from the recording |
| `camera_crop`, `speaker_crop`, `screen_probe`, `verify_crop`, `thumb_crops{wide,left}` | `[w,h,x,y]` in recording pixels |

Checks: frame size has crops — only **3440x1440** (approved style v1 numbers are the defaults);
any other size → exit 2 «размер кадра WxH: рамки для него не заданы». Names and titles non-empty,
no `<` `>`; every crop inside the frame (exit 1 otherwise, the file is still written).

## ends

`ends <job> [--no-tails]`

Exact reel ends from measured words. For each reel of `fragments.yaml` finds the last quoted word
(last 3/2/1 words of the fragment `text`, fillers skipped) among the words from 15 s before to 5 s
after the engine end, nearest to it; the cut ends `0.35 s` after it or 0.01 s before the next spoken
word (fillers count), whichever comes first. The start is the first quoted word.

- In: `_cut.json`, `fragments.yaml`, optional `case/last-words.json` `{rNN: "последние слова"}` when the
  quote does not match the recognised words.
- Out: `case/ends.json` `{rNN: {start_s, end_s, first_word, last_word, last_start, last_end, next_word,
  next_start, engine_end_s}}` (seconds of the recording); `case/tails.mp4` — last 5 s of every reel +
  0.6 s freeze, labelled, for the eye.
- Guarantee checked by code: `last_end <= end_s <= next_start`. Exit 1 lists reels whose last word is
  not found, whose words overlap in time, or whose end breaks the guarantee (they get no entry).

## privacy

`privacy <job> [--step 3] [--full-step 10] [--no-full]`

Finds where a shared screen is visible (style v1 detector: the left edge of the frame is not black).
Samples every `--step` s over each reel (`case/ends.json`, else `fragments.yaml`) and every
`--full-step` s over the whole recording (keyframes when they are that dense). **Never masks or crops.**

- Out: `case/privacy/<id>-N.jpg` contact sheets (12 frames each, time + «экран/камера»),
  `case/privacy/<id>-grid.jpg` (half-size frame, grid every 100 px labelled in recording pixels — to name
  a window or a zone), `case/privacy.json`, `case/privacy-decisions.json`.
- `privacy.json`: `{version, frame, step, full_step, segments: [{id, scope, start, end, samples, sheets, grid}]}`;
  `id` = `<scope>-sNN`, `scope` = `rNN` (that reel) or `full` (the full video).
- `privacy-decisions.json` (the person's, written by Elsa after the person answers): `{id: decision | null}`.
  Re-running keeps existing decisions for the same ids. Decision grammar (recording pixels, rounded to even):
  - `keep` — show as is;
  - `window x,y,w,h` [`freeze`] — show only this window (reels: forced screen layout for the whole reel,
    the window under the speaker; full video: the window fitted into the frame); `freeze` holds its first frame;
  - `blur x,y,w,h [x,y,w,h …]` — blur these zones.
- Exit 0 always (it informs); `reels` and `full` refuse while a segment of their scope is `null`.

## reels

`reels <job> [rNN … | all] [--sample [rNN]]`

Style «Живой стрим» v1 builder (ported `build_reels.py` + `fxlib.py`): 1080x1920, 25 fps, −14 LUFS;
hook card 3 s silent + 0.5 s lead; camera medium shot on blurred background, punch-in every 7 s;
screen share — speaker on top, screen (or the decided window) below; yellow title plate, progress bar;
captions up to 4 words with the spoken word yellow, by measured word times; graphics on spoken words;
0.6 s freeze, end card 4.5 s (main thought, «Посмотри полное видео», `full_title`, `channel_line`).
`--sample` builds one reel (the first by time, or the given id). Default: all reels.

- In: `case/params.json`, `case/ends.json` (cut start/end), graphics spec, `case/privacy.json` +
  `case/privacy-decisions.json`, `subtitles.srt`, `_cut.json`, `fragments.yaml` (titles).
- Graphics spec: `case/graphics.json` (preferred) or `case/fx.txt` (text format of style v1,
  `fx.example.txt`). JSON: `{rNN: {thought, events: [{anchor, type, args: [..]}]}}`, types `emoji` `rain`
  `plate` `stat` `vs` `cross` `list` `flow` (args as in fx.txt; `list`/`flow` items `label@word ; …`).
- Out: `case/reels/rNN.mp4`, `case/reels/rNN.json` `{a, speech, total, card, end_s, last_end, layout,
  window, freeze, blur}`, `case/tmp/rNN.ass` (captions, read by verify-reels).
- Stops before rendering (exit 1): a reel without an end or a spec, a malformed spec, **any anchor not
  found in the reel's words**, speech over 180 s. Exit 2: a missing privacy decision for the reel.

## verify-reels

`verify-reels <job> [rNN …]`

Ported `verify_reels.py`, over the **whole** reel (was: first 40 s of speech). Per reel: audio packet
holes (> 0.05 s) = 0; sound vs recording by envelope cross-correlation ≤ 0.08 s; picture motion of the
speaker area vs recording ≤ 0.08 s (not judged when correlation < 0.4, e.g. screen layout); burned
captions vs the reel's own sound ≤ 0.15 s; the sound ends where `case/ends.json` says (not before the
last word's end, not into the next word). Exit 1 prints the ids to rebuild.

## full-plan-check

`full-plan-check <job>`

Checks `case/full-plan.json` (written by Elsa; positions are **cue numbers of subtitles.srt**, never times):

```json
{
 "version": 1,
 "body": {"from_cue": 3, "to_cue": 1520},
 "hook": [{"from_cue": 935, "to_cue": 937, "title": "ИИ НАС ВСЕХ СОЖРЁТ?"}],
 "highlights": [{"from_cue": 700, "to_cue": 702, "title": "ВЫМОГАТЕЛИ ТЕРЯЮТ ДЕНЬГИ"}, "… at least 3"],
 "cuts": [{"after_cue": 4, "before_cue": 30, "why": "ожидание вопросов, тишина"}],
 "chapters": [{"start_cue": 3, "title": "Свои знания в чате", "lead_in": "Как подключить свою базу к ChatGPT и Claude"}],
 "theses": ["optional, up to 6 lines for the closing card"]
}
```

- `body`: kept recording from the first word of `from_cue` to the last word of `to_cue`.
- `hook`: 1+ moments (whole words of the cues), total 6–15 s (warning outside 8–12), title ≤ 40 chars, ≤ 7 words.
- `highlights`: ≥ 3 moments, each ≥ 2 s, total 20–45 s (warning outside 25–35), titles as above.
- `cuts`: removes from after the last word of `after_cue` to before the first word of `before_cue`
  (fillers between them go too); `why` required; in order, no overlaps, inside the body.
- `chapters`: ≥ 2, in order; the first starts at `body.from_cue`; title 1–100 chars; `lead_in` 20–300
  chars; a start inside a cut is an error (a start right at a cut's end is moved onto it); every
  chapter ≥ 10 s on the new timeline.
- Prints «было → станет» (recording → new length: opening, kept body, cut inside and at the edges,
  chapter cards, ending), each cut with its reason, chapter marks on the new timeline. Exit 1 on errors.

## full

`full <job> [--intro]`

The full video as in run 14.09: hook moments (title on top, burned captions), for each highlight a
0.8 s card «лучшее из этого видео · k из N» + the moment with the badge «★ ЛУЧШЕЕ ИЗ ЭТОГО ВИДЕО»,
card «А теперь — всё по порядку»; then per chapter a card (Глава n из N, title, lead-in; 3–8 s by
lead-in length) and the chapter's kept recording with **the chapter title on top for its first 8 s**
(run 05.10 showed it for the whole chapter; here only the first seconds, so the body stays copied);
closing card with `theses` (if any) and «ПОДПИШИСЬ / channel_line». One continuous sound track,
−14 LUFS. Everything stays in the recording's frame size.

- Body: stream-copied between keyframes; rendered only: cards, moments, edges up to the next keyframe,
  the chapter-title seconds (up to the first keyframe after them), and stretches of `full-*` segments
  decided `blur`/`window` (whole stretch; a moment touching such a segment follows its decision).
- In: `case/full-plan.json` (must pass the check), `case/params.json`, privacy decisions for `full-*`.
- Out (`case/full/`): `full.mp4`; `full.srt` (subtitles of the new timeline, not burned); `chapters.txt`
  (`0:00 Лучшее из этого видео`, chapters, `Главное из этого видео` — for the description); `cuts.md`;
  `timeline.json` (pieces: kind copy|encode|moment|card, frames, source frame, position, `filtered`).
  `--intro`: only `intro-sample.mp4` (opening + first chapter card + 20 s) for approval.
- Exit 1: the plan fails the check. Exit 2: undecided `full-*` segment, ffmpeg error, a piece with a
  wrong frame count.

## verify-full

`verify-full <job>`

Ported `verify_full.py`: every non-card piece against the recording — picture of the first/middle/last
frame (middle band, mean difference ≤ 4 of 255; pieces blurred/cropped by decision are not compared by
picture), sound window position (≤ 0.06 s, correlation ≥ 0.7; one window per piece and one more per 5
minutes), audio holes = 0, frame count of the file = timeline. Exit 1 on any mismatch.

## thumbs

`thumbs <job> --candidates` · `thumbs <job>`

Ported `build_thumbs.py`. `--candidates`: `case/thumbs/candidates.jpg` (up to 24 numbered camera frames
without a shared screen, at keyframes over the kept body) and `case/thumbs/candidates.json` `{cNN: seconds}`.
Then Elsa writes `case/thumbs.json`:

```json
{"variants": [
 {"name": "a", "frame": "c03", "layout": "bottom", "title": "ИИ нас сожрёт?", "tag": "или это сговор?"},
 {"name": "b", "frame": "c11", "layout": "right", "title": "Дизайнер", "accent": "не\nнужен?"},
 {"name": "c", "frame": "c17", "layout": "right", "title": "Свои знания", "accent": "в ChatGPT", "tag": "без приложения"}
]}
```

Exactly three variants; `layout` `bottom` (crop `thumb_crops.wide`, big yellow title at the bottom, red
tag top-left) or `right` (crop `thumb_crops.left`: speaker on the left third, white title + yellow accent
on the right, tag bottom-right); `\n` breaks lines; text shrinks to fit. Out: `case/thumbs/cover-<name>.jpg`
and `covers-sheet.jpg`. Exit 1 if a cover is not 1280x720 or is 2 MB or more. The person chooses.

## upload-sheet

`upload-sheet <job>`

Builds `case/upload.json` — the manifest of `vp upload-set <job> case/upload.json [--send]` — and
`case/upload.md` (to read). Reads `case/texts.json` written by Elsa:

```json
{"full": {"titles": ["…", "…", "…", "…", "…"], "chosen": "<one of titles, chosen by the person>",
          "description": "first person or impersonal text", "hashtags": ["#ИИ"], "tags": ["…"], "thumbnail": "a"},
 "reels": {"r01": {"title": "…", "tags": ["optional, else the full video's tags"]}}}
```

- Full video first: chosen title; description = text + `case/full/chapters.txt` + hashtags; tags =
  speaker name, aliases, channel name, then Elsa's tags; playlists `[series_playlist, hot_playlist]`
  (+ `hot_playlist_id` if known); captions `case/full/full.srt`; thumbnail `case/thumbs/cover-<x>.jpg`.
- Reels: own title; description = the full video's text + hashtags (no chapter marks, no link line);
  playlist `series_playlist`. All: private, `made_for_kids` / `paid_promotion` / `contains_synthetic_media` false.
- Refuses (exit 1): titles fewer than 3 (warning if not 5), title not chosen, title > 100 chars or with
  newline, `<` `>`, description > 5000 chars/bytes, tags > 500 by YouTube count, > 15 hashtags; a line
  «Полное видео: …» / youtu.be / the placeholder; **the owner's name (any case ending), «спикер»,
  «автор», «ведущий» in a title or description**; missing file/cover/captions, cover ≥ 2 MB, a reel
  over 3 minutes, a built reel without a title or a title without a reel. Third-person verb forms
  («рассказывает», «объясняет», …) are only warnings — the code does not guess the subject.
- Not in the manifest (the engine has no field): playlist position 0, notify subscribers — listed in
  `upload.md` as manual steps with «Связанное видео».
