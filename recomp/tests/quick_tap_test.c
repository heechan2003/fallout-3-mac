/* A key or button pressed and released between two reads of the DirectInput state is seen as down once, and only once. */
#include "../runtime/win32/dinput8.c"
#include <assert.h>
#include <sys/mman.h>
uint8_t *G_MEM; int w32_protect_memory;
uint32_t w32_thunk_register(const char *n, void (*f)(Ctx *)) { (void)n; (void)f; return 0; }
enum { STACK=0x20000, OBJ=0x21000, OUT=0x22000 };
static uint32_t call(void (*f)(Ctx *),int n,const uint32_t *a) {
 Ctx c;memset(&c,0,sizeof c);c.esp=STACK;for(int i=0;i<n;i++)rt_w32(G_MEM,STACK+4+4*i,a[i]);f(&c);assert(c.esp==STACK+4+4u*n);return c.eax;
}
static int down(Dev *d,uint32_t size,uint32_t at) {
 memcpy(G_MEM+OBJ+4,&d,sizeof d);memset(G_MEM+OUT,0xee,300);assert(!call(d_GetDeviceState,3,(uint32_t[]){OBJ,size,OUT}));
 assert(G_MEM[OUT+size]==0xee);return G_MEM[OUT+at]==0x80;
}
int main(void) {
 G_MEM=mmap(0,1ull<<32,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON|MAP_NORESERVE,-1,0);assert(G_MEM!=MAP_FAILED);
 static Dev k={.acquired=1},m={.acquired=1,.mouse=1};kbd=&k;mouse=&m;
 w32_di_key(47,1);w32_di_key(47,0);assert(down(&k,256,47));assert(!down(&k,256,47));               /* a tap between reads */
 w32_di_key(47,1);assert(down(&k,256,47)&&down(&k,256,47));w32_di_key(47,0);assert(!down(&k,256,47)); /* held, then up at once */
 w32_di_mouse_button(0,1);w32_di_mouse_button(0,0);assert(!down(&k,256,0));assert(down(&m,20,12));assert(!down(&m,20,12));
 w32_di_mouse_button(1,1);assert(down(&m,16,13)&&down(&m,16,13));w32_di_mouse_button(1,0);assert(!down(&m,16,13));
 w32_di_key(28,1);w32_di_mouse_button(0,1);w32_di_release_all();assert(!down(&k,256,28)&&!down(&m,20,12));  /* another app in front */
 k.acquired=0;w32_di_key(28,1);w32_di_key(28,0);memcpy(G_MEM+OBJ+4,&(Dev*){&k},sizeof(Dev*));call(d_Acquire,1,(uint32_t[]){OBJ});assert(!down(&k,256,28));
 puts("quick taps: seen once, held keys unchanged");
}
