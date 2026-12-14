#!/usr/bin/env bash
# Install PremiereSolve.app from this folder into /Applications and clear the download
# quarantine, so macOS opens the app without the "needs to be updated" block.
#
# Run it from Terminal with bash, which does not trigger Gatekeeper on this script:
#   bash "/path/to/Install PremiereSolve.sh"
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SOURCE="$HERE/PremiereSolve.app"
DEST_DIR="${PREMIERESOLVE_INSTALL_DIR:-/Applications}"
DEST="$DEST_DIR/PremiereSolve.app"

if [ ! -d "$SOURCE" ]; then
  echo "PremiereSolve.app was not found next to this script ($HERE)." >&2
  exit 1
fi

rm -rf "$DEST"
if command -v ditto >/dev/null 2>&1; then
  ditto "$SOURCE" "$DEST"
else
  cp -R "$SOURCE" "$DEST"
fi

if command -v xattr >/dev/null 2>&1; then
  xattr -dr com.apple.quarantine "$DEST" 2>/dev/null || true
  xattr -dr com.apple.provenance "$DEST" 2>/dev/null || true
fi

echo "Installed $DEST"
if command -v open >/dev/null 2>&1 && [ "$DEST_DIR" = "/Applications" ]; then
  open "$DEST"
fi
