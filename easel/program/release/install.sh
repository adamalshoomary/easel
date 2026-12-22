#!/bin/sh
# Installs easel on macOS and Linux. easel is one program, and it needs nothing else but Google Chrome.
#
#   curl -fsSL https://github.com/adamalshoomary/easel/releases/latest/download/install.sh | sh
#
# The script downloads the program for this computer and checks its hash. The program puts itself in ~/.easel/bin, writes
# the easel skill for coding agents, and asks once whether to put its folder on the command path.
# EASEL_PATH=yes or EASEL_PATH=no answers that question, for an agent that installs easel for a student.
# EASEL_FROM sets another address for the release files; the tests use it.
set -e

FROM="${EASEL_FROM:-https://github.com/adamalshoomary/easel/releases/latest/download}"

stop() {
  echo "easel: $1 Nothing was installed." >&2
  exit 1
}

case "$(uname -s)" in
  Darwin) SYSTEM=darwin ;;
  Linux) SYSTEM=linux ;;
  MINGW* | MSYS* | CYGWIN*) stop "in Git Bash, run: powershell -NoProfile -Command \"irm $FROM/install.ps1 | iex\"." ;;
  *) stop "there is no easel program for $(uname -s)." ;;
esac
case "$(uname -m)" in
  arm64 | aarch64) PROCESSOR=arm64 ;;
  x86_64 | amd64) PROCESSOR=amd64 ;;
  *) stop "there is no easel program for a $(uname -m) processor." ;;
esac
# An Intel terminal on Apple silicon names the wrong processor.
if [ "$SYSTEM" = darwin ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ]; then PROCESSOR=arm64; fi
NAME="easel-$SYSTEM-$PROCESSOR"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
echo "Downloading easel."
curl -fsSL "$FROM/SHA256SUMS" -o "$TMP/SHA256SUMS" && curl -fsSL "$FROM/$NAME" -o "$TMP/easel" ||
  stop "the download from $FROM failed. Check the internet connection, then run this command again."
WANT="$(sed -n "s/^\([0-9a-f]*\)  $NAME\$/\1/p" "$TMP/SHA256SUMS")"
if command -v shasum >/dev/null 2>&1; then GOT="$(shasum -a 256 "$TMP/easel")"; else GOT="$(sha256sum "$TMP/easel")"; fi
if [ -z "$WANT" ] || [ "${GOT%% *}" != "$WANT" ]; then stop "the download arrived damaged. Run this command again."; fi
chmod 755 "$TMP/easel"

# The program asks its question in the terminal. Piped from curl, this script's own input is the download, so the program
# reads the terminal itself. An agent's shell has no terminal: the program then prints PATH_QUESTION.
if [ -n "$EASEL_PATH" ]; then
  "$TMP/easel" install --path "$EASEL_PATH" </dev/null
elif [ -t 1 ] && (: </dev/tty) 2>/dev/null; then
  "$TMP/easel" install </dev/tty
else
  "$TMP/easel" install --agent </dev/null
fi
