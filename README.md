# Fallout 3: native port for Apple Silicon Macs

Fallout 3, statically recompiled from your own copy into native arm64 code and drawn with Metal. No Wine, no Rosetta, no
emulator. You need your own Steam copy of the game: no Fallout 3 files are in this repository, and the build makes
everything on your Mac from your files.

| | |
|---|---|
| ![Megaton](docs/screenshots/megaton.jpg) | ![Targeting a deathclaw in VATS](docs/screenshots/vats.jpg) |
| ![The Capitol seen from the trenches on the Mall](docs/screenshots/the-mall.jpg) | ![The Wasteland at sunset](docs/screenshots/wasteland.jpg) |
| ![The bridge into The Pitt](docs/screenshots/the-pitt.jpg) | ![The Pip-Boy](docs/screenshots/pip-boy.jpg) |

*Screenshots of this port, unedited apart from size. The game's art belongs to its owners.*

It is an adaptation of [fallout-nv-mac](https://github.com/Joshspeakman/fallout-nv-mac) by Joshspeakman, where the
recompiler, the Windows layer and the Metal renderer come from. This repository builds Fallout 3 only; for New Vegas, use
the original.

**State: beta.** It has been played and tested on one Mac: an M1 MacBook Air with 8 GB, on macOS 27.2.1. Other Macs and
macOS versions may work but are untested.

## What you need

- An Apple Silicon Mac, about 15 GB of free space (less on APFS, where the game's copy takes no extra space)
- The Xcode command line tools (`xcode-select --install`), which include Python 3
- The Steam version of Fallout 3, unmodified. The five add-ons are used if they are there. **GOG and other versions are
  not supported yet**; the installer recognises them and stops.
- Steam's Fallout 3 is version 1.7.0.4 and the port needs 1.7.0.3, so also:
  - `brew install xdelta`
  - `patch_steam.vcdiff` from the [Fallout Anniversary Patcher](https://www.nexusmods.com/fallout3/mods/24913)
    (free Nexus Mods account needed). Unpack the `.7z` download in Finder; that one file is all you need, not `Patcher.exe`

Steam for Mac does not install Windows games. Copy the `Fallout 3` folder from a Windows PC, or download it with a tool
that signs in to your own Steam account.

## Install

```sh
git clone https://github.com/heechan2003/fallout-3-mac.git fallout-3-mac && cd fallout-3-mac
./install_fo3.sh --game-dir "/path/to/Fallout 3" --patch /path/to/patch_steam.vcdiff
```

`--game-dir` is the folder with `Fallout3.exe` and `Data`. Leave out `--patch` if your `Fallout3.exe` is already
downgraded. The build takes about 25 minutes on an M1 Air and installs **Fallout 3 Native** in `~/Applications`.

Your game folder is only read. The installer works on a copy in `~/Games/Fallout3Native`, where it downgrades
`Fallout3.exe` and sets the dates of the official data files, because the game loads them in order of date. Settings,
saves and logs are kept there too, and reinstalling does not touch them.

Do not share the built app or the `recomp/work` folder: both contain the game's own code.

To update, run `git pull` and the same command again. That replaces the game copy in `~/Games/Fallout3Native/game-files`, so
**mods you added there are deleted**. To keep them, update from that copy instead; it needs no `--patch`:

```sh
./install_fo3.sh --game-dir ~/Games/Fallout3Native/game-files
```

## What works

- New game, dialogue, combat, VATS with the kill camera, the Pip-Boy, containers, terminals, saving and loading
- Interiors and exteriors of the main game and of all five add-ons
- Music, voices and sound effects, with the speaker sound on intercom voices
- 60 fps on the M1 Air at 1440x900 with 4x antialiasing, with short dips when arriving somewhere new

The main story and the add-ons' quests have not been played from start to finish.

## Known limits

- Mods that need FOSE do not work. Other mods are untested.
- Now and then VATS does not open on the first press.
- Room echo (reverb) is not played. The intercom effect is a close match by measurement, not a copy of Windows'.
- The first launch compiles the game's shaders in the background for a minute or two, which can cause brief stutters.

## If something goes wrong

When the game stops unexpectedly, a short report is saved in `~/Games/Fallout3Native/crash-logs` and shown to you. It
stays on your Mac. Attach it to an issue here, with what you were doing. Please don't report Fallout 3 problems to the
original project.

## Development

```sh
recomp/build_fo3.sh "/path/to/Fallout3.exe" && recomp/tools/build_app.sh "$PWD/recomp/work/fo3"   # full build (the exe already 1.7.0.3)
FO3_RELINK=1 recomp/build_fo3.sh "/path/to/Fallout3.exe"                # after changes to the runtime only
python3 recomp/tests/runtime_regressions_macos.py                      # quick checks, no game needed
```

`FO3_BUILD_JOBS` sets the number of parallel compile jobs (4 by default). `recomp/tests/fo3_drive.py` runs a scripted
session and `recomp/tests/fo3_soak.py` a long tour. `recomp/README.md` explains the recompiler.
`recomp/runtime/win32/fo3_fixes.c` has the fixes for faults in the game's own code (single instructions are in
`FO3_PATCHES` in `recomp/tools/lift.py`). Many
names in the shared code still start with `DS2_` or `DS_`: the recompiler was first written for Dungeon Siege II.

## Licence and credits

MIT, see [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md). Fallout is a trademark of its owners; this project is not
affiliated with them.
