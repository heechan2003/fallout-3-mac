#!/bin/bash
# install_fo3.sh --game-dir <Fallout 3 folder> [--patch <patch_steam.vcdiff>] [--app-dir DIR] [--data-dir DIR] [--no-build]
#
# Builds the natively recompiled Fallout 3 from your own Steam copy and installs "Fallout 3 Native.app" (Metal; no Wine,
# no Rosetta). The port needs version 1.7.0.3; Steam's 1.7.0.4 is downgraded here with --patch, the patch_steam.vcdiff of
# the Fallout Anniversary Patcher (see README.md). Your game folder is only read: it is copied (on APFS as a clone, taking
# no extra space) into the data folder, by default ~/Games/Fallout3Native, where settings, saves and logs go too, and only
# that copy is changed. Reinstalling keeps settings and saves. The first build downloads two Python packages (capstone,
# unicorn) into recomp/.venv. There is no updater: pull or edit this checkout and run this again. --no-build installs the
# build already in recomp/work/fo3.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
GAME=""; PATCH=""; APPS="$HOME/Applications"; DATA="$HOME/Games/Fallout3Native"; BUILD=1
SHA=03cf5ada02fcf789fcf4639e05127d545ff3f69363b926709b8f0c3f8ad29107            # Steam, downgraded to 1.7.0.3
STEAM_1704=c3f97c2255fa041a851c17cf372d69aaadd8694e2dc4230ba556001bbfbd2f3e
GOG_1703=df9f0e1ec2c5413a9cef2db2dde6d926b99707d528049af4eb15538587d55f99
usage() { echo "usage: install_fo3.sh --game-dir <Fallout 3 folder> [--patch <patch_steam.vcdiff>] [--app-dir DIR] [--data-dir DIR] [--no-build]"; exit 1; }
sha() { shasum -a 256 "$1" | cut -d' ' -f1; }
while [ $# -gt 0 ]; do case "$1" in
  --no-build) BUILD=""; shift; continue;; --game-dir|--patch|--app-dir|--data-dir) [ $# -ge 2 ] || usage;; *) echo "unknown option $1"; usage;; esac
  case "$1" in --game-dir) GAME="$2";; --patch) PATCH="$2";; --app-dir) APPS="$2";; --data-dir) DATA="$2";; esac; shift 2; done
[ -n "$GAME" ] || usage
[ "$(uname -sm)" = "Darwin arm64" ] || { echo "the native build is for Apple Silicon Macs"; exit 1; }
xcrun -f clang >/dev/null 2>&1 || { echo "the Xcode command line tools are missing: run xcode-select --install"; exit 1; }
[ -d "$GAME" ] || { echo "no such folder: $GAME"; exit 1; }
GAME="$(cd "$GAME" && pwd -P)"; W="$HERE/recomp/work/fo3"
[ -f "$GAME/Fallout3.exe" ] && [ -f "$GAME/Data/Fallout3.esm" ] || { echo "no Fallout3.exe and Data/Fallout3.esm in $GAME"; exit 1; }
DOWNGRADE=""
case "$(sha "$GAME/Fallout3.exe")" in
  $SHA) ;;
  $STEAM_1704) DOWNGRADE=1
    [ -n "$PATCH" ] || { echo "This is Steam's Fallout 3 1.7.0.4; the port needs 1.7.0.3. To downgrade it (your game folder is not changed):"
      echo "  1. brew install xdelta"
      echo "  2. get patch_steam.vcdiff from the Fallout Anniversary Patcher: https://www.nexusmods.com/fallout3/mods/24913"
      echo "  3. run this again with --patch /path/to/patch_steam.vcdiff"; exit 1; }
    [ -f "$PATCH" ] || { echo "no such file: $PATCH"; exit 1; }
    command -v xdelta3 >/dev/null || { echo "xdelta3 is needed for --patch: brew install xdelta"; exit 1; };;
  $GOG_1703) echo "This is the GOG Fallout3.exe. It is not supported yet: the port has only been built and tested with Steam's."; exit 1;;
  *) echo "$GAME/Fallout3.exe is not a version this port knows. It needs an unmodified Steam copy (see README.md)."; exit 1;;
