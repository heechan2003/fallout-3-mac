#!/bin/bash
# build_fo3.sh <Fallout3.exe> [outdir]
# Recompile the user's own Fallout 3 1.7.0.3 Fallout3.exe (and binkw32.dll from its folder) into C and
# link it with the native runtime (tools/build_runtime.sh). Everything generated stays
# local (work/ is git-ignored).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
EXE="${1:?usage: build_fo3.sh <Fallout3.exe> [outdir]}"; OUT="${2:-$HERE/work/fo3}"
SHA=03cf5ada02fcf789fcf4639e05127d545ff3f69363b926709b8f0c3f8ad29107          # Steam 1.7.0.4 downgraded with the Anniversary Patcher
sha() { if command -v shasum >/dev/null; then shasum -a 256 "$1"; else sha256sum "$1"; fi | cut -d' ' -f1; }
[ "$(sha "$EXE")" = "$SHA" ] || { echo "$EXE is not Steam's Fallout3.exe downgraded to 1.7.0.3 (install_fo3.sh --patch does that: see README.md)"; exit 1; }
PY="$HERE/.venv/bin/python"
[ -x "$PY" ] || { python3 -m venv "$HERE/.venv" && "$HERE/.venv/bin/pip" install -q capstone==5.0.7 unicorn==2.1.4; }
mkdir -p "$OUT"; OUT="$(cd "$OUT" && pwd)"
GAME="$(cd "$(dirname "$EXE")" && pwd)"
python3 "$HERE/tools/compiler_compat.py" "${CC:-clang}" "$OUT/compiler-flags.txt"
# arm64: x86's memory ordering for the game's threads (runtime/rt.h RT_TSO; x86-64 has it natively), and the game's registers
# and x87 values passed in registers (RT_REGARGS, tools/regabi.py)
REGS=(); if [[ "$(uname -m)" == arm64 ]]; then REGS=(--regs); printf '%s -DRT_TSO -DRT_REGARGS\n' "$(head -1 "$OUT/compiler-flags.txt")" > "$OUT/compiler-flags.txt.new" && mv "$OUT/compiler-flags.txt.new" "$OUT/compiler-flags.txt"; fi
cp "$EXE" "$OUT/Fallout3.exe"; EXE="$OUT/Fallout3.exe"
if [[ -n "${FO3_RELINK:-}" && -d "$OUT/obj" ]]; then            # runtime changes only: keep the lifted objects
  if [[ ${#REGS[@]} -gt 0 ]] && ! grep -q '"regs": true' "$OUT/image.json" 2>/dev/null; then
    echo "$OUT was built before registers were passed in registers: run this without FO3_RELINK"; exit 1; fi
  echo "== runtime and link (FO3_RELINK)"; exec "$HERE/tools/build_runtime.sh" "$OUT"
fi
echo "== analysis"
"$PY" "$HERE/tools/analyze.py" "$EXE" "$OUT/analysis.json" > "$OUT/analysis.log"
sed -n '/^functions /p; /^decode failures:/p; /^jump tables /p; /^SEH:/p' "$OUT/analysis.log"
echo "== lifting"
"$PY" "$HERE/tools/lift.py" "$EXE" "$OUT/analysis.json" "$OUT" --game fo3 ${REGS[@]+"${REGS[@]}"} | grep -Ev '^unsupported: \{\}$'
# the game's own DLLs, recompiled into the same image set: Bink video and the
# Ogg Vorbis decoder. Both Vorbis DLLs want 0x10000000, so libvorbisfile is lifted from a copy relocated to 0x11000000
# (tools/rebase_pe.py); loader.c applies the same relocations to the original at run time.
NIMP=$("$PY" -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["imports"]))' "$OUT/image.json")
IMGS=("=")
for spec in binkw32.dll libvorbis.dll libvorbisfile.dll@0x11000000; do
  rel=${spec%@*}; tag=$(echo "$rel" | tr . _); src="$GAME/$rel"
  [ -f "$src" ] || { echo "missing $src"; exit 1; }
  if [[ $spec == *@* ]]; then "$PY" "$HERE/tools/rebase_pe.py" "$src" "$OUT/$rel" "${spec#*@}"; src="$OUT/$rel"; fi
  "$PY" "$HERE/tools/analyze.py" "$src" "$OUT/$tag.json" | head -1
  "$PY" "$HERE/tools/lift.py" "$src" "$OUT/$tag.json" "$OUT" --tag "$tag" --imp-base "$NIMP" ${REGS[@]+"${REGS[@]}"} | { grep -E 'lifted|internal|functions by' || true; }
  NIMP=$((NIMP + $("$PY" -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["imports"]))' "$OUT/${tag}_image.json")))
  IMGS+=("$tag=$rel")
done
"$PY" "$HERE/tools/link_tables.py" "$OUT" "${IMGS[@]}"
echo "== compiling"
rm -rf "$OUT/obj"; mkdir -p "$OUT/obj"
JOBS="${FO3_BUILD_JOBS:-4}"
printf '%s\0' "$OUT"/lift_*.c "$OUT"/*_lift_*.c "$OUT/fntab.c" | xargs -0 -n 1 -P "$JOBS" "$HERE/tools/cc1.sh" "$OUT"
echo "== $(ls "$OUT/obj" | wc -l | tr -d ' ') object files; runtime and link"
"$HERE/tools/build_runtime.sh" "$OUT"
