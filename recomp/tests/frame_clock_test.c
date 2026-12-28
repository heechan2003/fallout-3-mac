/* Fallout 3's frame timer and what goes by the frame: real lengths for every timer, one physics step a frame at 60 fps and
 * above with no time lost, the game's own step below that, and the pull on a carried object. */
#define FO3_EDITION
#include "../runtime/win32/fo3_fixes.c"
#include <assert.h>
#include <math.h>
#include <sys/mman.h>
uint8_t *G_MEM; int w32_deterministic;
GuestFn rt_lookup(uint32_t a){(void)a;return 0;} int rt_replace(uint32_t a,GuestFn f){(void)a;(void)f;return 0;}
enum { STACK=0x20000, HUD=0x30000 };
static void wf(uint32_t a,float v){memcpy(G_MEM+a,&v,4);}
static int update(uint32_t t){Ctx c;memset(&c,0,sizeof c);c.ecx=t;c.esp=STACK;rt_w32(G_MEM,STACK+4,5000);int r=fo3_timer_update(&c);assert(c.esp==(r?STACK+8:STACK));return r;}
/* the game's SetDeltaTime (0x8d3c10): how many steps, and the time simulated */
static int steps(double dt,double *done){
 float left=rt_rf32(G_MEM,HAVOK_LEFT),max=rt_rf32(G_MEM,HAVOK_STEP)*rt_rf32(G_MEM,TIME_SCALE);float all=left+(float)dt;int n=(int)(all/max);if(n>3)n=3;
 if(!n){if(all<max*.5f){wf(HAVOK_LEFT,all);return 0;}wf(HAVOK_LEFT,0);*done+=all;return 1;}
 wf(HAVOK_LEFT,all-n*max);*done+=n*max;return n;
}
int main(void) {
 G_MEM=mmap(0,1ull<<32,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON|MAP_NORESERVE,-1,0);assert(G_MEM!=MAP_FAILED);
 wf(TIME_SCALE,1);wf(CARRY_PULL,2);
 /* two timers, each with its own frames; first calls, timers that are off and fixed steps are the original's */
 uint32_t both[2]={GAME_TIMER,HUD};for(int i=0;i<2;i++)assert(!update(both[i]));
 usleep(4000);assert(update(GAME_TIMER));float a=rt_rf32(G_MEM,GAME_TIMER+0xc);assert(a>=.004f&&a<.05f);
 usleep(3000);assert(update(HUD));float b=rt_rf32(G_MEM,HUD+0xc);assert(b>=.007f&&b>a*.9f&&b<.1f);
 G_MEM[HUD]=1;assert(!update(HUD));G_MEM[HUD]=0;wf(HUD+4,33);assert(!update(HUD));
 /* frame rates with uneven frames, real time and slow motion */
 double fps[]={60,75,90,120,144,240};
 for(int slow=0;slow<2;slow++)for(int f=0;f<6;f++){
  double scale=slow?.3:1,real=0,done=0;wf(TIME_SCALE,(float)scale);wf(HAVOK_LEFT,0);
  for(int i=0;i<2000;i++){double s=(1+.05*sin(i*1.7))/fps[f];frame_steps(s);assert(steps((float)s*(float)scale,&done)==1);real+=s*scale;
   assert(fabs(rt_rf32(G_MEM,CARRY_PULL)-2*fmin(1,s*60))<1e-5);}
  assert(fabs(real-done)<1e-3*real);
 }
 wf(TIME_SCALE,1);
 /* slow frames: the game's 1/60 and pull, no time lost down to 20 fps; then back to one step a frame */
 double real=0,done=0;int n=0;wf(HAVOK_LEFT,0);for(int i=0;i<300;i++){frame_steps(1/25.);n+=steps(1/25.,&done);real+=1/25.;assert(rt_rf32(G_MEM,HAVOK_STEP)==1/60.f&&rt_rf32(G_MEM,CARRY_PULL)==2);}
 assert(fabs(real-done)<.04&&n>=715&&n<=721);
 for(int i=0;i<10;i++){frame_steps(1/120.);n=steps(1/120.,&done);assert(i<3||n==1);}
 wf(CARRY_PULL,3);frame_steps(1/120.);assert(fabsf(rt_rf32(G_MEM,CARRY_PULL)-1.5f)<1e-5);frame_steps(1/30.);assert(rt_rf32(G_MEM,CARRY_PULL)==3);   /* changed in the console */
 puts("frame clock: lengths, one physics step a frame, slow motion, slow frames and the carried object passed");
}
