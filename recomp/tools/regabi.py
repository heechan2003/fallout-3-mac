"""regabi.py: the register-passing form of the recompiled C (lift.py --regs; runtime/rt.h RT_REGARGS).

In the plain form every call writes all registers and the lazy flags to the context and reads them back, and the x87
stack lives there. Here a guest function is a C function that takes ecx, edx, ebx, esp, ebp, esi and edi as arguments and
returns eax, esp and edx (and st(0), if it returns a float), and the x87 stack is C locals. What makes that possible is
worked out over the whole program first, each until nothing changes:
  live-in     the registers a function, or what it calls, reads before writing: a call passes only those (else 0); eax
              goes through the context, for the few helpers that take it.
  kept        ebx, ebp, esi, edi restored at every exit: the caller then keeps its own copy. A function that doesn't
              (e.g. __EH_prolog) leaves them in the context, where its callers read them.
  esp         a function that always returns with esp as it was, plus the same amount: callers add it themselves.
  x87         how many values a function takes and leaves. Usually none, or one left: a float result, returned in a
              register. A function that does something else, or changes the control word, keeps the stack in the context
              ("raw") like in the plain form. Where the callee is unknown a result comes back through the context.
Flags are passed, through the context, only to and from the few hand-written helpers that use them that way. The direction
flag is clear at calls and returns, as the Windows calling convention has it.
Functions run in worker processes, one per range of output files; the results of each round are shared by the parent."""
import re, os, sys, collections, multiprocessing, pickle
from capstone import x86 as X
R = ['eax', 'ecx', 'edx', 'ebx', 'esp', 'ebp', 'esi', 'edi']; BIT = {r: 1 << k for k, r in enumerate(R)}
EAX, ECX, EDX, EBX, ESP, EBP, ESI, EDI = (1 << k for k in range(8)); CF, ZF = 256, 512
KEPT = EBX | EBP | ESI | EDI; SCRATCH = EAX | ECX | EDX; ALLREG = 255; ARGS = [r for r in R if r != 'eax']
RET_FORMS = ('ret', 'repz ret', 'rep ret', 'bnd ret')

# ---- what an instruction's C text does to registers and flags: (reads, kills, reads as "push reg" only) ----
NAME = re.compile(r'\b(eax|ecx|edx|ebx|esp|ebp|esi|edi)\b'); COND = re.compile(r'\b(if|while|for|switch)\b')
FLAGTOK = re.compile(r'LF\(LF_|flag_cf\(&f\)|flags_get\(&f\)|flags_set\(&f, .*?, ([A-Z_ |0-9a-fxu]+)\);|\bCC_[A-Z]+|\bSPILL\b')
memo = {}
def effects(text):
    e = memo.get(text)
    if e is None:
        rd = kill = 0
        if 'SPILL' in text: rd = ALLREG
        cond = COND.search(text); lim = cond.start() if cond else len(text)
        for r in set(NAME.findall(text)):
            b = BIT[r]
            if rd & b: continue
            m = re.search(r'\b%s\b' % r, text); w = re.compile(r'%s = ([^;]*);' % r).match(text, m.start())
            if w and m.start() < lim and not re.search(r'\b%s\b' % r, w.group(1)): kill |= b
            else: rd |= b
        fl = CF | ZF
        for m in FLAGTOK.finditer(text):                      # CF and the others apart: inc and dec keep CF
            t = m.group(0)
            if t.startswith('LF('):
                if m.start() < lim: kill |= fl & ~rd & (ZF if 'LF_INC' in t or 'LF(LF_DEC' in text[m.start():m.start() + 12] else CF | ZF)
            elif t == 'flag_cf(&f)':
                if 'f.cin = flag_cf' not in text[max(0, m.start() - 8):m.end()] or 'LF_INC' not in text and 'LF_DEC' not in text: rd |= CF & ~kill
            elif t.startswith('flags_set'):
                if m.start() < lim and 'F_CF' in t: kill |= CF & ~rd
                if m.start() < lim and 'F_ZF' in t and 'F_SF' in t: kill |= ZF & ~rd
            elif t == 'SPILL': pass
            elif t in ('CC_B', 'CC_AE'): rd |= CF & ~kill
            elif t in ('CC_BE', 'CC_A') or t.startswith('flags_get'): rd |= (CF | ZF) & ~kill
            else: rd |= ZF & ~kill
        e = memo[text] = (rd, kill)
        if len(memo) > 400000: memo.clear()
    return e

# ---- x87 ----
XTOK = re.compile(r'FPUSH\(|FPOP\(\)|ST\((\d)\)|rt_fcom\(c, |rt_fnstsw\(c\)|\bPC\(|c->fsw|c->top|rt_f32\(c->fcw, |rt_(?:fxam|fprem|fldenv|fnstenv|fnsave|frstor|fcw_set)\(c')
def x87_effect(text):
    """(values needed below, change of depth, needs the context form) or None"""
    if 'ST(' not in text and 'FPUSH' not in text and 'FPOP' not in text and '(c' not in text and 'c->' not in text: return None
    d = req = 0; raw = False; seen = False
    ms = list(XTOK.finditer(text)); pend = []
    for m in ms:
        t = m.group(0)
        while pend and m.start() >= pend[-1]: pend.pop(); d += 1
        if t == 'FPUSH(': pend.append(close(text, m.end())); seen = True
        elif t == 'FPOP()': req = max(req, 1 - d); d -= 1; seen = True
        elif t[:3] == 'ST(': req = max(req, int(m.group(1)) + 1 - d); seen = True
        elif t == 'c->top' or t.startswith('rt_f') and t.endswith('(c') and not t.startswith('rt_fcom'): raw = seen = True
        elif t != 'PC(': seen = True
    d += len(pend)
    return (req, d, raw) if seen else None
