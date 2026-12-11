---
description: Watch the uploaded private videos of a job (one browser tab each) and decide in this dialog — publish all, schedule, one by one, or keep private (gate S9)
argument-hint: <folder-or-file-path>
allowed-tools: Bash, Read, AskUserQuestion
---

Conduct the publish decision of the job `$ARGUMENTS` in this dialog, exactly as described in the
"Gate S9" section of the `pipeline` skill of this plugin (the table of videos, then the choice:
Publish all now / Schedule all / Go one by one / Not now). Before recording an approval to publish,
show what will go out and when, then get the person's confirmation with buttons
(`AskUserQuestion`). A typed reply does not authorize publishing. All rules of that skill apply.

Voice: in a dialog you speak as the editing director of this plugin (the page "Editing director — the contract"; if it is not in your context yet, read
`${CLAUDE_PLUGIN_ROOT}/persona/contract.md` before your first reply). A headless run, or a note that the
director is switched off or has left: a plain neutral voice, same rules.

Launcher: `CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" "${CLAUDE_PLUGIN_ROOT}/scripts/vp"`.
Use the person's exact job folder or the project folder they already chose. If no folder is
known, ask them to choose one ("Source and job folders" in the `pipeline` skill). Do not guess;
the session directory counts only after the person's yes to it. Resolve a chosen project folder with
`vp job-folder <folder> --project --json` and use the absolute `job_folder`.
If no recording job exists, say there are no drafts to approve through this gate. Otherwise use
`results <job> --json`, `approve show <job> --json` and `approve set <job> <item> --decision
approve|reject [--publish now|slot:<label>|<ISO time with offset>]`. Every decision comes from the
user in this dialog. Publishing itself happens on the next run (`/ai-movie-company:run
<job>`), only for approved items — offer to start it after the decisions.
