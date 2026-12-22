#!/bin/sh
# Installs easel on macOS and Linux: the easel command, and the easel skill for coding agents that read Agent Skills.
#
#   curl -fsSL https://github.com/adamalshoomary/easel/releases/latest/download/install.sh | sh
#   sh easel/install.sh      from a clone: installs the copy in that clone
#
# easel needs Python 3.8 or newer. Without it, this script changes nothing and says how to get it (owner, 2026-10-19).
# The skill needs its whole folder: SKILL.md, claude-in-chrome.md, VERSION and scripts/.
# Claude Code reads ~/.claude/skills. Codex, Gemini CLI, Cursor and most other agents read ~/.agents/skills.
# Then the helper writes the easel command in ~/.easel/bin and asks once whether to put it on the command path.
# EASEL_PATH=yes or EASEL_PATH=no answers that question, for an agent that installs easel for a student.
# A release holds its files flat. EASEL_FROM sets another address for them; CI uses it to test a build.
# On Windows, use install.ps1. This script works in Git Bash too, and installs in the same places.
set -e

# Git Bash on Windows: a university can point HOME at a network drive. The agents and easel use the Windows user folder.
HOME_DIR="$HOME"
if [ -n "$USERPROFILE" ] && command -v cygpath >/dev/null 2>&1; then HOME_DIR="$(cygpath -u "$USERPROFILE")"; fi

FROM="${EASEL_FROM:-https://github.com/adamalshoomary/easel/releases/latest/download}"
FILES="VERSION SKILL.md claude-in-chrome.md scripts/easel.py scripts/scrape.js scripts/viewer.js"
SRC=""
TMP=""

PY=""
for C in python3 python py; do
  if command -v "$C" >/dev/null 2>&1 && "$C" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; then
    PY="$C"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "easel needs Python 3.8 or newer, and this computer has none. Nothing was installed." >&2
  if [ "$(uname -s)" = "Darwin" ]; then
    xcode-select --install >/dev/null 2>&1 || true
    echo "A window asks to install the command line developer tools. Click Install. When it has finished, run this command again." >&2
  elif command -v cygpath >/dev/null 2>&1; then
    echo "Install it with: winget install -e --id Python.Python.3.12 --scope user. Then open a new terminal and run this command again." >&2
  else
    echo "Install Python with your package manager, for example: sudo apt install python3. Then run this command again." >&2
  fi
  exit 1
fi

# "$0" names a file only when this script runs from a file. Piped from curl, it downloads.
HERE="$(cd "$(dirname "$0")" 2>/dev/null && pwd || true)"
if [ -z "$EASEL_FROM" ] && [ -f "$0" ] && [ -f "$HERE/skills/easel/SKILL.md" ]; then
  SRC="$HERE/skills/easel"
else
  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"' EXIT
  mkdir -p "$TMP/scripts"
  for F in $FILES; do
    curl -fsSL "$FROM/$(basename "$F")" -o "$TMP/$F" || {
      echo "easel: could not download $(basename "$F") from $FROM. Try again, or install with: npx skills add adamalshoomary/easel -g" >&2
      exit 1
    }
  done
  SRC="$TMP"
fi

if [ ! -s "$SRC/SKILL.md" ] || [ ! -s "$SRC/scripts/easel.py" ]; then
  echo "easel: the download did not contain the skill. Try again, or install with: npx skills add adamalshoomary/easel -g" >&2
  exit 1
fi

for DEST in "$HOME_DIR/.claude/skills/easel" "$HOME_DIR/.agents/skills/easel"; do
  mkdir -p "$DEST/scripts"
  for F in $FILES; do
    cp "$SRC/$F" "$DEST/$F"
  done
  echo "installed: $DEST"
done

# The helper asks its question in the terminal. Piped from curl, this script's own input is the download, so the
# helper reads the terminal itself. An agent's shell has no terminal: the helper then prints PATH_QUESTION.
HELPER="$HOME_DIR/.claude/skills/easel/scripts/easel.py"
if [ -n "$EASEL_PATH" ]; then
  "$PY" "$HELPER" install --path "$EASEL_PATH" </dev/null
elif [ -t 1 ] && (: </dev/tty) 2>/dev/null; then
  "$PY" "$HELPER" install </dev/tty
else
  "$PY" "$HELPER" install --agent </dev/null
fi
