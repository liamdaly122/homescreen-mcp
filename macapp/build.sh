#!/bin/zsh
# Build Homescreen.app and Homescreen-<version>.dmg into build/.
#   macapp/build.sh            full build
#   SKIP_ENGINE=1 macapp/build.sh   reuse the last engine build (shell/UI-only changes)
set -euo pipefail

ROOT=${0:A:h:h}
BUILD=$ROOT/build
VENV=${HOMESCREEN_BUILD_VENV:-$HOME/.local/share/homescreen-mcp/buildvenv}
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' $ROOT/pyproject.toml)
APP=$BUILD/Homescreen.app

if [[ ! -x $VENV/bin/pyinstaller ]]; then
  python3 -m venv $VENV
  $VENV/bin/pip install -q --upgrade pip pyinstaller
fi

if [[ -z ${SKIP_ENGINE:-} ]]; then
  echo "• engine"
  $VENV/bin/pip install -q --no-deps --force-reinstall $ROOT
  $VENV/bin/pip install -q $ROOT
  (cd $ROOT/macapp && $VENV/bin/pyinstaller --noconfirm --log-level ERROR \
      --distpath $BUILD/dist --workpath $BUILD/work engine.spec)
fi

echo "• shell"
(cd $ROOT/macapp/Shell && swift build -c release --arch arm64 2>&1 | grep -E "error|Build complete")
SHELL_BIN=$(cd $ROOT/macapp/Shell && swift build -c release --arch arm64 --show-bin-path)/Homescreen

echo "• app bundle"
rm -rf $APP
mkdir -p $APP/Contents/MacOS $APP/Contents/Resources
cp $SHELL_BIN $APP/Contents/MacOS/Homescreen
cp -R $BUILD/dist/engine $APP/Contents/Resources/engine
$VENV/bin/python $ROOT/macapp/make_icon.py $BUILD/AppIcon.iconset
iconutil -c icns $BUILD/AppIcon.iconset -o $APP/Contents/Resources/AppIcon.icns
cat > $APP/Contents/Info.plist <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Homescreen</string>
  <key>CFBundleDisplayName</key><string>Homescreen</string>
  <key>CFBundleIdentifier</key><string>io.github.kats1123.homescreen</string>
  <key>CFBundleExecutable</key><string>Homescreen</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.utilities</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSHumanReadableCopyright</key><string>MIT License. Not affiliated with Apple.</string>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST

# Signing. With CODESIGN_IDENTITY set (a "Developer ID Application: ..." certificate in the
# keychain) the app is signed for distribution, which notarization needs. Without it the app is
# signed ad hoc, which runs on this Mac but makes macOS warn everyone else.
IDENTITY=${CODESIGN_IDENTITY:-}
ENT=$ROOT/macapp/entitlements.plist
if [[ -n $IDENTITY ]]; then
  echo "• signing as $IDENTITY"
  ENGINE=$APP/Contents/Resources/engine
  # every program and library inside the engine first, then the engine itself, then the app
  find $ENGINE -type f | while read -r f; do
    [[ $f == $ENGINE/engine ]] && continue
    if file -b "$f" | grep -q "Mach-O"; then
      codesign --force --timestamp --options runtime --sign "$IDENTITY" "$f"
    fi
  done
  codesign --force --timestamp --options runtime --entitlements $ENT --sign "$IDENTITY" $ENGINE/engine
  codesign --force --timestamp --options runtime --entitlements $ENT --sign "$IDENTITY" $APP
  codesign --verify --strict --verbose=2 $APP
else
  echo "• ad-hoc signing (not notarized)"
  codesign --force --deep --sign - $APP
  codesign --verify --deep --strict $APP
fi

echo "• dmg"
DMG=$BUILD/Homescreen-$VERSION.dmg
STAGE=$BUILD/dmg
rm -rf $STAGE $DMG && mkdir -p $STAGE
cp -R $APP $STAGE/ && ln -s /Applications $STAGE/Applications
hdiutil create -quiet -volname "Homescreen $VERSION" -srcfolder $STAGE -ov -format UDZO $DMG
rm -rf $STAGE

# Notarization: Apple checks the signed DMG and issues a ticket, which is then attached to it, so
# it opens on any Mac without the "could not verify" warning. Needs the three APPLE_ values.
if [[ -n $IDENTITY ]]; then
  codesign --force --timestamp --sign "$IDENTITY" $DMG
  if [[ -n ${APPLE_ID:-} && -n ${APPLE_TEAM_ID:-} && -n ${APPLE_APP_PASSWORD:-} ]]; then
    echo "• notarizing (this takes a few minutes)"
    OUT=$BUILD/notary.json
    xcrun notarytool submit $DMG --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" \
      --password "$APPLE_APP_PASSWORD" --wait --output-format json > $OUT || true
    NOTARY_STATUS=$(/usr/bin/python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('status',''))" $OUT 2>/dev/null || true)
    NOTARY_ID=$(/usr/bin/python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('id',''))" $OUT 2>/dev/null || true)
    if [[ $NOTARY_STATUS != Accepted ]]; then
      echo "notarization did not pass (status: ${NOTARY_STATUS:-unknown})"
      cat $OUT || true
      [[ -n $NOTARY_ID ]] && xcrun notarytool log $NOTARY_ID --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" \
        --password "$APPLE_APP_PASSWORD" || true
      exit 1
    fi
    xcrun stapler staple $DMG
    xcrun stapler validate $DMG
    echo "• notarized and stapled"
  else
    echo "• signed, not notarized (set APPLE_ID, APPLE_TEAM_ID and APPLE_APP_PASSWORD to notarize)"
  fi
fi
echo "built $APP ($(du -sh $APP | cut -f1)) and $DMG ($(du -sh $DMG | cut -f1))"