def close(text, k):
    n = 1
    while n: n += {'(': 1, ')': -1}.get(text[k], 0); k += 1
    return k
def x87_static(text, d):
    """the instruction with the stack in locals s0 (deepest) up; d values on it before"""
    out = []; k = 0; stack = []                                # (end, text to put there, depth change)
    while True:
        m = XTOK.search(text, k); e = m.start() if m else len(text)
        while stack and stack[-1] <= e: q = stack.pop(); out.append(text[k:q]); k = q; d += 1
        out.append(text[k:e])
        if not m: return ''.join(out)
        t = m.group(0); k = m.end()
        if t == 'FPUSH(': out.append('s%d = (' % d); stack.append(close(text, k))
        elif t == 'FPOP()': d -= 1
        elif t[:3] == 'ST(': out.append('s%d' % (d - 1 - int(m.group(1))))
        elif t == 'rt_fcom(c, ': out.append('FCOM(')
        elif t == 'rt_fnstsw(c)': out.append('rt_fsw_top(fsw, c->top - %du)' % d if d else 'rt_fsw_top(fsw, c->top)')
        elif t == 'PC(': out.append('(')
        elif t == 'c->fsw': out.append('fsw')
        elif t.startswith('rt_f32'): out.append('(float)(')
CMP = {5: ('fca >= fcb', '!(fca < fcb)'), 0x41: ('fca > fcb', '!(fca <= fcb)'), 0x44: ('(fca < fcb || fca > fcb)', '!(fca == fcb)'),
       1: ('fca >= fcb', 'fca >= fcb'), 0x40: ('(fca < fcb || fca > fcb)', '(fca < fcb || fca > fcb)')}   # test ah, mask: (ZF, PF)

TOK = re.compile(r'@([CITJ])([0-9a-f]+)@;|@([NMRD])@;'); GOTO = re.compile(r'goto L_([0-9a-f]{8});')

class Fn:
    __slots__ = ('va', 'order', 'text', 'succ', 'rd', 'kill', 'call', 'exits', 'fall', 'xe', 'st', 'labels', 'after', 'frame', 'seh', 'first',
                 'calls', 'x', 'depth', 'ucall', 'flagfn', 'hasx', 'rawtok', 'live', 'insn')

def translate(L, f):
    """lift.py's text of a function plus what the analyses need, without the instructions themselves"""
    insns = L.collect(f); seh = L.seh_handlers(insns)
    if seh: insns = L.collect(f, seh)
    L.cur_seh = set(seh); order = sorted(insns); q = Fn(); q.va = f; q.order = order; q.seh = seh
    q.frame = L.ebp_frame = L.keeps_frame(f, insns); L.slots = L.method_slots(order, insns)
    index = {va: k for k, va in enumerate(order)}; callees = set(); labels = {f}; labels.update(seh)
    q.text = []; q.after = {}; q.succ = []; q.rd = []; q.kill = []; q.call = {}; q.fall = set(); q.exits = {}; q.xe = {}; q.st = {}; q.insn = []; q.flagfn = q.rawtok = False; q.calls = set()
    for k, va in enumerate(order):
        i = insns[va]
        try: body = L.emit(i, f, insns, callees)
        except (L.Unsupported, KeyError, IndexError, AttributeError) as e:
            if not isinstance(e, L.Unsupported): e = L.Unsupported('internal %s: %s' % (type(e).__name__, e)); L.internal.append((va, str(e)))
            L.unsup[str(e)] += 1
            if L.illegal_seh: body = 'SPILL; rt_exception(c, 0x%08xu, 0xc000001du); /* illegal here: %s */ RELOAD;' % (va, str(e).replace('"', '').replace('*/', ''))
            else: body = 'SPILL; rt_unhandled(c, 0x%08xu, "%s");' % (va, str(e).replace('"', ''))
        if seh and i.mnemonic == 'mov' and i.op_str == 'dword ptr fs:[0], esp':
            cases = ' '.join('case 0x%08xu: goto L_%08x;' % (h, h) for h in seh)
            body += (' { static const uint32_t seh_h[] = {%s, 0}; seh_pad.frame = (uint32_t)esp; seh_pad.handlers = seh_h; seh_pad.c = c; SPILL; rt_seh_push(&seh_pad);'
                     ' if (_setjmp(seh_pad.jb)) { RELOAD; switch (seh_pad.target) { %s } } }') % (', '.join('0x%08xu' % h for h in seh), cases)
        if va in L.hooks: body = 'SPILL; rt_hook(c, 0x%08xu); RELOAD; /* hook: %s */ ' % (va, L.hooks[va]) + body
        if va == f and va in L.overrides: body = 'SPILL; if (rt_override(c, 0x%08xu)) return rt_ret(c); RELOAD; /* override: %s */ ' % (va, L.overrides[va]) + body
        falls = L.falls_through(i); nxt = va + i.size
        g = ''
        if falls and (k + 1 == len(order) or order[k + 1] != nxt): g = q.after[k] = L.goto(nxt, f, insns, callees); labels.add(nxt); falls = False
        both = body + g
        q.succ.append(tuple({index[int(t, 16)] for t in GOTO.findall(both)}) + ((k + 1,) if falls else ()))
        labels.update(int(t, 16) for t in GOTO.findall(both))
        for m in TOK.finditer(both):
            kind = m.group(1) or m.group(3); a = m.group(2)
            t = int(a, 16) if kind in 'CT' else int(a) if a else 0
            if kind in 'CT': q.calls.add(t)
            if kind in 'CIN': q.call[k] = (kind, t)
            else: q.exits.setdefault(k, []).append((kind, t)); q.fall |= {(k, t)} if k in q.call and kind == 'T' else set()   # (after a call at the very end: perhaps one that never returns)
        plain = re.sub(r'/\*.*?\*/', '', both); r, kl = effects(plain); q.rd.append(r); q.kill.append(kl)
        if 'flags_get(' in plain or 'popfd' == i.mnemonic: q.flagfn = True
        xe = x87_effect(plain)
        if xe: q.xe[k] = xe; q.rawtok |= xe[2]
        s = stackop(i, plain)
        if s: q.st[k] = s
        q.text.append(body); q.insn.append((i.mnemonic, i.op_str) if i.mnemonic in ('std', 'cld', 'popfd', 'jp', 'jnp', 'je', 'jne', 'test', 'fnstsw') or i.mnemonic == 'push' else None)
    q.labels = labels; q.first = index.get(f, 0); q.hasx = bool(q.xe); q.x = ('D',)
    return q, callees
