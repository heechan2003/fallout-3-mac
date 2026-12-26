#!/usr/bin/env python3
"""fo3_drive.py: drive a running, muted test session of the recompiled Fallout 3 from outside (DS_CMDFILE), so that each
step can wait for what the game shows instead of fixed times.
  start <name> [seconds] [ENV=VALUE ...]   run the game in work/drive-<name>/ until it exits (run in the background);
                                           SAVE=<file.fos> puts a save in the data folder, KEEP=1 keeps the data folder
  send <name> <command> ...                host commands: dik:28  ditype:text  shot  click:x,y  mmove:x,y  hold:vk,frames
  shot <name> <label>                      a screenshot, waited for; prints its path
  con <name> <console command> ...         open the console, type each command, close it
  where <address> ...                      the Fallout 3 function holding each address (ref/f3_decomp, 1.7.0.3)
Everything goes to work/ (git-ignored)."""
import bisect, json, os, shutil, subprocess, sys, time
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); ROOT = os.path.dirname(os.path.dirname(HERE))
UNITS = os.path.join(ROOT, 'ref', 'f3_decomp', 'build', 'units.json')
def base(name): return os.path.join(HERE, 'work', 'drive-' + name)
def send(name, *lines):
    with open(os.path.join(base(name), 'cmd'), 'a') as f: f.write(''.join(l + '\n' for l in lines))
def shot(name, label, wait=20):
    p = os.path.join(base(name), label + '.png')
    if os.path.exists(p): os.remove(p)
    send(name, 'shot:' + p); end = time.time() + wait; size = -1
    while time.time() < end:
        if os.path.exists(p):
            s = os.path.getsize(p)
            if s and s == size: return p
            size = s
        time.sleep(0.3)
    raise RuntimeError('no screenshot %s: the game is not carrying out commands' % label)
def pending(name):
    """commands sent but not accepted by the game (0 unless it stopped listening)"""
    sent = sum(1 for l in open(os.path.join(base(name), 'cmd')) if l.strip())
    return sent - open(os.path.join(base(name), 'log.txt'), errors='replace').read().count(': command ')
def frames(name):
    """(frames per second, draws per frame) for each second logged so far; the logged draw count is a running total"""
    import re
    v = [(int(m[1]), float(m[2]), int(m[3])) for m in re.finditer(r'frame (\d+) \(\d+x\d+\) ([\d.]+) fps; draws (\d+)', open(os.path.join(base(name), 'log.txt'), errors='replace').read())]
    return [(b[1], (b[2] - a[2]) / max(b[0] - a[0], 1)) for a, b in zip(v, v[1:])]
def loaded(name, limit=60):
    """wait until the scene is drawn again after a loading screen: three seconds in a row with a steady, larger number of draws"""
    time.sleep(4); end = time.time() + limit
    while time.time() < end:
        d = [x[1] for x in frames(name)[-3:]]
        if len(d) == 3 and min(d) > 150 and max(d) < 1.15 * min(d): break
        time.sleep(1)
    time.sleep(1)
def console(name, *cmds):
    is_open = False
    for c in cmds:
        if not is_open: send(name, 'dik:41'); time.sleep(1.2); is_open = True
        send(name, 'ditype:' + c); time.sleep(0.6 + len(c) * 0.12)
        send(name, 'dik:28'); time.sleep(1.0)
        if c.split()[0].lower() in ('coc', 'cow', 'coe', 'load', 'loadgame'): loaded(name); is_open = False   # travelling closes the console
    if is_open: send(name, 'dik:41'); time.sleep(0.8)
def functions():
    seen = {}
    for u in json.load(open(UNITS))['units']:
        for f in u['functions']: seen[int(f['address'], 16)] = (f['size'], f['symbol'], u['source'])
    return sorted(seen.items())
def where(addrs):
    fs = functions(); keys = [a for a, _ in fs]
    for a in addrs:
        v = int(a, 16); i = bisect.bisect_right(keys, v) - 1
        if i >= 0 and v < keys[i] + max(fs[i][1][0], 1): print('%s  %08x+%x  %s  (%s)' % (a, keys[i], v - keys[i], fs[i][1][1], fs[i][1][2]))
        else: print('%s  not in the decomp%s' % (a, '; after %08x %s' % (keys[i], fs[i][1][1]) if i >= 0 else ''))
def start(name, args):
    secs = int(args.pop(0)) if args and args[0].isdigit() else 300
    extra = dict(a.split('=', 1) for a in args); b = base(name); data = os.path.join(b, 'data')
    if os.path.isdir(b) and not extra.pop('KEEP', None): shutil.rmtree(b)
    saves = os.path.join(data, 'drive_c/Users/player/Documents/My Games/Fallout3/Saves'); os.makedirs(saves, exist_ok=True)
    save = extra.pop('SAVE', None)
    if save: shutil.copy(save, saves)
    open(os.path.join(b, 'cmd'), 'w').close()
    env = dict(os.environ, DS_TEST='1', W32_AUDIO_MUTE='1', DS_NO_PORTMAP='1', DS_NO_DOWNLOADS='1', DS_EXIT_AFTER=str(secs), DS_RESOLUTION='1280x720',
               DS_SHOT_RAW='1', DS_CMDFILE=os.path.join(b, 'cmd'), DS_FRAME_TRACE=os.path.join(b, 'frames.csv')); env.update(extra)
    game = os.environ.get('GAME', os.path.join(ROOT, 'game')); app = os.path.join(HERE, 'work', os.environ.get('FO3_WORK', 'fo3'), 'app/Fallout3Native')   # FO3_WORK=fo3b: another build
    with open(os.path.join(b, 'log.txt'), 'w') as log:
        rc = subprocess.run(['timeout', '-s', 'KILL', str(secs + 30), app, '--exe', os.path.join(HERE, 'work/fo3/Fallout3.exe'), '--game', game, '--data', data],
                            cwd=HERE, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
    print('session', name, 'ended, rc', rc)
if __name__ == '__main__':
    if len(sys.argv) < 3: sys.exit(__doc__)
    cmd, name, rest = sys.argv[1], sys.argv[2], sys.argv[3:]
    if cmd == 'start': start(name, rest)
    elif cmd == 'send': send(name, *rest)
    elif cmd == 'shot': p = shot(name, rest[0]); print(p or 'no screenshot'); sys.exit(0 if p else 1)
    elif cmd == 'con': console(name, *rest)
    elif cmd == 'where': where([name] + rest)
    else: sys.exit(__doc__)
