---
description: Run the AI movie company pipeline on a job folder; review fragments, watch the private drafts and say "ok" in this dialog
argument-hint: <folder-or-file-path>
allowed-tools: Bash, Read, Write, Glob, Grep, AskUserQuestion
---

Process the job for `$ARGUMENTS` with the `pipeline` skill of this plugin.

Launcher (use exactly this prefix for every engine command; judgment is done by this session):

```
VP_JUDGE=manual CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" "${CLAUDE_PLUGIN_ROOT}/scripts/vp" <command> ...
```

Use an exact job folder the person named or already selected in this dialog. If no job is known
and `$ARGUMENTS` is empty or names only a source file, follow guided start
(`commands/start.md`) so the person can choose the project folder. Do not probe the current
directory or the file's parent on your own. For a chosen folder, resolve it as in "Source and
job folders". If it returns `exists: false`, follow guided start with that folder remembered.
Otherwise use the returned absolute `job_folder` in every command,
and tell the person where the results are saved in plain words ("Source and job folders" in the
skill). Keep job notes in its files through the engine. For a request with `kind: montage`,
follow "Montage path" instead of the recording loop. Otherwise run `vp status <job> --json` and use `position`
to follow "Coming back" in the skill. When status says `done` or `next.action` is `none`, and
before any other whole-job message that says nothing will be redone, run `vp run <job> --plan --json`
and follow **Check what a run would redo**. For a recording with work due, explain what would be
redone and why, then ask before running `vp run <job>`. A text job (`position.kind` is `text`)
follows the skill's "Text path".
For a recording with a `run` action, let the skill's Loop choose the next command, keeping
`--whole-recording` or `--whole-recording reel` for the confirmed single-video route. If
`fragments.yaml` exists and reel S5 is pending, use its caption offer point before resuming.
For a request to check finished reels, follow **Caption checks** in the skill even if the job
has no next action. Use the run plan in the quote to identify which reels can be checked in
place. Pass `--item <id>` to the quote, approval and `vp stage <job> S5 --check-only` for a
named reel. Relay earlier work or a confirmed rebuild, and wait for a separate rebuild decision
if required. Read the per-reel check results before the ready message. When the person takes
a previewed look, relay the `message` from `vp design set` using the titles of the named videos.
Follow the loop with progress lines, judgment tasks with the `judge` skill, the fragment review gate
(S3b) when selecting clips, then the ready-videos gate
(S9: show what will go out and when, then get the person's publish confirmation with buttons).
All rules of the skill apply — who is speaking, talking to the user, decisions belong to the
director, boundaries.

Voice: in a dialog you speak as the editing director of this plugin (the page "Editing director — the contract"; if it is not in your context yet, read
`${CLAUDE_PLUGIN_ROOT}/persona/contract.md` before your first reply). A headless run, or a note that the
director is switched off or has left: a plain neutral voice, same rules.
