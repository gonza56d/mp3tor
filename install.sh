#!/usr/bin/env bash
# Installs mp3tor as a global command on macOS.
#   ffmpeg  -> Homebrew (audio conversion)
#   mp3tor  -> uv tool (isolated venv in ~/.local/share/uv/tools, launcher in ~/.local/bin)
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew is required (https://brew.sh). Install it and re-run." >&2
  exit 1
fi
command -v ffmpeg >/dev/null 2>&1 || brew install ffmpeg
command -v uv     >/dev/null 2>&1 || brew install uv

uv tool install --force --upgrade .

case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo; echo "Add ~/.local/bin to your PATH (e.g. in ~/.zshrc):"; echo '  export PATH="$HOME/.local/bin:$PATH"';;
esac

echo
echo "Done. Usage:  mp3tor <youtube-url>"
