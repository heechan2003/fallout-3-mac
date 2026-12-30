/* Fixes for faults in Fallout 3 1.7.0.3's own code, by replacing a function in the dispatch table (rt_replace: it only
 * sees indirect calls, so each function here is one the game reaches through a vtable alone).
 *
 * Crash while quitting: WinMain shuts the audio system down (0x6eee8c), which deletes every sound, while the loader
 * threads still run. An AudioLoadTask in their queue keeps a plain pointer to its sound, so a thread that takes one up
 * after that (Run), or the queue's own clean-up (Cancel), uses freed memory. Here the shutdown first waits for the
 * loads already running, and from then on Run and Cancel do nothing. If the audio system is started again, so are they.
 * Development: W32_AUDIOQUIT=0 keeps the original; W32_AUDIOLOAD_DELAY=<ms> before each load makes the crash likely.
 *
 * Crash when the VATS target's model is unloaded while VATS shows it (travelling by console with VATS open): the
 * target's drawing (0x69ff10) leaves out dead targets, but its test for a loaded model (vtable +0x100) is always true,
 * and IsolateBodyPart (0x69ecb0) then reads through a null Get3D(). For that one call of IsDead, a target without a
 * model counts as dead, so it is not drawn.
 *
 * Two more are points in the recompiled code itself (tools/lift.py FO3_HOOKS, FO3_OVERRIDES): the start menu without its
 * Downloads entry, and the game clock with what depends on it. */
#include "w32.h"
#include "edition.h"
#ifdef FO3_EDITION
#include <unistd.h>
#include <time.h>
#define AUDIO_INIT     0x00bd7dd0u                         /* the audio system's vtable (0xea8998), slot 1 */
#define AUDIO_SHUTDOWN 0x00bd7d20u                         /* slot 2; no arguments */
#define LOAD_RUN       0x00bd6fd0u                         /* AudioLoadTask's vtable (0xea8564), slot 1; no arguments */
#define LOAD_CANCEL    0x00bd1150u                         /* slot 3; two arguments, removed by the function */
#ifdef RT_REGARGS                                          /* a function here, as one the dispatch table can hold */
#define FIX(fn) static RT_CC RV fn##_regs(Ctx *c, RT_REGS_) \
    { c->ecx = ecx; c->edx = edx; c->ebx = ebx; c->esp = (uint32_t)esp; c->ebp = (uint32_t)ebp_; c->esi = esi; c->edi = edi; fn(c); return rt_ret(c); }
#define FN(fn) fn##_regs
#else
#define FIX(fn)
#define FN(fn) fn
#endif
static GuestFn init0, shutdown0, run0, cancel0;
static int closed, running;                                /* both sequentially consistent: a load sees closed, or the shutdown sees the load */
static int load_delay;

static void audio_init(Ctx *c) { __atomic_store_n(&closed, 0, __ATOMIC_SEQ_CST); rt_enter(c, init0); }
static void audio_shutdown(Ctx *c)
{
    __atomic_store_n(&closed, 1, __ATOMIC_SEQ_CST);
    int ms = 0; while (__atomic_load_n(&running, __ATOMIC_SEQ_CST) > 0 && ms < 3000) { usleep(1000); ms++; }
    if (ms) fprintf(stderr, "w32: audio shutdown waited %d ms for sounds being loaded\n", ms);
    rt_enter(c, shutdown0);
}
static void load_run(Ctx *c)
{
    if (load_delay) usleep((useconds_t)load_delay * 1000);
    __atomic_add_fetch(&running, 1, __ATOMIC_SEQ_CST);
    if (!__atomic_load_n(&closed, __ATOMIC_SEQ_CST)) rt_enter(c, run0);
    else { static int n; if (!__atomic_fetch_add(&n, 1, __ATOMIC_RELAXED)) fprintf(stderr, "w32: sound load skipped, the game is quitting\n"); c->esp += 4; }
    __atomic_sub_fetch(&running, 1, __ATOMIC_SEQ_CST);
}
static void load_cancel(Ctx *c) { if (__atomic_load_n(&closed, __ATOMIC_SEQ_CST)) c->esp += 12; else rt_enter(c, cancel0); }
#define IS_DEAD        0x0070c940u                         /* every actor's vtable +0x22c; one argument, removed by the function */
#define DRAW_IS_DEAD   0x0069ff48u                         /* the return address of the VATS target drawing's call */
static GuestFn dead0;
static int has_model(Ctx *c, uint32_t actor)               /* actor->Get3D() (vtable +0x1d0) != 0; the caller's registers are kept */
{
    GuestFn get = rt_lookup(rt_r32(G_MEM, rt_r32(G_MEM, actor) + 0x1d0)); if (!get) return 1;
    Ctx saved = *c; c->ecx = actor; c->esp -= 4; rt_w32(G_MEM, c->esp, DRAW_IS_DEAD); rt_enter(c, get);
    int r = c->eax != 0; *c = saved; return r;
}
static void is_dead(Ctx *c)
{
    if (rt_r32(G_MEM, c->esp) == DRAW_IS_DEAD && !has_model(c, c->ecx)) {
        static int n; if (!n++) fprintf(stderr, "w32: VATS target without a model, not drawn\n");
        c->eax = 1; c->esp += 8; return;
    }
    rt_enter(c, dead0);
}
/* The start menu's entries are { vtable, text, callback, flags }; the flags say which menu lists the entry (1 pause, 2 main,
 * 4 the second list). Downloads belonged to Games for Windows Live, which is gone: no flags, so no menu lists it. */