def stackop(i, text):
    """an instruction's effect on esp, ebp and saved registers, for the kept and esp analyses"""
    mn = i.mnemonic; o = i.operands
    def reg(x): return i.reg_name(x.reg) if x.type == X.X86_OP_REG else None
    if mn == 'push': return ('push', BIT.get(reg(o[0]) or '', 0))
    if mn == 'pop': return ('pop', BIT.get(reg(o[0]) or '', 0))
    if mn == 'leave': return ('leave',)
    if mn in RET_FORMS: return ('ret', (o[0].imm & 0xffff) if o else 0)
    if len(o) == 2 and reg(o[0]) == 'esp':
        if mn in ('add', 'sub') and o[1].type == X.X86_OP_IMM: k = o[1].imm & 0xffffffff; k -= (k >> 31) << 32; return ('add', k if mn == 'add' else -k)
        if mn == 'mov' and reg(o[1]) == 'ebp': return ('lea', 'ebp', 0)
        if mn == 'lea' and not o[1].mem.index and o[1].mem.base and i.reg_name(o[1].mem.base) in ('ebp', 'esp'): return ('lea', i.reg_name(o[1].mem.base), o[1].mem.disp)
        if mn in ('cmp', 'test'): return None
        return ('esp?',)
    if mn == 'mov' and reg(o[0]) == 'ebp' and reg(o[1]) == 'esp': return ('frame',)
    if mn == 'mov' and o[0].type != o[1].type and (reg(o[0]) or reg(o[1]) or '')  in ('ebx', 'ebp', 'esi', 'edi'):   # saved or restored with mov
        m = o[0] if o[0].type == X.X86_OP_MEM else o[1]
        if m.type == X.X86_OP_MEM and not m.mem.index and m.mem.base and i.reg_name(m.mem.base) in ('esp', 'ebp'):
            return ('save' if m is o[0] else 'load', i.reg_name(m.mem.base), m.mem.disp, BIT[reg(o[0]) or reg(o[1])])
    w = 0
    for r in ('ebx', 'ebp', 'esi', 'edi'):
        if re.search(r'\b%s (?:[-+]?=) ' % r, text) or r + '++' in text or '&' + r in text or 'RELOAD' in text: w |= BIT[r]
    if re.search(r'\besp (?:[-+]?=) ', text) and '@' not in text: return ('esp?',)
    if o and o[0].type == X.X86_OP_MEM and mn not in ('cmp', 'test', 'call', 'jmp') and not o[0].mem.index and o[0].mem.base:
        b = i.reg_name(o[0].mem.base)
        if b in ('esp', 'ebp') and (mn[0] != 'f' or mn[:3] in ('fst', 'fis', 'fns', 'fnc')): return ('store', b, o[0].mem.disp, max(o[0].size, 1), w)
    return ('wr', w) if w else None

def reach(q, s0, step, merge):
    """forward dataflow over instruction indexes"""
    st = {q.first: s0}; work = [q.first]
    while work:
        k = work.pop(); out = step(k, st[k])
        for n in q.succ[k]:
            o = st.get(n)
            m = out if o is None else merge(o, out)
            if m != o: st[n] = m; work.append(n)
    return st

# ---- kept registers and esp ----
def helper(q):
    """the compiler's shared prologues (__SEH_prolog4, __EH_prolog3...: they save ebx, esi and edi and make the caller's frame) 'P'
    and epilogues (they undo that) 'E'"""
    if len(q.order) > 45 or q.call: return None
    pu = pop = 0; esp = False
    for k, o in q.st.items():
        if o[0] == 'push': pu |= o[1]
        elif o[0] == 'pop': pop |= o[1]
        elif o[0] == 'esp?' or o[0] == 'lea' and o[1] == 'ebp': esp = True
    three = EBX | ESI | EDI
    return 'P' if pu & three == three and not pop & three and esp else 'E' if pop & (three | EBP) == three | EBP and not pu & three and esp and pu & ECX else None
