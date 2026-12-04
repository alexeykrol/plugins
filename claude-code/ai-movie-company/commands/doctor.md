---
description: Check that this machine is ready for the AI movie company pipeline (Python, venv, ffmpeg, config)
allowed-tools: Bash
---

Run `VP_JUDGE=manual CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" "${CLAUDE_PLUGIN_ROOT}/scripts/vp" doctor` and report
in the user's language. The first run may take a minute: it creates the plugin's Python
environment and installs pinned packages from PyPI (progress lines on stderr).

For every `FAIL` line give the fix in one line:

- Missing ffmpeg, ffprobe, `subtitles` or `drawtext`: run `vp ffmpeg status --json` using the same
  launcher. Explain that FFmpeg is only needed for video work. Ask before running
  `vp ffmpeg install --json`, then check that it reports `ready: true`. Never run the full plugin
  installer to fix FFmpeg.
- Python 3.12+ missing: offer to run the plugin's installer again (`curl -fsSL
  https://raw.githubusercontent.com/alexeykrol/plugins/main/claude-code/ai-movie-company/install.sh |
  bash`; no password; it skips what is already there).
- YouTube not connected yet: offer `/ai-movie-company:connect` — the director walks through it
  one step at a time; a rehearsal works without it.

Never edit `config.yaml` yourself. Never print, open or search for credential files, and never
print environment variable values.

Never offer installer test settings (`AIMC_*`) or edit the threshold. When space is short, free space.
Measure free space only with `df -k ~`. Never walk the home folder or `~/Library` with `du`,
`find`, or `ls -R`. To show what takes up space, open
`open "x-apple.systempreferences:com.apple.settings.Storage"` with the help skill's
«Освободите место на диске» card.
