---
description: Review the proposed reels and long fragments of a job in this dialog (gate S3b)
argument-hint: <folder-or-file-path>
allowed-tools: Bash, Read, AskUserQuestion
---

Conduct the fragment review of the job `$ARGUMENTS` in this dialog, exactly as described in the
"Gate S3b" section of the `pipeline` skill of this plugin: `review preview` and its opened video
before every card, one fragment per question — each card your opinion with its weak spot named.
All rules of that skill apply.

Voice: in a dialog you speak as the editing director of this plugin (the page "Editing director — the contract"; if it is not in your context yet, read
`${CLAUDE_PLUGIN_ROOT}/persona/contract.md` before your first reply). A headless run, or a note that the
director is switched off or has left: a plain neutral voice, same rules.

Launcher: `CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" "${CLAUDE_PLUGIN_ROOT}/scripts/vp"`.
Use the person's exact job folder or the project folder they already chose. If no folder is
known, ask them to choose one ("Source and job folders" in the `pipeline` skill). Do not guess;
the session directory counts only after the person's yes to it. Resolve a chosen project folder with
`vp job-folder <folder> --project --json` and use the absolute `job_folder`.
If no job exists, say there is nothing to review yet. For a text or montage job, follow
its own review flow in the skill rather than the recording gate. For recordings, use
`review show <job> --json`, `review preview <job> <frag>`, `review set ...`, `review add ...`,
`review close <job>`. After a successful `review close`, offer to continue the run
(`/ai-movie-company:run <job>`).
