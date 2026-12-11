#!/usr/bin/env bash
# AI Movie Company for macOS:
#   curl -fsSL https://raw.githubusercontent.com/alexeykrol/plugins/main/claude-code/ai-movie-company/install.sh | bash
# Installs Elsa and her Python runtime. It uses the Claude command line already on this Mac.
# STATUS and RESTART are read by the assistant. The install log stays on this Mac.
set -uo pipefail

BIN="$HOME/.local/bin"
export PATH="$BIN:$PATH"

# Also used by vp via claude_cli.py. A PATH entry may itself point to the app's binary.
claude_signed() {
  local info
  /usr/bin/codesign --verify --strict \
    -R='anchor apple generic and certificate leaf[subject.OU] = "Q6L2SF6YDW"' "$1" >/dev/null 2>&1 || return 1
  # Read all of the output first. Under pipefail `codesign | grep -q` fails at random: grep leaves at
  # the match and codesign dies of SIGPIPE while still writing.
  info="$(/usr/bin/codesign -dv "$1" 2>&1)" || return 1
  case $'\n'"$info"$'\n' in
    *$'\nTeamIdentifier=Q6L2SF6YDW\n'*) return 0 ;;
    *) return 1 ;;
  esac
}

real_path() {
  local resolved="$1" next i
  for ((i=0; i<40; i++)); do
    local dir
    dir="$(cd -P "$(dirname "$resolved")" && pwd)" || return 1
    resolved="$dir/$(basename "$resolved")"
    if [ ! -L "$resolved" ]; then
      printf '%s\n' "$resolved"
      return 0
    fi
    next="$(readlink "$resolved")" || return 1
    case "$next" in
      /*) resolved="$next" ;;
      *) resolved="$dir/$next" ;;
    esac
  done
  return 1
}

find_claude() {
  local exe resolved version
  local bundled="$HOME/Library/Application Support/Claude/claude-code"
  exe="$(command -v claude)" || exe=""
  if [ -n "$exe" ] && [ -f "$exe" ] && [ -x "$exe" ] && resolved="$(real_path "$exe")"; then
    case "$resolved" in
      */claude-code/*/*/claude.app/Contents/MacOS/claude|*/Claude.app/Contents/MacOS/claude)
        claude_signed "$resolved" || exe="" ;;
    esac
    if [ -n "$exe" ] && "$exe" --version >/dev/null 2>&1; then
      echo "$exe"; return 0
    fi
  fi

  [ -d "$bundled" ] || return 1
  while IFS= read -r version; do
    for exe in "$bundled/$version/"*/claude.app/Contents/MacOS/claude; do
      [ -f "$exe" ] && [ -x "$exe" ] && claude_signed "$exe" || continue
      if "$exe" --version >/dev/null 2>&1; then
        echo "$exe"; return 0
      fi
    done
  done < <(for version in "$bundled/"*; do basename "$version"; done |
    LC_ALL=C awk '/^[0-9]+[.][0-9]+[.][0-9]+$/' |
    LC_ALL=C sort -t . -k1,1nr -k2,2nr -k3,3nr)
  return 1
}

if [ "${1:-}" = "--find-claude" ]; then
  find_claude
  exit $?
fi

# Do not pass the invite to the store, curl, or the engine bootstrap environment.
unset pending_elsa_invite_code
if [ "${ELSA_CODE+x}" ]; then
  set +x
  pending_elsa_invite_code="$ELSA_CODE"
  unset ELSA_CODE
fi

# AIMC_STORE and AIMC_MARKETPLACE are for testing and support.
STORE="${AIMC_STORE:-alexeykrol/plugins}"
MKT="${AIMC_MARKETPLACE:-krol}"
PLUGIN_ID="ai-movie-company@$MKT"
LOG_DIR="$HOME/.ai_video_pipeline/logs"
INSTALL_LOG="$LOG_DIR/install-$(date -u +%Y%m%dT%H%M%SZ).log"
mkdir -p "$LOG_DIR" 2>/dev/null || true
STEPS=4
T0=$(date +%s)

log()  { { printf '%s %s\n' "$(date -u +%H:%M:%S)" "$*"; } 2>/dev/null >>"$INSTALL_LOG" || true; }
log_file() { [ -f "$1" ] && sed "s/^/$(date -u +%H:%M:%S) $2 /" "$1" >>"$INSTALL_LOG" 2>/dev/null || true; }
say()  { echo "$*"; log "$*"; }
step() { say "[$1/$STEPS] $2"; }
fail() { say "✗ $2"; say "STATUS: FAILED $1"; exit 1; }