esac
mkdir -p "$APPS" "$DATA"; APPS="$(cd "$APPS" && pwd -P)"; DATA="$(cd "$DATA" && pwd -P)"
GF="$DATA/game-files"; NEW="$GAME"                          # NEW: the copy to build from; it replaces game-files once the build is done
if [ "$GAME" != "$GF" ]; then
  NEW="$GF.part"; trap 'rm -rf "$GF.part"' EXIT; echo "== copying the game into $GF"; rm -rf "$NEW"
  cp -cRpL "$GAME" "$NEW" 2>/dev/null || { rm -rf "$NEW"; cp -RpL "$GAME" "$NEW"; }
fi
if [ -n "$DOWNGRADE" ]; then
  echo "== downgrading the copy to 1.7.0.3"
  xdelta3 -d -f -s "$NEW/Fallout3.exe" "$PATCH" "$NEW/Fallout3.exe.new" || { echo "$PATCH does not fit this Fallout3.exe"; exit 1; }
  [ "$(sha "$NEW/Fallout3.exe.new")" = "$SHA" ] || { echo "$PATCH did not give the 1.7.0.3 Fallout3.exe"; exit 1; }
  mv -f "$NEW/Fallout3.exe.new" "$NEW/Fallout3.exe"
fi
# The game loads its data files in order of file date, and Steam's are the download's: give the official ones their release order.
day=1; for m in Fallout3 Anchorage ThePitt BrokenSteel PointLookout Zeta; do
  [ ! -f "$NEW/Data/$m.esm" ] || touch -t "2009010${day}1200" "$NEW/Data/$m.esm"; day=$((day+1))
done
if [ -n "$BUILD" ]; then
  echo "== recompiling Fallout3.exe (about 25 minutes)"; "$HERE/recomp/build_fo3.sh" "$NEW/Fallout3.exe"; "$HERE/recomp/tools/build_app.sh" "$W" >/dev/null
fi
[ -x "$W/app/Fallout3Native" ] || { echo "no build in $W"; exit 1; }
if [ "$NEW" != "$GF" ]; then rm -rf "$GF"; mv "$NEW" "$GF"; fi
GAME="$GF"; EXE="$GAME/Fallout3.exe"
python3 "$HERE/recomp/tools/fnv_art.py" "$GAME" "$DATA/art" --fo3 >/dev/null || echo "   (no art: the launch window uses plain colours)"
A="$APPS/Fallout 3 Native.app"; T="$A.part"; echo "== installing $A"
rm -rf "$T"; mkdir -p "$T/Contents/MacOS" "$T/Contents/Resources"
cp "$W/app/Fallout3Native" "$W/app/shaders.metal" "$W/app/dsr_snapshot.bin" "$T/Contents/MacOS/"
cp "$W/Fallout3.exe" "$T/Contents/Resources/"
P="$T/Contents/Resources/launch.plist"; plutil -create xml1 "$P"
plutil -insert game -string "$GAME" "$P"; plutil -insert data -string "$DATA" "$P"; plutil -insert log -string Fallout3Native "$P"; plutil -insert exe -string Fallout3.exe "$P"
cat > "$T/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Fallout 3 Native</string>
  <key>CFBundleDisplayName</key><string>Fallout 3</string>
  <key>CFBundleIdentifier</key><string>local.fallout3native</string>
  <key>CFBundleExecutable</key><string>Fallout3Native</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.7.0.3</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.games</string>
  <key>GCSupportsGameMode</key><true/>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
I="$(mktemp -d)"
if python3 "$HERE/recomp/tools/extract_icon.py" "$EXE" "$I/g.ico" 2>/dev/null && sips -s format png "$I/g.ico" --out "$I/g.png" >/dev/null 2>&1; then
  sips -z 512 512 "$I/g.png" --out "$I/g512.png" >/dev/null; sips -s format icns "$I/g512.png" --out "$T/Contents/Resources/icon.icns" >/dev/null 2>&1 || true
fi
rm -rf "$I"
codesign --force --deep --sign - "$T" >/dev/null 2>&1; codesign --verify --deep "$T"
rm -rf "$A"; mv "$T" "$A"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$A" 2>/dev/null || true
echo "== done: $A (data in $DATA)"