def frames(q, G):
    """(registers kept, bytes the return adds to esp or None, how: 1 by matching pops, 'P'/'E' a helper) from the callees' results"""
    h = helper(q)
    if h: return (KEPT & ~(EBP if h == 'P' else KEPT), None, h)
    keep = KEPT; amounts = set(); ok = True; heur = 0
    def step(k, s):
        nonlocal heur
        esp, ebp, reg, slots = s; o = q.st.get(k)
        if k in q.call:
            kind, t = q.call[k]
            if o and o[0] == 'push': pass
            if kind == 'C':
                g = G.get(t)
                if g and g[2] == 'P': return None, None, reg & ~EBP, slots | {(None, b) for b in (EBX, EBP, ESI, EDI) if reg & b}
                if g and g[2] == 'E': return None, None, reg | sum({x[1] for x in slots}), slots
                reg &= g[0] if g else KEPT; ebp = ebp if (g is None or g[0] & EBP) else None
                esp = esp + g[1] - 4 if esp is not None and g and g[1] is not None else None   # (the return address, pushed by the call, is not in esp here)
            else: esp = None
            return esp, ebp, reg, slots
        if not o: return s
        op = o[0]
        if op == 'push':
            if esp is not None:
                esp -= 4; slots = frozenset(x for x in slots if abs(x[0] - esp) >= 4)
                if o[1] & reg: slots |= {(esp, o[1])}
            elif o[1] & reg: slots |= {(None, o[1])}
        elif op == 'pop':
            b = o[1]
            if b & KEPT:
                if esp is not None: reg = reg | b if (esp, b) in slots else reg & ~b
                elif any(x[1] == b for x in slots): reg |= b; heur = 1
                else: reg &= ~b
                if b == EBP: ebp = None
            if b == ESP: esp = None
            elif esp is not None: esp += 4
        elif op == 'add': esp = None if esp is None else esp + o[1]
        elif op == 'lea':
            base = ebp if o[1] == 'ebp' else esp; esp = None if base is None else base + o[2]
        elif op == 'frame': ebp = esp; reg &= ~EBP
        elif op == 'leave':
            esp = ebp
            if esp is not None: reg = reg | EBP if (esp, EBP) in slots else reg & ~EBP; esp += 4
            else: reg &= ~EBP
            ebp = None
        elif op == 'esp?': esp = None
        elif op == 'save':
            b = esp if o[1] == 'esp' else ebp
            if b is not None:
                a = b + o[2]; slots = frozenset(x for x in slots if x[0] is None or abs(x[0] - a) >= 4)
                if o[3] & reg: slots |= {(a, o[3])}
        elif op == 'load':
            b = esp if o[1] == 'esp' else ebp
            reg = reg | o[3] if b is not None and (b + o[2], o[3]) in slots else reg & ~o[3]
            if o[3] == EBP: ebp = None
        elif op == 'store':
            b = esp if o[1] == 'esp' else ebp
            if b is not None: a = b + o[2]; slots = frozenset(x for x in slots if x[0] is None or a + o[3] <= x[0] or a >= x[0] + 4)
            reg &= ~o[4]
            if o[4] & EBP: ebp = None
        elif op == 'wr':
            reg &= ~o[1]
            if o[1] & EBP: ebp = None
        return esp, ebp, reg, slots
    def merge(a, b): return (a[0] if a[0] == b[0] else None, a[1] if a[1] == b[1] else None, a[2] & b[2], a[3] & b[3])
    if not q.order: return (0, None, 0)
    st = reach(q, (0, None, KEPT, frozenset()), step, merge)
    for k, ex in q.exits.items():
        if k not in st: continue
        s = st[k]
        for kind, t in ex:
            kp = s[2]; a = None
            if kind == 'D' or (k, t) in q.fall and (G[t][0] != KEPT or G[t][1] is None): continue   # taken for a call that doesn't return
            if kind == 'R': a = 4 + q.st[k][1] if s[0] == 0 else None
            elif kind == 'T':
                g = G.get(t); kp &= g[0] if g else KEPT
                a = g[1] if g and s[0] == 0 else None
                if (k, t) in q.fall:                             # the state is the one before the call
                    h = G[q.call[k][1]] if q.call[k][0] == 'C' else (KEPT, None, 0); kp &= h[0]; a = a if h[1] == 4 else None
            keep &= kp; amounts.add(a)
    return (keep, amounts.pop() if len(amounts) == 1 else None, heur)

# ---- x87 depth ----
KNOWN = {}
def x87_class(q, cls, final=False):
    r = x87_class_(q, cls, final)
    return ('R',) + KNOWN[q.va] if q.va in KNOWN else r