valid_invite() {
  local LC_ALL=C
  [[ "$1" =~ ^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{8}$ ]]
}

save_invite() (
  local invite_home="${VP_HOME:-$HOME/.ai_video_pipeline}" file
  case "$invite_home" in
    '~') invite_home="$HOME" ;;
    '~/'*) invite_home="$HOME/${invite_home:2}" ;;
  esac
  umask 077
  mkdir -p -- "$invite_home" || exit 1
  [ ! -d "$invite_home/invite-code" ] || exit 1
  file="$(mktemp "$invite_home/.invite-code.XXXXXXXX")" || exit 1
  trap 'rm -f -- "$file"' EXIT
  printf '%s\n' "$pending_elsa_invite_code" >"$file" && mv -f -- "$file" "$invite_home/invite-code"
)

if [ "${pending_elsa_invite_code+x}" ] && ! valid_invite "$pending_elsa_invite_code"; then
  say "Invalid Elsa invite code ignored."
  unset pending_elsa_invite_code
fi

[ "$(uname -s)" = "Darwin" ] || fail platform "This installer is for macOS."
case "$(uname -m)" in
  arm64) ;;
  x86_64) fail platform "Macs with an Intel processor are not supported yet (only Apple M1 and newer)." ;;
  *) fail platform "Unknown Mac processor $(uname -m)." ;;
esac
MACOS_VER="$(sw_vers -productVersion 2>/dev/null || echo 0)"
MACOS_NUM="$(echo "$MACOS_VER" | awk -F. '{ printf "%d", $1 * 100 + $2 }')"
[ "${MACOS_NUM:-0}" -ge 1300 ] \
  || fail macos "This Mac has macOS $MACOS_VER. Update to macOS 13 (Ventura) or newer and run the installer again."
FREE_KB="$(df -k "$HOME" 2>/dev/null | awk 'NR == 2 && $4 ~ /^[0-9]+$/ { print $4 }')"
[ "${FREE_KB:-0}" -ge $((500 * 1024)) ] \
  || fail disk "This Mac has only $((${FREE_KB:-0} / 1024)) MB free. Free at least 500 MB and run the installer again."

say "Installing AI Movie Company: $STEPS steps, about 3–5 minutes. Please wait until the last line."

# 1. Choose the CLI before downloading anything.
CLAUDE="$(find_claude)" || fail claude "Install the Claude app, open its Code tab once, then run the installer again."
step 1 "Claude command line: ready"

TMP="$(mktemp -d)" || fail disk "Could not make a temporary folder for Elsa."
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$BIN" || fail python "Could not create $BIN for Python."

