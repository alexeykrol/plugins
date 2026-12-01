#!/bin/bash
# Publishes the saved2md plugin from its development folder to the store.
# Source: ~/Code/Saved2md_Plugin (override with SAVED2MD_SRC). Only the plugin itself is published:
# everything except AGENTS.md, CLAUDE.md, docs/, tests/, dist/, git and housekeeping files.
#
#   scripts/sync-saved2md.sh            publish
#   scripts/sync-saved2md.sh --dry-run  only show what would change
set -euo pipefail

SRC="${SAVED2MD_SRC:-$HOME/Code/Saved2md_Plugin}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DST="$ROOT/claude-code/saved2md"
DRY=""; [ "${1:-}" = "--dry-run" ] && DRY="-n"

test -f "$SRC/.claude-plugin/plugin.json" || { echo "no plugin found in $SRC" >&2; exit 1; }

mkdir -p "$DST"
rsync -rlc --delete $DRY -i \
  --exclude '.git/' --exclude 'AGENTS.md' --exclude 'CLAUDE.md' --exclude 'docs/' --exclude 'tests/' \
  --exclude 'dist/' --exclude '.gitignore' --exclude '.DS_Store' --exclude '__pycache__/' \
  "$SRC/" "$DST/"

echo "saved2md $(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['version'])" "$SRC/.claude-plugin/plugin.json") → $DST ${DRY:+(dry run, nothing changed)}"
echo "source: $(git -C "$SRC" rev-parse --short HEAD 2>/dev/null || echo 'no git')"
