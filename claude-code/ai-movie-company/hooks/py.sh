#!/bin/sh
# Runs a hook script with a real Python, never with macOS's /usr/bin/python3 stub.
# Before Apple's command line tools are installed that stub pops Apple's "install developer
# tools" window on every call (defect D12: the first prompt of a clean Mac opened it).
# No Python yet (a fresh Mac before the installer): exit 0 quietly; the hook is skipped, the
# prompt goes on, and the mod still keeps bare stub commands away from the model.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
NO_STUBS=""
if [ "$(uname -s)" = "Darwin" ] && ! xcode-select -p >/dev/null 2>&1; then NO_STUBS=1; fi
for cand in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
  path="$(command -v "$cand" 2>/dev/null)" || continue
  if [ -n "$NO_STUBS" ] && [ "$path" = "/usr/bin/$cand" ]; then continue; fi
  exec "$path" "$@"
done
exit 0
