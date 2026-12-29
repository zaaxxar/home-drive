#!/bin/sh
# Mac and Linux: run this to start the drive.
cd "$(dirname "$0")" || exit 1
PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "uv isn't installed yet. Install it with this command, then run start.sh again:"
  echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
  exit 1
fi
exec uv run --no-dev --locked run.py "$@"