void fo3_hide_downloads(Ctx *c) { rt_w32(G_MEM, c->eax + 12, 0); }

/* BSTimer::Update (thiscall; the time in ms) sets how long the last frame was. The original counts whole milliseconds and
 * never less than 10 (it sleeps the rest), so above 100 fps the game ran too fast. Here it is the real length, still at
 * most 166 ms. The game's own timer, the HUD's and the 3D menu items' all come here; a timer that is off or runs in fixed
 * steps, and a timer's first call, keep the original. W32_TIMER=0: the original for all, and none of the below.
 * The timer: +0 off, +4 fixed step, +0xc the frame's length in game seconds, +0x10 the time now, +0x14 the start,
 * +0x19 no time has passed. */
#define GAME_TIMER 0x01090ba0u
#define TIME_SCALE 0x00f7544cu                             /* slow motion: game seconds in a real one */
#define HAVOK_STEP 0x010f2be8u                             /* fMaxTime:HAVOK, real seconds */
#define HAVOK_LEFT 0x010f2a70u                             /* time not simulated yet, game seconds */
#define CARRY_PULL 0x00f621b4u                             /* fZKeyComplexHelperScale */
/* Two things that go by the frame, for the frame of s seconds that begins.
 * Physics: the game simulates (time left + this frame) in whole steps of fMaxTime, at most three, and keeps the rest for
 * later, so a fixed step gives some frames two steps and some none. Up to a tenth over 1/60 s the step is all there is to
 * simulate: one step every frame and nothing left. Slower than that, the game's own 1/60.
 * A carried object is pulled towards the hand by a fixed amount each frame, made for 60 fps: less when frames are shorter. */
static void frame_steps(double s)
{
    float scale = rt_rf32(G_MEM, TIME_SCALE), left = rt_rf32(G_MEM, HAVOK_LEFT), step = 1 / 60.0f;
    double all = s + (scale > 0.001f && left > 0 ? left / scale : 0);
    if (all <= 1.1 / 60) step = (float)all;
    memcpy(G_MEM + HAVOK_STEP, &step, 4);
    static float base, set; float v = rt_rf32(G_MEM, CARRY_PULL);
    if (v != set) base = v;                                /* the game's own value: at the start, or set since */
    set = base * (s < 1 / 60.0 ? (float)(s * 60) : 1); memcpy(G_MEM + CARRY_PULL, &set, 4);
}
int fo3_timer_update(Ctx *c)
{
    static int off = -1; if (off < 0) { const char *e = getenv("W32_TIMER"); off = e && !strcmp(e, "0"); }
    uint32_t t = c->ecx;
    if (off || w32_deterministic || G_MEM[t] || rt_rf32(G_MEM, t + 4) != 0) return 0;
    static struct { uint32_t timer; uint64_t last; } seen[16];   /* a timer belongs to one thread; its slot is claimed atomically */
    uint64_t *last = 0;
    for (int k = 0; k < 16 && !last; k++) {
        uint32_t who = 0;
        if (__atomic_compare_exchange_n(&seen[k].timer, &who, t, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST) || who == t) last = &seen[k].last;
    }
    if (!last) return 0;
    uint64_t now = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    if (!*last) { *last = now; return 0; }
    if (now - *last < 1000000) { usleep((useconds_t)((1000000 - (now - *last)) / 1000 + 1)); now = clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
    double s = (double)(now - *last) * 1e-9; *last = now; if (s > 0.166) s = 0.166;
    float len = (float)s * rt_rf32(G_MEM, TIME_SCALE); memcpy(G_MEM + t + 0xc, &len, 4);
    rt_w32(G_MEM, t + 0x10, rt_r32(G_MEM, c->esp + 4) - rt_r32(G_MEM, t + 0x14)); G_MEM[t + 0x19] = 0;
    if (t == GAME_TIMER) frame_steps(s);
    c->esp += 8; return 1;                                 /* its one argument is removed by the function */
}
static void load_run_original(Ctx *c) { usleep((useconds_t)load_delay * 1000); rt_enter(c, run0); }

FIX(is_dead) FIX(audio_init) FIX(audio_shutdown) FIX(load_run) FIX(load_cancel) FIX(load_run_original)
void fo3_fixes(void)                                       /* before the game's first instruction */
{
    if (!(dead0 = rt_lookup(IS_DEAD)) || !rt_replace(IS_DEAD, FN(is_dead))) fprintf(stderr, "w32: the VATS target fix is not active\n");
    const char *off = getenv("W32_AUDIOQUIT"), *dl = getenv("W32_AUDIOLOAD_DELAY"); load_delay = dl ? atoi(dl) : 0;
    if (off && !strcmp(off, "0")) { if (load_delay && (run0 = rt_lookup(LOAD_RUN))) rt_replace(LOAD_RUN, FN(load_run_original)); return; }
    if (!(init0 = rt_lookup(AUDIO_INIT)) || !(shutdown0 = rt_lookup(AUDIO_SHUTDOWN)) || !(run0 = rt_lookup(LOAD_RUN)) || !(cancel0 = rt_lookup(LOAD_CANCEL)) ||
        !rt_replace(AUDIO_INIT, FN(audio_init)) || !rt_replace(AUDIO_SHUTDOWN, FN(audio_shutdown)) || !rt_replace(LOAD_RUN, FN(load_run)) || !rt_replace(LOAD_CANCEL, FN(load_cancel)))
        fprintf(stderr, "w32: the audio shutdown fix is not active\n");
}
#endif