def x87_class_(q, cls, final):
    """('0',) nothing, ('1',) a float result, ('D',) unknown: one may be left in the context, ('R', needs, change) the context
    form. Also sets q.depth and q.ucall (unknown calls whose result is taken) when the function keeps its stack in locals."""
    unknown = any(t[0] != 'C' or cls.get(t[1], ('D',))[0] == 'D' or cls[t[1]] [0] == 'R' and cls[t[1]][2] is None for t in q.call.values()) or \
              any(t[0] in 'MJ' or t[0] == 'T' and (cls.get(t[1], ('D',))[0] == 'D' or cls[t[1]][0] == 'R' and cls[t[1]][2] is None) for ex in q.exits.values() for t in ex)
    if not q.hasx and all(cls.get(t, ('D',))[0] in 'D0' for t in q.calls):
        if final: q.depth = {}; q.ucall = set()
        return ('D',) if unknown else ('0',)
    if not q.rawtok:
        for last in (0, 1):
            r = walk(q, cls, last, False)
            if r:
                depth, ends, uc, _ = r
                if final: q.depth = depth; q.ucall = uc
                if ends <= {0}: return ('D',) if unknown else ('0',)
                if ends == {1}: return ('1',)
    r = walk(q, cls, 0, True)
    if final: q.depth = None; q.ucall = set()
    if r and len(r[1]) == 1: return ('R', r[3], r[1].pop() if not unknown else None)
    return ('R', r[3] if r else 8, None)
def walk(q, cls, last, neg):
    n = len(q.order); need = [0] * n; pred = [[] for _ in range(n)]; kindof = lambda t: 'D' if t[0] in 'INMJ' else cls.get(t[1], ('D',))
    for k in range(n):
        for s in q.succ[k]: pred[s].append(k)
    work = list(range(n))                                       # values each point needs (a lower bound), backwards
    for k in work: need[k] = -99
    while work:
        k = work.pop(); a = max([need[s] for s in q.succ[k]] + [last if any(t[0] != 'D' for t in q.exits.get(k, ())) else 0, 0])
        if k in q.call:
            c = kindof(q.call[k])
            if c[0] == 'R' and c[2] is not None: a = max(c[1], a - c[2])
            elif c[0] != '0': a = max(a - 1, 0)
        x = q.xe.get(k)
        if x: a = max(x[0], a - x[1])
        if a != need[k] and a > need[k]:
            need[k] = a; work.extend(pred[k])
            if a > 9: return None
    depth = {q.first: 0}; work = [q.first]; ends = set(); uc = set(); low = 0
    def after(k, d, t, want):                                   # depth after a call
        nonlocal low
        c = kindof(t)
        if c[0] == '0': return d
        if c[0] == '1': return d + 1
        if c[0] == 'R' and c[2] is not None:
            low = max(low, c[1] - d)
            return None if not neg and d < c[1] else d + c[2]
        if d > 0 and not neg: return None                       # nothing is left on the x87 stack across an ordinary call
        if want > d: uc.add((k, t)); return d + 1
        return d
    while work:
        k = work.pop(); d = depth[k]; x = q.xe.get(k)
        if x:
            low = max(low, x[0] - d)
            if not neg and x[0] > d: return None
            d += x[1]
            if d > 8 or d < -8: return None
        if k in q.call:
            d = after(k, d, q.call[k], max([need[s] for s in q.succ[k]] + [0]))
            if d is None: return None
        for t in q.exits.get(k, ()):
            if t[0] == 'D': continue
            e = d if t[0] == 'R' else after(k, d, t, last)
            if e is None: return None
            ends.add(e)
        for s in q.succ[k]:
            if s not in depth: depth[s] = d; work.append(s)
            elif depth[s] != d: return None
    return depth, ends, uc, low

# ---- liveness ----
def live(q, IN, G, out, weak):
    """registers and flags read later, before each instruction; weak: a push of a scratch register doesn't count"""
    n = len(q.order); lv = [0] * n; pred = [[] for _ in range(n)]
    for k in range(n):
        for s in q.succ[k]: pred[s].append(k)
    work = list(range(n)); inw = [True] * n
    while work:
        k = work.pop(); inw[k] = False; a = 0
        for s in q.succ[k]: a |= lv[s]
        for kind, t in q.exits.get(k, ()): a |= ESP | (IN.get(t, 0) if kind == 'T' else out if kind == 'R' else out & ~SCRATCH | ALLREG & ~(SCRATCH if weak else EAX))
        if k in q.call: a = before_call(q.call[k], a, IN, G, weak)
        r = q.rd[k]
        if weak and q.insn[k] and q.insn[k][0] == 'push' and q.insn[k][1] in ('eax', 'ecx', 'edx'): r &= ~BIT[q.insn[k][1]]
        a = a & ~q.kill[k] | r
        if a != lv[k]:
            lv[k] = a
            for p in pred[k]:
                if not inw[p]: inw[p] = True; work.append(p)
    return lv
def before_call(call, a, IN, G, weak):
    kind, t = call
    if kind == 'C': return a & ~(SCRATCH | CF | ZF | KEPT & ~G[t][0]) | IN.get(t, 0) | ESP
    return a & ~(SCRATCH | CF | ZF) | ALLREG & ~(SCRATCH if weak else EAX)    # (what an unknown callee gets in ecx may be left over)

