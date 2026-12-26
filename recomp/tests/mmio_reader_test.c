/* mmioOpenA with the caller's own I/O procedure (MMIOINFO.pIOProc), as Fallout 3 opens every sound effect: the data comes
 * from the procedure, never from a file of that name; a refused open is an error; handles and memory are given back. */
#include "../runtime/win32/fallout_imports.c"
#include <assert.h>
#include <sys/mman.h>
uint8_t *G_MEM; int w32_protect_memory;
enum { STACK=0x20000, INFO=0x21000, NAME=0x21100, RIFF=0x21200, CK=0x21300, OUT=0x21400, PROC=0x500000 };
static uint8_t file[700001]; static uint32_t file_size, at; static int opens, closes, refuse, disk;
int w32_host_path(const char *g,char *h,size_t n,int w){(void)g;(void)h;(void)n;(void)w;disk++;return -1;}
uint32_t w32_callback(Ctx *c,uint32_t fn,int n,const uint32_t *a) {
 (void)c;assert(fn==PROC&&n==4&&a[0]!=INFO);
 switch(a[1]) {
 case 3: assert(a[2]==NAME);if(refuse)return 257;opens++;at=0;rt_w32(G_MEM,a[0]+48,0x1234);return 0;
 case 0: {assert(rt_r32(G_MEM,a[0]+48)==0x1234);uint32_t k=a[3]<file_size-at?a[3]:file_size-at;memcpy(G_MEM+a[2],file+at,k);at+=k;return k;}
 case 4: closes++;return 0; }
 assert(0);return 0;
}
static uint32_t call(void (*f)(Ctx *),int n,const uint32_t *a) {
 Ctx c;memset(&c,0,sizeof c);c.esp=STACK;for(int i=0;i<n;i++)rt_w32(G_MEM,STACK+4+4*i,a[i]);f(&c);assert(c.esp==STACK+4+4u*n);return c.eax;
}
static uint32_t open_(void){memset(G_MEM+INFO,0,72);rt_w32(G_MEM,INFO+4,0x20564157);rt_w32(G_MEM,INFO+8,PROC);return call(imp_winmm_mmioOpenA,3,(uint32_t[]){NAME,INFO,0x10000});}
static void put32(uint32_t o,uint32_t v){memcpy(file+o,&v,4);}
int main(void) {
 G_MEM=mmap(0,1ull<<32,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON|MAP_NORESERVE,-1,0);assert(G_MEM!=MAP_FAILED);
 vm_register(0x10000,0x20000,0x20000);w32_process_heap=heap_create(0,0);strcpy((char *)G_MEM+NAME,"data\\sound\\fx\\a.wav");
 uint32_t used0=0,used,gap;
 /* sizes either side of the read step, 3,000 opens: more than there are handles, and about 700 MB */
 static const uint32_t sizes[]={44,262143,262144,262145,524288,700000};
 for(int i=0;i<3000;i++) {
  uint32_t n=file_size=sizes[i%6],data=n-44;for(uint32_t k=44;k<n;k++)file[k]=(uint8_t)(k*31+i);
  put32(0,FOURCC_RIFF);put32(4,n-8);memcpy(file+8,"WAVEfmt ",8);put32(16,16);put32(20,0x10001);memcpy(file+36,"data",4);put32(40,data);
  uint32_t h=open_();assert(h&&opens==i+1&&closes==i+1&&!rt_r32(G_MEM,INFO+12));
  assert(!call(imp_winmm_mmioDescend,4,(uint32_t[]){h,RIFF,0,0}));memcpy(G_MEM+CK,"data",4);
  assert(!call(imp_winmm_mmioDescend,4,(uint32_t[]){h,CK,RIFF,MMIO_FINDCHUNK})&&rt_r32(G_MEM,CK+4)==data);
  assert(!call(imp_winmm_mmioGetInfo,3,(uint32_t[]){h,OUT,0}));
  assert(!memcmp(G_MEM+rt_r32(G_MEM,OUT+28),file+44,data)&&rt_r32(G_MEM,OUT+32)-rt_r32(G_MEM,OUT+28)==data);
  assert(!call(imp_winmm_mmioClose,2,(uint32_t[]){h,0}));
  if(i==60)vm_usage(&used0,&gap);
 }
 vm_usage(&used,&gap);assert(used<=used0+(4u<<20)&&!disk);
 refuse=1;assert(!open_()&&rt_r32(G_MEM,INFO+12)==257&&opens==3000);
 refuse=0;file_size=0;assert(!open_()&&closes==3001);
 printf("mmio: 3000 sounds through the caller's reader, refusal and an empty file passed\n");
}
