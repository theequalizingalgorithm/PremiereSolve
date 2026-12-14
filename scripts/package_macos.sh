#!/usr/bin/env bash
# Sign, notarize, and package PremiereSolve.app as a drag-to-Applications DMG.
#
# Usage: scripts/package_macos.sh APP_BUNDLE OUTPUT_DIR DMG_PATH
#
# Without SIGN_IDENTITY the script builds an unsigned DMG, which macOS blocks until
# the user approves it. With SIGN_IDENTITY it signs the app and DMG with hardened
# runtime, submits them to Apple's notary service, and staples the tickets so the
# installer opens without a warning. Notarization requires APPLE_ID, APPLE_TEAM_ID
# and APPLE_APP_PASSWORD (an app-specific password).
set -euo pipefail

if [ "$(uname -s)" != "Darwin" ]; then
  echo "package_macos.sh must run on macOS (codesign, notarytool and hdiutil are required)." >&2
  exit 2
fi

APP="${1:?usage: package_macos.sh APP_BUNDLE OUTPUT_DIR DMG_PATH}"
OUT="${2:?usage: package_macos.sh APP_BUNDLE OUTPUT_DIR DMG_PATH}"
DMG="${3:?usage: package_macos.sh APP_BUNDLE OUTPUT_DIR DMG_PATH}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENTITLEMENTS="$ROOT/packaging/macos/entitlements.plist"

if [ ! -d "$APP" ]; then
  echo "App bundle not found: $APP" >&2
  exit 1
fi
mkdir -p "$OUT"

notarize() {
  local target="$1"
  : "${APPLE_ID:?set APPLE_ID to notarize}"
  : "${APPLE_TEAM_ID:?set APPLE_TEAM_ID to notarize}"
  : "${APPLE_APP_PASSWORD:?set APPLE_APP_PASSWORD to notarize}"
  xcrun notarytool submit "$target" \
    --apple-id "$APPLE_ID" \
    --team-id "$APPLE_TEAM_ID" \
    --password "$APPLE_APP_PASSWORD" \
    --wait
}

if [ -n "${SIGN_IDENTITY:-}" ]; then
  echo "Signing nested executables and libraries in $APP"
  # Sign every Mach-O file inside the bundle before the bundle itself.
  find "$APP" -type f -print0 | while IFS= read -r -d '' file; do
    if file -b "$file" | grep -q "Mach-O"; then
      codesign --force --options runtime --timestamp --sign "$SIGN_IDENTITY" "$file"
    fi
  done
  codesign --force --options runtime --timestamp \
    --entitlements "$ENTITLEMENTS" --sign "$SIGN_IDENTITY" "$APP"
  codesign --verify --deep --strict --verbose=2 "$APP"

  echo "Notarizing the app"
  NOTARY_ZIP="$OUT/PremiereSolve-notarize.zip"
  ditto -c -k --keepParent "$APP" "$NOTARY_ZIP"
  notarize "$NOTARY_ZIP"
  rm -f "$NOTARY_ZIP"
  xcrun stapler staple "$APP"
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
cp -R "$APP" "$STAGE/"
cp "$ROOT/packaging/macos/install.sh" "$STAGE/Install PremiereSolve.sh"
ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"
echo "Creating $DMG"
hdiutil create -volname "PremiereSolve" -srcfolder "$STAGE" -ov -format UDZO "$DMG"

if [ -n "${SIGN_IDENTITY:-}" ]; then
  echo "Signing and notarizing the DMG"
  codesign --force --timestamp --sign "$SIGN_IDENTITY" "$DMG"
  notarize "$DMG"
  xcrun stapler staple "$DMG"
  spctl --assess --type open --context context:primary-signature --verbose "$DMG"
else
  echo "warning: SIGN_IDENTITY is not set; the DMG is unsigned and macOS will block it until approved." >&2
fi
echo "Done: $DMG"