# ---- output ----
def generate(q, W):
    IN, G, OUT, cls = W['in'], W['frames'], W['out'], W['cls']; f = q.va; mine = cls[f]; flt = mine[0] == '1'; raw = q.depth is None
    lv = live(q, IN, G, OUT.get(f, 0), False); FL = CF | ZF; T = 'RVF' if flt else 'RV'; xs = set(); out = []; k = 0
    def args(t):
        need = ALLREG if t is None else IN.get(t, 0)
        return ', '.join(r if need & BIT[r] or r == 'esp' else '0' for r in ARGS)
    def leave():                                                 # what a caller reads from the context
        return ''.join('c->%s = %s; ' % (r, '(uint32_t)' + r) for r in R if OUT.get(f, 0) & BIT[r] & ~(EAX | EDX)) + ('c->f = f; ' if OUT.get(f, 0) & FL else '')
    def value(call, d, k, tail=False):
        """the call itself and its x87 side; returns (text, depth after)"""
        kind, t = call; pre = post = ''; ty = 'RV'
        if kind in 'CT':
            c = cls[t]; ty = 'RVF' if c[0] == '1' else 'RV'; fn = 'f_%08x(c, %s)' % (t, args(t))
            if IN.get(t, 0) & EAX: pre += 'c->eax = eax; '
            if IN.get(t, 0) & FL: pre += 'c->f = f; '
        else:
            c = ('D',); pre += 'c->eax = eax; ' if W['icall_eax'] or kind in 'IJ' else ''
            pre += 'c->tc = %d; ' % t if kind in 'IJ' else ''; fn = 'rt_import_regs(c, %s)' % args(None) if kind in 'IJ' else 'rt_target(c, t)(c, %s)' % args(None)
        if raw: post = 'FPUSH(r.f); ' if c[0] == '1' else ''
        elif c[0] == '1': xs.add(d); post = 's%d = r.f; ' % d; d += 1
        elif c[0] == 'R' and c[2] is not None and (d or c[2]):
            pre += ''.join('rt_x87_push(c, s%d); ' % j for j in range(d)); d += c[2]
            post = ''.join('s%d = rt_x87_pop(c); ' % j for j in range(d - 1, -1, -1)); xs.update(range(d))
        elif (k, call) in q.ucall: xs.add(d); post = 's%d = rt_x87_pop(c); ' % d; d += 1
        return pre, ty, fn, post, d
    def exit_(d):
        if raw or not flt: return leave() + 'return (%s){eax, esp, edx};' % T
        xs.add(0); return leave() + 'return (RVF){eax, esp, edx, s0};'
    for k, va in enumerate(q.order):
        d = 0 if raw else q.depth.get(k)
        body = q.text[k]
        if va in q.labels: out.append('L_%08x:;\n' % va)
        if d is None and q.depth: d = 0                          # not reached
        if not raw and k in q.xe:
            body = x87_static(body, d) if k in q.depth else 'SPILL; rt_unhandled(c, 0x%08xu, "unreachable x87 code");' % va
            xs.update(int(x) for x in re.findall(r'\bs(\d)\b', body)); d += q.xe[k][1]
            cc = None
        else: cc = None if raw else compare(q, k)
        if cc: body = re.sub(r'if \(CC_\w+\)', 'if (%s)' % cc, body, count=1)
        def sub(m):
            kind = m.group(1) or m.group(3); t = m.group(2); t = int(t, 16) if kind in 'CT' else int(t) if t else 0; pop = 'rt_seh_pop(&seh_pad); ' if q.seh else ''
            if kind == 'R': return '{ %s%s }' % (pop, exit_(d))
            pre, ty, fn, post, e = value((kind, t), d, k)
            if kind in 'TMJD':
                if ty == T and not post and not pre.count('rt_x87') and not leave() and not q.seh: return '{ %s__attribute__((musttail)) return %s; }' % (pre, fn)
                # a function known here leaves what the caller reads in the context itself; any other keeps these registers
                own = ''.join('c->%s = %s; ' % (x, '(uint32_t)' + x) for x in R if OUT.get(f, 0) & KEPT & BIT[x]) if kind in 'MJ' else ''
                return '{ %s%s%s r = %s; %s%s%s }' % (pop, pre, ty, fn, post, own, ('return (%s){r.a, r.s, r.d%s};' % (T, ', s0' if flt and not raw else '')))
            after = 0
            for s in q.succ[k]: after |= lv[s]
            back = 'eax = (uint32_t)r.a; edx = (uint32_t)r.d; '
            if kind == 'C':
                kp, amt, _ = G[t]
                back += 'esp += %du; ' % amt if amt is not None else 'esp = r.s; '
                back += ''.join('%s = c->%s; ' % (r, r) for r in R if OUT.get(t, 0) & BIT[r] & ~(EAX | EDX)) + ('f = c->f; ' if OUT.get(t, 0) & FL else '')
            else: back += 'esp = r.s; '
            return '{ %s%s r = %s; %s%s}' % (pre, ty, fn, back, post)
        body = TOK.sub(sub, body)
        out.append('#line %d "x86"\n    /* %08x */ %s\n' % (va, va, body))
        if k in q.after: out.append('    ' + TOK.sub(sub, q.after[k]) + '\n')
    last = len(q.order) - 1
    if not any(e[0] in 'RTMJ' for e in q.exits.get(last, ())): out.append('    { %s }\n' % exit_(0))
    s = 'RT_CC %s f_%08x(RT_PARAMS%s)\n{\n    uint8_t *const M = G_MEM; uint32_t eax = %s; %s ebp = ebp_; %s;\n' % (
        T, f, '_RAW' if raw or q.seh else '', 'c->eax' if IN.get(f, 0) & EAX else '0', 'uint64_t' if q.frame else 'uint32_t', 'LFs f = c->f' if q.flagfn or IN.get(f, 0) & FL else 'LFs f = {.eflags = 0x202}')
    if xs and not raw: s += '    double %s;\n' % ', '.join('s%d = 0' % x for x in sorted(xs))
    if not raw and q.hasx and any('FCOM' in x or 'fsw' in x for x in out): s += '    double fca = 0, fcb = 0; uint32_t fsw = c->fsw;\n'
    if q.seh: s += '    RtSehPad seh_pad;\n'
    if not q.order: s += '    SPILL; rt_unhandled(c, 0x%08xu, "no decoded instructions at code target");\n' % f
    elif q.order[0] != f: s += '    goto L_%08x;\n' % f
    s += ''.join(out) + '}\n'
    if flt: s += 'RT_CC RV w_%08x(RT_PARAMS_RAW)\n{ RVF r = f_%08x(c, ecx, edx, ebx, esp, ebp_, esi, edi); rt_x87_push(c, r.f); return (RV){r.a, r.s, r.d}; }\n' % (f, f)
    return s
