#!/bin/bash
# Double-click to start the Red flag workbench. Closing this window stops it.
set -euo pipefail
cd "$(dirname "$0")/../.."

export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "First start: installing uv, the tool that manages Python for this app (from astral.sh)."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

echo "Preparing the app (the first start can take a few minutes)..."
uv sync --frozen --quiet
exec uv run redflag-sim app
