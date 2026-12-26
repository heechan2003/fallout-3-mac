#!/usr/bin/env python3
"""fo3_soak.py <session> <minutes> [seed]: a long tour in a session already running (fo3_drive.py start <session> ...).
Interiors and exteriors of the game and its add-ons, chosen from the data files; at each: walk, turn, fire, change the
hour, and every third stop quicksave + quickload. One line per stop: frame rate, worst frame, GPU ms, resident memory.
Stops at the first crash (exit code 1). Contact sheets are not made; screenshots are in work/drive-<session>/."""
import os, random, re, statistics as st, struct, subprocess, sys, time, zlib
sys.dont_write_bytecode = True; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fo3_drive as F
from PIL import Image, ImageChops, ImageStat
DATA = os.path.join(os.environ.get('GAME', os.path.join(F.ROOT, 'game')), 'Data')
def places():
    """[(references, console command)]: named interiors, and exterior cells by coordinates"""
    out = []
    for f in ('Fallout3', 'Anchorage', 'ThePitt', 'BrokenSteel', 'PointLookout', 'Zeta'):
        d = open(os.path.join(DATA, f + '.esm'), 'rb').read(); cells = []; worlds = {}; count = {}
        def subs(o, size, fl):
            b = d[o + 24:o + 24 + size]
            if fl & 0x40000: b = zlib.decompress(b[4:])
            k = 0
            while k + 6 <= len(b): n = struct.unpack_from('<H', b, k + 4)[0]; yield b[k:k + 4], b[k + 6:k + 6 + n]; k += 6 + n
        def rec(o, end, world, cell):
            while o < end:
                t = d[o:o + 4]; size = struct.unpack_from('<I', d, o + 4)[0]
                if t == b'GRUP':
                    lab, typ = struct.unpack_from('<Ii', d, o + 8)
                    if typ or d[o + 8:o + 12] in (b'WRLD', b'CELL'): rec(o + 24, o + size, lab if typ == 1 else world, lab if typ in (6, 8, 9, 10) else cell)
                    o += size; continue
                fl, fid = struct.unpack_from('<II', d, o + 8)
                if t in (b'WRLD', b'CELL'):
                    s = dict(subs(o, size, fl)); e = s.get(b'EDID', b'')[:-1].decode('latin1')
                    if t == b'WRLD': worlds[fid] = e
                    else: cells.append((fid, world, e, struct.unpack_from('<ii', s[b'XCLC']) if b'XCLC' in s else None))
                elif t in (b'REFR', b'ACHR', b'ACRE'): count[cell] = count.get(cell, 0) + 1
                o += 24 + size
        rec(0, len(d), None, None)
        for fid, w, e, xy in cells:
            n = count.get(fid, 0)
            if n < 150 or re.search('test|warehouse|dupl|temp', (e + (worlds.get(w) or '')).lower()): continue
            if w is None and e: out.append((n, 'coc ' + e))
            elif w in worlds and xy and xy != (0, 0): out.append((n, 'cow %s %d %d' % (worlds[w], *xy)))
    return out
def main():
    name, minutes = sys.argv[1], float(sys.argv[2]); rnd = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    pid = subprocess.run(['pgrep', '-f', 'Fallout3Native --exe.*drive-%s/' % name], capture_output=True, text=True).stdout.split()[-1]
    alive = lambda: subprocess.run(['ps', '-p', pid], capture_output=True).returncode == 0
    ps = places(); ins = [p for _, p in ps if p.startswith('coc')]; exs = [p for _, p in ps if p.startswith('cow')]; rnd.shuffle(ins); rnd.shuffle(exs)
    print('%d interiors, %d exteriors to choose from; pid %s' % (len(ins), len(exs), pid), flush=True)
    log = os.path.join(F.base(name), 'log.txt'); t0 = time.time(); k = 0; last = None
    F.console(name, 'tgm', 'player.additem 434f 1', 'player.additem 4241 500', 'player.equipitem 434f')
    while time.time() - t0 < minutes * 60:
        p = (ins if k % 2 else exs)[k // 2 % len(ins if k % 2 else exs)]; k += 1; at = os.path.getsize(log); start = time.time()
        F.console(name, p); took = time.time() - start
        if alive():
            if p.startswith('cow'): F.console(name, 'set gamehour to %d' % rnd.randrange(24))
            F.send(name, 'dihold:17,150'); time.sleep(3); F.send(name, 'dimove:%d,0' % rnd.randrange(-1500, 1500)); time.sleep(1); F.send(name, 'diclick'); time.sleep(1)
            F.send(name, 'dihold:17,120'); time.sleep(3)
            pic = Image.open(F.shot(name, 'soak%03d' % k)).convert('RGB').resize((160, 100))
            if last and max(ImageStat.Stat(ImageChops.difference(pic, last)).mean) < 1: print('NOT TRAVELLING: same picture at stop %d: %s' % (k, p)); return 1
            last = pic
        saved = ''
        if alive() and k % 3 == 0: F.send(name, 'dik:63'); time.sleep(4); F.send(name, 'dik:67'); F.loaded(name); saved = 'save+load'
        t = open(log, errors='replace').read()[at:]
        v = [(float(m[1]), float(m[2]), float(m[3])) for m in re.finditer(r'\) ([\d.]+) fps; draws \d+, dropped \S+ gpu ([\d.]+) ms \(max [\d.]+\); longest frame ([\d.]+)', t)]
        rss = subprocess.run(['ps', '-o', 'rss=', '-p', pid], capture_output=True, text=True).stdout.strip(); f = [x[0] for x in v[-9:]]
        odd = [l for l in t.splitlines() if re.search(r'unhandled|exception|crash|not supported|fault|dropped (?!0/0/0/0)', l)][:3]
        print('%5.1f min  %-38s fps %5.1f (low %5.1f)  gpu %5.2f ms  travel %4.1f s  %5d MB  %s%s' % ((time.time() - t0) / 60, p, st.median(f) if f else 0, min(f) if f else 0,
              st.median(x[1] for x in v[-9:]) if v else 0, took, int(rss or 0) // 1024, saved, '  ' + ' | '.join(odd) if odd else ''), flush=True)
        if alive() and F.pending(name) > 0:
            time.sleep(3)
            if F.pending(name) > 0: print('COMMANDS LOST: %d not accepted at stop %d' % (F.pending(name), k)); return 1
        if not alive(): print('GAME ENDED at stop %d: %s\n%s' % (k, p, t[-3000:])); return 1
    print('done: %d stops, no crash' % k); return 0
if __name__ == '__main__': sys.exit(main())