def compare(q, k):
    """fcom ...; fnstsw ax; test ah, mask; jcc: the comparison itself, if nothing can come between"""
    j = q.insn[k]
    if not j or j[0] not in ('jp', 'jnp', 'je', 'jne') or k < 3 or q.order[k] in q.labels: return None
    t = q.insn[k - 1]
    if not t or t[0] != 'test' or not t[1].startswith('ah, ') or k not in q.succ[k - 1]: return None
    p = CMP.get(int(t[1][4:], 0)) if t[1][4:5].isdigit() else None
    if not p or q.order[k - 1] in q.labels: return None
    want = 'fnstsw'
    for b in range(k - 2, max(k - 14, -1), -1):
        if b + 1 not in q.succ[b] or b in q.call: return None
        if want == 'fnstsw' and q.insn[b] and q.insn[b][0] == 'fnstsw' and q.insn[b][1] == 'ax': want = 'fcom'
        elif want == 'fcom' and 'rt_fcom(' in q.text[b]: return p[j[0] in ('jp', 'jnp')] if j[0] in ('jp', 'je') else '!(%s)' % p[j[0] == 'jnp']
        elif want == 'fnstsw' and (q.rd[b] | q.kill[b]) & EAX or 'rt_fcom(' in q.text[b] or 'fsw' in q.text[b]: return None
        if q.order[b] in q.labels: return None
    return None

# ---- workers ----
def worker(L, conn, funcs):
    fns = {}; bad = set()
    for f in funcs:
        q, callees = translate(L, f); fns[f] = q; bad |= {t for t in callees if t not in L.funcs}; L.cache.clear()
    conn.send(('ready', bad, L.unsup, L.internal, L.unres_jt)); W = {}
    while True:
        cmd, data = conn.recv()
        if cmd == 'stop': return
        if cmd == 'frames':
            W['frames'] = data[0]; conn.send({f: r for f, q in fns.items() if data[1] is None or q.calls & data[1] for r in [frames(q, data[0])] if data[0].get(f) != r})
        elif cmd == 'x87':
            W['cls'] = data[0]; conn.send({f: r for f, q in fns.items() if data[1] is None or q.calls & data[1] for r in [x87_class(q, data[0])] if data[0].get(f) != r})
        elif cmd == 'live':
            full, changed, weak, out = data; W['in'] = full; res = {}
            for f, q in fns.items():
                if changed is not None and not (q.calls & changed): continue
                r = live(q, full, W['frames'], out.get(f, 0), weak)[q.first] & ~ESP if q.order else ALLREG
                if full.get(f, 0) != r: res[f] = r
            conn.send(res)
        elif cmd == 'out':                                       # registers callers read after a call beyond eax, edx and esp
            need = collections.Counter(); odd = collections.Counter(); ex = {}
            for f, q in fns.items():
                if not q.call: continue
                lv = live(q, data[0], W['frames'], data[1].get(f, 0), True)
                for k, (kind, t) in q.call.items():
                    a = 0
                    for s in q.succ[k]: a |= lv[s]
                    kp = W['frames'][t][0] if kind == 'C' else KEPT
                    a &= (SCRATCH if kind == 'C' else ECX) | CF | ZF | KEPT & ~kp
                    if a:
                        need[(kind, t if kind == 'C' else 0, a)] += 1; ex[(kind, t if kind == 'C' else 0, a)] = q.order[k]
            conn.send((need, ex, {f: [t for x in q.exits.values() for kd, t in x if kd == 'T'] for f, q in fns.items() if q.exits}))
        elif cmd == 'write':
            W.update(data[0]); st = collections.Counter()
            for f, q in fns.items(): x87_class(q, W['cls'], True)
            for path, header, group in data[1]:
                text = header + ''.join(generate(fns[f], W) + '\n' for f in group)
                if not (os.path.exists(path) and open(path).read() == text):               # an unchanged file needs no compiling
                    with open(path, 'w') as o: o.write(text)
            for q in fns.values(): st['raw x87' if q.depth is None else 'x87' if q.hasx else 'none'] += 1
            conn.send(st)

