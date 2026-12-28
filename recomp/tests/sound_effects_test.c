/* DirectSound effects: set up as Fallout 3 does it for a voice through a speaker (its GUIDs, interfaces and parameters),
 * then what they do to the sound. */
#include "../runtime/win32/dsound.c"
#include <assert.h>
#include <sys/mman.h>
uint8_t *G_MEM; int w32_protect_memory;
void w32_audio_out(const float *p,uint32_t n,int rate,int source){(void)p;(void)n;(void)rate;(void)source;}
DsAudio *ds_audio_open(int rate,int channels,int bits,int floating,DsAudioRender r,void *user){(void)rate;(void)channels;(void)bits;(void)floating;(void)r;(void)user;return 0;}
enum { STACK=0x20000, DESC=0x21000, WFX=0x21100, OUT=0x21200, FXD=0x21300, PAR=0x21400, FRAMES=22050 };
static uint32_t call(void (*f)(Ctx *),int n,const uint32_t *a) {
 Ctx c;memset(&c,0,sizeof c);c.esp=STACK;for(int i=0;i<n;i++)rt_w32(G_MEM,STACK+4+4*i,a[i]);f(&c);assert(c.esp==STACK+4+4u*n);return c.eax;
}
static void params(const float *p,int n){memcpy(G_MEM+PAR,p,4u*n);}
/* the loudness (RMS) of the second half of what is played */
static double level(Buf *b,float *out) {
 b->play=0;b->frac=0;b->playing=1;render(0,out,FRAMES);double s=0;
 for(int i=FRAMES/2;i<FRAMES;i++){assert(isfinite(out[2*i])&&fabsf(out[2*i])<8);s+=out[2*i]*out[2*i];}
 return sqrt(s/(FRAMES/2));
}
static void tone(Buf *b,double hz,double amp){for(int i=0;i<FRAMES;i++)rt_w16(G_MEM,b->mem+2*i,(uint16_t)(int16_t)(32767*amp*sin(2*M_PI*hz*i/44100)));}
int main(void) {
 static float out[2*FRAMES],dry[2*FRAMES];
 G_MEM=mmap(0,1ull<<32,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON|MAP_NORESERVE,-1,0);assert(G_MEM!=MAP_FAILED);
 vm_register(0x10000,0x20000,0x20000);w32_process_heap=heap_create(0,0);
 rt_w16(G_MEM,WFX,1);rt_w16(G_MEM,WFX+2,1);rt_w32(G_MEM,WFX+4,44100);rt_w32(G_MEM,WFX+8,88200);rt_w16(G_MEM,WFX+12,2);rt_w16(G_MEM,WFX+14,16);
 rt_w32(G_MEM,DESC,36);rt_w32(G_MEM,DESC+4,0x2e0);rt_w32(G_MEM,DESC+8,2*FRAMES);rt_w32(G_MEM,DESC+16,WFX);
 assert(!call(d_CreateSoundBuffer,4,(uint32_t[]){0,DESC,OUT,0}));uint32_t o=rt_r32(G_MEM,OUT);Buf *b=B(o);assert(b);
 for(uint32_t k=0;k<=32;k+=8)assert(B(o+k)==b);assert(!B(o+4)&&!B(o+40));
 tone(b,300,.2);double plain=level(b,dry);
 /* two effects, as the game lists them */
 static const uint32_t eqg[4]={0x120ced89,0x41733bf4,0xb43c32a1,0x3132cf06},dig[4]={0xef114c90,0x484ecd1d,0xcf09e596,0x212a91af};
 rt_w32(G_MEM,FXD,32);memcpy(G_MEM+FXD+8,eqg,16);rt_w32(G_MEM,FXD+32,32);memcpy(G_MEM+FXD+40,dig,16);
 assert(!call(b_SetFX,4,(uint32_t[]){o,2,FXD,OUT})&&rt_r32(G_MEM,OUT)==2&&rt_r32(G_MEM,OUT+4)==2&&b->fx.on==3);
 assert(!call(b_GetObjectInPath,5,(uint32_t[]){o,FXD+8,0,0,OUT}));uint32_t eq=rt_r32(G_MEM,OUT);assert(eq==o+24);
 assert(!call(b_GetObjectInPath,5,(uint32_t[]){o,FXD+40,0,0,OUT}));uint32_t di=rt_r32(G_MEM,OUT);assert(di==o+32);
 params((float[]){80,36,-15},3);assert(!call(e_SetAllParameters,2,(uint32_t[]){eq,PAR}));
 params((float[]){-7.5f,6,3533,1135,8000},5);assert(!call(o_SetAllParameters,2,(uint32_t[]){di,PAR}));
 assert(!call(o_GetAllParameters,2,(uint32_t[]){di,OUT})&&!memcmp(G_MEM+OUT,G_MEM+PAR,20));
 /* a speaker: bass is cut much more than the middle of the voice, silence stays silent, a loud sound stays bounded */
 double v[4],hz[4]={80,300,1000,3500};
 for(int i=0;i<4;i++){tone(b,hz[i],.2);v[i]=20*log10(level(b,out)/plain);}
 printf("sound effects: 80 Hz %+.1f, 300 Hz %+.1f, 1 kHz %+.1f, 3.5 kHz %+.1f dB\n",v[0],v[1],v[2],v[3]);
 assert(v[0]<v[2]-8&&v[2]<v[3]);
 memset(G_MEM+b->mem,0,2*FRAMES);call(b_SetFX,4,(uint32_t[]){o,2,FXD,0});assert(level(b,out)==0);
 tone(b,3500,1);level(b,out);
 /* parameters that are not numbers do no harm; no effects: the sound exactly as before */
 params((float[]){NAN,INFINITY,-INFINITY,0,NAN},5);call(o_SetAllParameters,2,(uint32_t[]){di,PAR});call(e_SetAllParameters,2,(uint32_t[]){eq,PAR});level(b,out);
 assert(!call(b_SetFX,4,(uint32_t[]){o,0,0,0})&&!b->fx.on);tone(b,300,.2);level(b,out);assert(!memcmp(out,dry,sizeof out));
 puts("sound effects: set up, applied, bounded and removed");
}