# 2. Python 3.12+ (via pinned uv). Never invoke an Apple stub to check its version.
PY=""
find_python() {
  local c p resolved
  for c in python3.14 python3.13 python3.12 python3; do
    p="$(command -v "$c")" || continue
    resolved="$(real_path "$p")" || continue
    case "$resolved" in /usr/bin/*|/bin/*) continue ;; esac
    if "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
      PY="$p"; return 0
    fi
  done
  return 1
}

UV_VERSION=0.13.6
UV_PKG=uv-aarch64-apple-darwin
UV_SHA=60fbd5c8a1ed681845eea28d9d622fcde03c51e91a43465b64a1e17db1ed3472
if ! find_python; then
  if ! command -v uv >/dev/null 2>&1; then
    say "      Downloading uv $UV_VERSION (a Python installer)…"
    curl --disable -fsSL --proto '=https' --proto-redir '=https' --retry 3 -m 180 \
      -o "$TMP/uv.tgz" "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$UV_PKG.tar.gz" \
      || fail download "Could not download uv. Check your internet connection and try again."
    GOT="$(shasum -a 256 "$TMP/uv.tgz" | awk '{print $1}')"
    [ "$GOT" = "$UV_SHA" ] || fail checksum "The uv download did not match its checksum. Nothing was installed from it."
    tar -xzf "$TMP/uv.tgz" -C "$TMP" && install -m 755 "$TMP/$UV_PKG/uv" "$BIN/uv" \
      || fail uv "Could not install uv."
  fi
  say "      Installing Python 3.13…"
  # uv calls Apple's install_name_tool to set a library id that only compiling C code needs. Without
  # developer tools that command is a stub that opens Apple's window, so uv gets one that says no.
  UV_PATH="$PATH"
  if ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
    mkdir -p "$TMP/no-stub" && printf '#!/bin/sh\nexit 1\n' >"$TMP/no-stub/install_name_tool" \
      && chmod 755 "$TMP/no-stub/install_name_tool" || fail python "Could not prepare the Python install."
    UV_PATH="$TMP/no-stub:$PATH"
  fi
  PATH="$UV_PATH" uv python install 3.13 >/dev/null 2>&1 || fail python "Could not install Python 3.13."
  find_python || fail python "Python 3.13 did not appear in $BIN."
fi
step 2 "Python: ready"

# 3. Use the same store transaction as vp update. When piped to bash, the helper comes from the
#    same HTTPS release source as this script. An unpacked checkout already has the helper.
HELPER=""
if [ -n "${BASH_SOURCE[0]:-}" ]; then
  HELPER="$(dirname "${BASH_SOURCE[0]}")/src/vp/store.py"
fi
if [ ! -f "$HELPER" ]; then
  HELPER="$TMP/store.py"
  curl --disable -fsSL --proto '=https' --proto-redir '=https' --retry 2 -m 60 \
    -o "$HELPER" https://raw.githubusercontent.com/alexeykrol/plugins/main/claude-code/ai-movie-company/src/vp/store.py \
    || fail plugin "Could not download Elsa's store helper. Check your internet connection and try again."
fi
if ! PLUGIN_INFO="$("$PY" -B "$HELPER" "$CLAUDE" "$STORE" "$MKT" 2>"$TMP/store.log")"; then
  log_file "$TMP/store.log" "store:"
  fail plugin "$(tail -1 "$TMP/store.log")"
fi
PLUGIN_DIR="$(echo "$PLUGIN_INFO" | sed -n 1p)"
PLUGIN_VER="$(echo "$PLUGIN_INFO" | sed -n 2p)"
ACTION="$(echo "$PLUGIN_INFO" | sed -n 3p)"
step 3 "plugin ai-movie-company $PLUGIN_VER: ready"

# 4. Boot the engine in Claude's persistent plugin data folder.
VP="$PLUGIN_DIR/scripts/vp"
export CLAUDE_PLUGIN_DATA="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/data/$(echo "$PLUGIN_ID" | sed 's/[^A-Za-z0-9_-]/-/g')"
if ! RELEASE="$("$VP" version 2>"$TMP/engine.log")"; then
  log_file "$TMP/engine.log" "engine:"
  tail -5 "$TMP/engine.log" | sed 's/^/      /'
  fail engine "The plugin's engine did not start (see above)."
fi
log_file "$TMP/engine.log" "engine:"
case "$RELEASE" in
  [0-9]*.[0-9]*.[0-9]*) ;;
  *) RELEASE="$PLUGIN_VER" ;;
esac
step 4 "engine: ready — ai-movie-company $RELEASE"

if [ "${pending_elsa_invite_code+x}" ]; then
  save_invite 2>/dev/null || say "Could not save the Elsa invite code. You can tell Elsa the code in Claude."
  unset pending_elsa_invite_code
fi

say "Done in $(( ($(date +%s) - T0) / 60 )) min $(( ($(date +%s) - T0) % 60 )) s."
if [ "$ACTION" != "unchanged" ]; then
  say "Claude has to restart once to load the plugin; the command below does it (no keys to press)."
fi
# The draft in the new tab: the install page names its language (ELSA_LANG); without it, Russian when
# Russian is among this Mac's languages. The mod knows these exact words (hooks/persona.ts).
draft_lang="${ELSA_LANG:-}"
case "$draft_lang" in
  ru|en) ;;
  *)
    case "$(defaults read -g AppleLanguages 2>/dev/null || true)" in
      *\"ru\"*|*\"ru-*|*" ru,"*|*" ru"$'\n'*) draft_lang=ru ;;
      *) draft_lang=en ;;
    esac ;;
esac
DRAFT=""
case "$ACTION-$draft_lang" in
  update-ru) DRAFT="Эльза, плагин обновился — продолжим мой проект с того места, где остановились. (👉 Нажмите Enter, чтобы отправить)" ;;
  install-ru) DRAFT="Эльза, привет! Плагин установлен — начнём. (👉 Нажмите Enter, чтобы отправить)" ;;
  update-en) DRAFT="Elsa, the plugin is updated. Let's go on with my project from where we stopped. (👉 Press Enter to send)" ;;
  install-en) DRAFT="Elsa, hi! The plugin is installed. Let's start. (👉 Press Enter to send)" ;;
esac
if [ -n "$DRAFT" ]; then
  "$VP" app shortcut --json >"$TMP/shortcut.log" 2>&1 || true
  log_file "$TMP/shortcut.log" "shortcut:"
  echo "RESTART: \"$VP\" app restart-claude --reason $ACTION --open-session \"$DRAFT\""
fi
say "STATUS: OK"
