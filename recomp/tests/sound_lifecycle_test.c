/* Sound buffers: the sample memory of a released buffer is given back (a game plays tens of thousands of sounds in a
 * session), duplicates share it until the last one goes, and running out of memory is an error result, not a crash. */
#include "../runtime/win32/dsound.c"
#include <assert.h>
#include <sys/mman.h>
uint8_t *G_MEM; int w32_protect_memory;
void w32_audio_out(const float *p,uint32_t n,int rate,int source){(void)p;(void)n;(void)rate;(void)source;}
DsAudio *ds_audio_open(int rate,int channels,int bits,int floating,DsAudioRender r,void *user){(void)rate;(void)channels;(void)bits;(void)floating;(void)r;(void)user;return 0;}
enum { STACK=0x20000, DESC=0x21000, WFX=0x21100, OUT=0x21200 };
static uint32_t call(void (*f)(Ctx *),int n,const uint32_t *a) {
 Ctx c;memset(&c,0,sizeof c);c.esp=STACK;for(int i=0;i<n;i++)rt_w32(G_MEM,STACK+4+4*i,a[i]);f(&c);assert(c.esp==STACK+4+4u*n);return c.eax;
}
static uint32_t create(uint32_t bytes,uint32_t *hr) {
 rt_w32(G_MEM,DESC,36);rt_w32(G_MEM,DESC+4,0xe0);rt_w32(G_MEM,DESC+8,bytes);rt_w32(G_MEM,DESC+16,WFX);rt_w32(G_MEM,OUT,0);
 *hr=call(d_CreateSoundBuffer,4,(uint32_t[]){0,DESC,OUT,0});return rt_r32(G_MEM,OUT);
}
static uint32_t release(uint32_t o){return call(b_Release,1,(uint32_t[]){o});}
static _Atomic int stop;
static void *mixer(void *u){float s[1024];while(!stop)render(0,s,512);return u;}
int main(void) {
 G_MEM=mmap(0,1ull<<32,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON|MAP_NORESERVE,-1,0);assert(G_MEM!=MAP_FAILED);
 vm_register(0x10000,0x20000,0x20000);w32_process_heap=heap_create(0,0);
 rt_w16(G_MEM,WFX,1);rt_w16(G_MEM,WFX+2,2);rt_w32(G_MEM,WFX+4,44100);rt_w32(G_MEM,WFX+8,176400);rt_w16(G_MEM,WFX+12,4);rt_w16(G_MEM,WFX+14,16);
 uint32_t hr,used0,used,gap;pthread_t t;
 /* 40,000 sounds of 100-900 KB (about 20 GB in all), with the mixer running */
 pthread_create(&t,0,mixer,0);
 for(int i=0;i<40000;i++) {
  uint32_t o=create(100000+(i*7919)%800000,&hr);assert(hr==DS_OK&&o);
  Buf *b=B(o);assert(b);b->looping=1;b->playing=1;assert(!release(o));
  if(i==1000)vm_usage(&used0,&gap);
 }
 vm_usage(&used,&gap);assert(used<=used0+(8u<<20));
 stop=1;pthread_join(t,0);
 /* a duplicate keeps the data alive after its original is gone, and the last release frees it */
 uint32_t a=create(4096,&hr);uint32_t mem=B(a)->mem;assert(!call(d_DuplicateSoundBuffer,3,(uint32_t[]){0,a,OUT}));uint32_t d=rt_r32(G_MEM,OUT);
 assert(B(d)->mem==mem);assert(!release(a));assert(heap_size(w32_process_heap,mem)==4096);assert(!release(d));assert(heap_size(w32_process_heap,mem)!=4096);
 /* a size that is not whole samples (Fallout 3 pads its effects by a fifth of their length): the game may lock and fill
  * every byte it asked for, without touching the heap block after it. 243859 is the .44 Magnum's shot */
 for(int ch=1;ch<=2;ch++)for(uint32_t n=243840;n<243872;n++) {
  rt_w16(G_MEM,WFX+2,ch);rt_w16(G_MEM,WFX+12,2*ch);uint32_t s=create(n,&hr);assert(hr==DS_OK&&s);
  uint32_t next=heap_alloc(w32_process_heap,0,64);memset(G_MEM+next,0x5a,64);
  assert(!call(b_Lock,8,(uint32_t[]){s,0,n,OUT,OUT+4,0,0,0})&&rt_r32(G_MEM,OUT+4)==n);
  assert(!call(b_Lock,8,(uint32_t[]){s,0,0,OUT,OUT+4,OUT+8,OUT+12,DSBLOCK_ENTIREBUFFER})&&rt_r32(G_MEM,OUT+4)>=n&&!rt_r32(G_MEM,OUT+12));
  memset(G_MEM+rt_r32(G_MEM,OUT),0xff,n);
  assert(heap_size(w32_process_heap,next)==64&&G_MEM[next]==0x5a);assert(heap_free(w32_process_heap,next)&&!release(s));
 }
 rt_w16(G_MEM,WFX+2,2);rt_w16(G_MEM,WFX+12,4);
 /* no room: an error, and the slot is usable again */
 uint32_t big[64];int n=0;while(n<64&&(big[n]=create(256u<<20,&hr))&&hr==DS_OK)n++;
 assert(n>4&&n<64&&hr==DSERR_OUTOFMEMORY);while(n--)release(big[n]);assert(create(256u<<20,&hr)&&hr==DS_OK);
 printf("sound buffers: memory reclaimed over 40000 sounds (%u MB in use), duplicates, uneven sizes and exhaustion passed\n",used>>20);
}
