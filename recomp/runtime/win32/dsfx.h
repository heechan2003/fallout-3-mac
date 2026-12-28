/* Two of DirectSound 8's standard effects, for dsound.c: ParamEq and Distortion. Fallout 3 puts both on a voice heard
 * through a speaker (intercoms, some radio messages): a deep cut around 80 Hz, then a distortion centred on 3.5 kHz.
 *
 * ParamEq is one peaking filter. Distortion, as its documentation describes its settings: a low-pass filter before it,
 * harmonics added within a band (centre and width), and a gain on the result. Microsoft does not document the curve or
 * the levels inside; here the band's harmonics come from a soft clipper, and LEVEL is set by measurement: the game turns
 * these voices down by 11.5 dB (fFilterdBAttenuation), so with its settings the effect makes the voice of Rivet City's
 * intercom 11.5 dB louder, and it is heard about as loud as without either. Filters: the second-order sections of
 * R. Bristow-Johnson's Audio EQ Cookbook. They run at the output rate, after resampling. */
#ifndef DSFX_H
#define DSFX_H
#include <math.h>
#include <string.h>
enum { FX_EQ = 1, FX_DIST = 2 };
typedef struct { float b0, b1, b2, a1, a2, z[2][2]; } FxSection;
typedef struct {
    int on;                                                /* FX_EQ | FX_DIST */
    float eq[3];                                           /* DSFXParamEq: centre (Hz), bandwidth (semitones), gain (dB) */
    float dist[5];                                         /* DSFXDistortion: gain (dB), edge (%), band centre, band width, low-pass (Hz) */
    FxSection peak, low, band; float drive, level;
} Fx;
static float fx_clamp(float v, float lo, float hi) { return !(v > lo) ? lo : v > hi ? hi : v; }      /* not a number: lo */
static void fx_section(FxSection *s, double b0, double b1, double b2, double a0, double a1, double a2)
{
    s->b0 = (float)(b0 / a0); s->b1 = (float)(b1 / a0); s->b2 = (float)(b2 / a0); s->a1 = (float)(a1 / a0); s->a2 = (float)(a2 / a0);
}
static inline float fx_run(FxSection *s, int ch, float x)
{
    float y = s->b0 * x + s->z[ch][0];
    s->z[ch][0] = s->b1 * x - s->a1 * y + s->z[ch][1]; s->z[ch][1] = s->b2 * x - s->a2 * y;
    return y;
}
static void fx_update(Fx *f, double rate)                  /* the parameters changed: new coefficients, the filters' state stays */
{
    double w = 2 * M_PI * fx_clamp(f->eq[0], 20, (float)(rate * 0.45)) / rate, a = pow(10, fx_clamp(f->eq[2], -15, 15) / 40);
    double al = sin(w) * sinh(log(2) / 2 * fx_clamp(f->eq[1], 1, 36) / 12 * w / sin(w));
    fx_section(&f->peak, 1 + al * a, -2 * cos(w), 1 - al * a, 1 + al / a, -2 * cos(w), 1 - al / a);
    w = 2 * M_PI * fx_clamp(f->dist[4], 100, (float)(rate * 0.45)) / rate; al = sin(w) * M_SQRT1_2;
    fx_section(&f->low, (1 - cos(w)) / 2, 1 - cos(w), (1 - cos(w)) / 2, 1 + al, -2 * cos(w), 1 - al);
    double fc = fx_clamp(f->dist[2], 100, 8000);
    w = 2 * M_PI * fc / rate; al = sin(w) * fx_clamp(f->dist[3], 100, 8000) / (2 * fc);
    fx_section(&f->band, al, 0, -al, 1 + al, -2 * cos(w), 1 - al);
    const float DRIVE = 6, LEVEL = 6.9f;
    f->drive = DRIVE * (1 + fx_clamp(f->dist[1], 0, 100) / 10); f->level = LEVEL * powf(10, fx_clamp(f->dist[0], -60, 0) / 20);
}
static void fx_reset(Fx *f, int on, double rate)           /* SetFX: DirectSound's default parameters */
{
    static const float eq[3] = {8000, 12, 0}, dist[5] = {-18, 15, 2400, 2400, 8000};
    memset(f, 0, sizeof *f); f->on = on; memcpy(f->eq, eq, sizeof eq); memcpy(f->dist, dist, sizeof dist); fx_update(f, rate);
}
static inline float fx_apply(Fx *f, int ch, float x)
{
    if (f->on & FX_EQ) x = fx_run(&f->peak, ch, x);
    if (f->on & FX_DIST) {
        x = fx_run(&f->low, ch, x);
        float d = x * f->drive; d /= 1 + fabsf(d);         /* soft clipping: never beyond 1 */
        x = (x + fx_run(&f->band, ch, d)) * f->level;
    }
    return x;
}
#endif
