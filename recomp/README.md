# How the recompiler works

It translates the player's own `Fallout3.exe`, and the Bink and Vorbis DLLs beside it, from x86 into C, which clang
compiles for Apple Silicon. Nothing made from the game is committed: `build_fo3.sh` makes it all locally in `work/`.
Installing and playing: [README](../README.md).

The recompiler and runtime were first written for Dungeon Siege II and then extended for the Fallout engine, so many names
still start with `DS2_` or `DS_`. The runtime also keeps parts that only Dungeon Siege II uses, such as the Test Lab, Miles
sound and DirectPlay.

## Parts

| Part | Where |
|---|---|
| Analysis: finds the functions and jump tables | `tools/analyze.py` |
| Lifter: x86 to C, one C function per original function; SSE and MMX | `tools/lift.py`, `tools/sse.py` |
| Registers and x87 values passed in registers (Apple Silicon): the whole-program analysis and the C it writes | `tools/regabi.py` |
| Tables that join the game and its DLLs | `tools/link_tables.py`, `tools/rebase_pe.py` |
| Runtime core | `runtime/rt.c`, `runtime/rt.h`, `runtime/rt_sse.h` |
| The Windows functions the game uses | `runtime/win32/` |
| Direct3D 9, with the game's own shaders translated to Metal by MojoShader | `runtime/win32/d3d9.c`, `d3d9_shader.c`, `../src/renderer/renderer.m` |
| Fixes for faults in Fallout 3's own code | `runtime/win32/fo3_fixes.c`; single instructions: `FO3_PATCHES` in `tools/lift.py` |
| Mac app and launch window | `host/main.m`, `host/launcher.m` |

For Fallout 3 the analysis finds 87,370 functions and covers 94.9% of the code; 172 jump tables are not resolved, and stop
the game with their address logged if they are ever reached.

## Execution model

- **Memory:** one 4 GB host region; guest address = offset. The image sits at its preferred base `0x400000`, so all
  pointers the game stores (vtables, saves, its own structures) keep their 32-bit values.
- **Functions:** one C function per original function. Registers are C locals, written back to a per-thread context
  around calls. The guest stack is real (`call` pushes the original return address; arguments are read where the
  original reads them), so calling conventions, `this` pointers and stack-walking code behave as before.
- **Calls on Apple Silicon** (`lift.py --regs`, `RT_REGARGS`): a call hands over only the registers the callee needs, as C
  arguments, and gets eax, esp, edx and a float result back in registers; the context is used only where the runtime needs
  it. A call through a pointer looks its target up in a table by address (`rt_target`). The register values in a crash
  report are therefore those of the thread's last call into the runtime.
- **Flags:** lazy — flag-setting instructions record their operands; consumers (`jcc`, `setcc`, `adc`, `sahf` …)
  compute only the flags they need.
- **x87:** (with `--regs`, C locals wherever the stack depth is known; else:) eight doubles + TOP + control/status words, double arithmetic, float rounding at 32-bit stores, `fist(p)` honouring the rounding
  mode. x87 register forms are decoded from the opcode bytes (Intel semantics), not from disassembler text.
- **Indirect calls/jumps:** an address → function table; jump tables become `switch` statements; imports are dispatched
  through `rt_import` (IAT slots hold thunk addresses, so a call through a register still lands there).
- Junk decodes (data read as code) and padding become `rt_unhandled()` traps.

- **Threads:** x86 orders memory more strictly than arm64 and the game's own locks rely on it, so guest memory accesses get
  x86's ordering (`RT_TSO` in `runtime/rt.h`).

## Tests

```sh
python3 tests/runtime_regressions_macos.py          # the runtime, with synthetic data
.venv/bin/python tests/lift_flow_test.py            # the lifter, with synthetic code
tests/fo3_drive.py                                  # a scripted game session (prints its commands)
tests/fo3_soak.py <session> <minutes> [seed]        # a long tour in a running session
```

`tests/fuzz_insn.py` and `tests/fuzz_sse.py` compare translated instructions with an emulator.

## Development switches

`DS_TEST=1` runs in a background window without the launch window or mouse capture, and `W32_AUDIO_MUTE=1` mutes it.
`DS_RESOLUTION=WxH` sets the size. Logs: `D3D9_LOG=1|2` (Direct3D calls), `D3D9_FPS=1`, `W32_TRACE=<file>` (every Windows
call), `W32_SEHLOG=1` (exceptions), `W32_VMLOG=1`, `W32_REGLOG=1` (registry keys not found), `W32_AUDIOLOG=1` (sound level each
second), `W32_DSLOG=1` (sound buffers and effects). `W32_DSFX=0` turns the intercom effect off and `W32_TIMER=0` brings back
the game's own clock (at least 10 ms a frame) and fixed physics step. Crash and hang reports go to `<data>/CrashReports`.

## Known gaps

- C++ exceptions that the game catches and continues from are not implemented.
- DirectSound's I3DL2 reverb is accepted but not rendered.
- The x87 tag word is not modelled, and transcendental functions use the host's maths library.
- NaNs made by SSE maths come out positive instead of negative.
