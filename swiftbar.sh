#!/usr/bin/env bash
# Write one SwiftBar plugin per account, each a separate menu-bar item.
# Usage: ./swiftbar.sh [folder]    (default ~/.config/runcat-ai-usage/swiftbar)
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$(command -v python3 || true)"

if [ -z "$PY" ]; then
  echo "error: python3 not found on PATH" >&2
  exit 1
fi

"$PY" "$DIR/runcat-poll.py" swiftbar "$@"
echo
echo "Next: SwiftBar -> Settings -> Plugin Folder, and choose the folder above."
echo "Run ./swiftbar.sh again after changing the homes; ./install.sh does it for you."
