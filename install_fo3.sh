#!/bin/bash
# install_fo3.sh --game-dir <folder with the 1.7.0.3 Fallout3.exe and Data> [--app-dir DIR] [--data-dir DIR] [--no-build]
#
# Builds the natively recompiled Fallout 3 from your own copy (1.7.0.3: Steam's 1.7.0.4 downgraded with the Fallout
# Anniversary Patcher) and installs "Fallout 3 Native.app" (Metal; no Wine, no Rosetta). The game folder is only read:
# it is copied (on APFS as a clone, taking no extra space) into the data folder, by default ~/Games/Fallout3Native,
# where settings, saves and logs go too. Reinstalling keeps those. Nothing is downloaded, and there is no updater: pull
# or edit this checkout and run this again. --no-build installs the build already in recomp/work/fo3.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
GAME=""; APPS="$HOME/Applications"; DATA="$HOME/Games/Fallout3Native"; BUILD=1
SHA=03cf5ada02fcf789fcf4639e05127d545ff3f69363b926709b8f0c3f8ad29107
while [ $# -gt 0 ]; do case "$1" in
  --game-dir) GAME="$2"; shift 2;; --app-dir) APPS="$2"; shift 2;; --data-dir) DATA="$2"; shift 2;; --no-build) BUILD=""; shift;;
  *) echo "unknown option $1"; exit 1;; esac; done
[ -n "$GAME" ] || { echo "usage: install_fo3.sh --game-dir <Fallout 3 folder>"; exit 1; }
GAME="$(cd "$GAME" && pwd)"; EXE="$GAME/Fallout3.exe"; W="$HERE/recomp/work/fo3"
[ "$(uname -sm)" = "Darwin arm64" ] || { echo "the native build is for Apple Silicon Macs"; exit 1; }
[ -f "$EXE" ] && [ -f "$GAME/Data/Fallout3.esm" ] || { echo "no Fallout3.exe and Data/Fallout3.esm in $GAME"; exit 1; }
[ "$(shasum -a 256 "$EXE" | cut -d' ' -f1)" = "$SHA" ] || { echo "$EXE is not the downgraded 1.7.0.3 Fallout3.exe"; exit 1; }
if [ -n "$BUILD" ]; then
  echo "== recompiling $EXE (about 25 minutes)"; "$HERE/recomp/build_fo3.sh" "$EXE"; "$HERE/recomp/tools/build_app.sh" "$W" >/dev/null
fi
[ -x "$W/app/Fallout3Native" ] || { echo "no build in $W"; exit 1; }
mkdir -p "$APPS" "$DATA"; APPS="$(cd "$APPS" && pwd)"; DATA="$(cd "$DATA" && pwd)"
case "$GAME/" in "$DATA"/*) ;; *)
  GF="$DATA/game-files"; echo "== copying the game into $GF"; rm -rf "$GF.part"
  cp -cRpL "$GAME" "$GF.part" 2>/dev/null || { rm -rf "$GF.part"; cp -RpL "$GAME" "$GF.part"; }     # -p: the game loads its data files by date
  rm -rf "$GF"; mv "$GF.part" "$GF"; GAME="$GF";;
esac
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