def run(L, a, pre, jobs):
    """translate, analyse and write every function; returns the function list and the ones with a float result"""
    KNOWN.update(L.x87_known)
    ctx = multiprocessing.get_context('fork')
    while True:
        fns = sorted(L.funcs); files = [fns[k:k + a.per_file] for k in range(0, len(fns), a.per_file)]; jobs = max(1, min(jobs, len(files)))
        parts = [files[k::jobs] for k in range(jobs)]; conns = []; procs = []
        for p in parts:
            here, there = ctx.Pipe(); w = ctx.Process(target=worker, args=(L, there, [f for g in p for f in g]), daemon=True); w.start(); there.close(); conns.append(here); procs.append(w)
        first = [c.recv() for c in conns]; new = set().union(*(r[1] for r in first))
        if not new: break
        for c in conns: c.send(('stop', 0))
        L.funcs |= new; L.discovered += sorted(new)
    for r in first: L.unsup.update(r[2]); L.internal += r[3]; L.unres_jt += r[4]
    def ask(cmd, data):
        for c in conns: c.send((cmd, data))
        return [c.recv() for c in conns]
    def rounds(cmd, state, tighten=None):
        changed = None
        for n in range(200):
            ch = {}
            for r in ask(cmd, (state, changed)): ch.update(r)
            if tighten and n > 20: ch = {f: v for f, new in ch.items() for v in [tighten(state[f], new)] if v != state[f]}     # recursion can go round in circles
            state.update(ch); changed = set(ch)
            if not ch: return n
        raise SystemExit('regabi: %s does not settle: %s' % (cmd, list(ch.items())[:5]))
    safer = lambda old, new: (old[0] & new[0], old[1] if old[1] == new[1] else None, new[2])
    fr = {f: (KEPT, None, 0) for f in fns}; n1 = rounds('frames', fr, safer)
    cls = {f: ('D',) for f in fns}; n2 = rounds('x87', cls)
    def livein(weak, OUT, IN):
        IN = dict(IN); changed = None
        while changed is None or changed:
            ch = {}
            for r in ask('live', (IN, changed, weak, OUT)): ch.update(r)
            IN.update(ch); changed = set(ch)
        return IN
    # What callers read after a call besides its results (OUT) and what a function needs from its caller (IN) depend on
    # each other: a register a function never touches is passed in only so that it can be handed back.
    OUT = {}; WIN = {}; n3 = 0
    while True:
        WIN = livein(True, OUT, WIN); need = collections.Counter(); ex = {}; tails = {}; n3 += 1
        for r in ask('out', (WIN, OUT)): need += r[0]; ex.update(r[1]); tails.update(r[2])
        new = collections.defaultdict(int, OUT)
        for (kind, t, m) in need:
            if kind == 'C': new[t] |= m
        work = list(new)
        while work:
            f = work.pop()
            for t in tails.get(f, ()):
                if new[f] & ~new[t]: new[t] |= new[f]; work.append(t)
        if dict(new) == OUT: break
        OUT = dict(new)
    IN = livein(False, OUT, {})
    names = lambda m: '+'.join([r for r in R if m & BIT[r]] + (['CF'] if m & CF else []) + (['ZF'] if m & ZF else []))
    print('rounds: frames %d, x87 %d, live %d' % (n1, n2, n3))
    print('esp change known: %d; kept registers matched by pops: %d; not kept: %s' % (sum(v[1] is not None for v in fr.values()), sum(v[2] == 1 for v in fr.values()), dict(collections.Counter(names(KEPT & ~v[0]) for v in fr.values() if v[0] != KEPT))))
    print('x87:', dict(collections.Counter(v[0] if v[0] != 'R' else 'R%s/%s' % v[1:] for v in cls.values())))
    print('live-in:', {r: sum(bool(v & BIT[r]) for v in IN.values()) for r in R}, 'flags in:', ' '.join('%08x' % f for f, v in sorted(IN.items()) if v & (CF | ZF))[:900]); print('eax in:', ' '.join('%08x' % f for f, v in sorted(IN.items()) if v & EAX)[:1500])
    for (kind, t, m), n in sorted(need.items(), key=lambda x: -x[1])[:60]: print('  read after call: %s %08x %-14s %5d sites, e.g. %08x' % (kind, t, names(m), n, ex[(kind, t, m)])) if m & ~(EAX | EDX) else None
    W = {'in': IN, 'out': dict(OUT), 'cls': cls, 'frames': fr, 'icall_eax': False}
    if os.environ.get('REGABI_DUMP') and not pre: pickle.dump((IN, OUT, fr, cls), open(os.environ['REGABI_DUMP'], 'wb'))    # for tests
    header = '#include "' + pre + 'funcs.h"\n#pragma clang diagnostic ignored "-Wunused-label"\n#pragma clang diagnostic ignored "-Wunused-variable"\n\n'
    if not os.environ.get('REGABI_DRY'):
        for c, k in zip(conns, range(jobs)): c.send(('write', (W, [(os.path.join(a.outdir, pre + 'lift_%03d.c' % n), header, files[n]) for n in range(k, len(files), jobs)])))
        st = collections.Counter()
        for c in conns: st.update(c.recv())
        print('functions by x87 use:', dict(st))
    for c in conns: c.send(('stop', 0))
    for p in procs: p.join()
    return fns, {f for f in fns if cls[f][0] == '1'}
