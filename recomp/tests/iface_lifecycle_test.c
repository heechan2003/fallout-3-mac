#define OBJ_MAX 70000u                              /* (the real table is larger; this one can be filled quickly) */
#include "../runtime/win32/ddraw.c"
#include <assert.h>
#include <sys/mman.h>
uint8_t *G_MEM; int w32_protect_memory;
int main(void){
 G_MEM=mmap(0,1ull<<32,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON|MAP_NORESERVE,-1,0);assert(G_MEM!=MAP_FAILED);
 w32_process_heap=heap_create(0,0);uint32_t first=0;
 for(int i=0;i<100000;i++){
  uint32_t g=make_iface(3,(void *)0x1234);assert(g&&obj(g,3)==(void *)0x1234);if(!i)first=g;
  assert(g==first);obj_drop(g);assert(heap_size(w32_process_heap,g)==0xffffffffu);
 }
 /* More than 65536 live objects (the Fallout 3 engine leaks queries); then occupy every host slot: failure must neither
  * use reserved slot 0 nor leak, and released slots work again. */
 uint32_t n=OBJ_MAX-1,*all=calloc(n,sizeof *all);assert(all);
 for(uint32_t i=0;i<n;i++){all[i]=make_iface(3,(void *)(uintptr_t)(i+1));assert(all[i]);}
 for(uint32_t i=0;i<n;i++)assert(obj(all[i],3)==(void *)(uintptr_t)(i+1));
 assert(!make_iface(3,(void *)0x1234));
 obj_drop(all[7]);obj_drop(all[69000]);
 all[7]=make_iface(3,(void *)0x77);all[69000]=make_iface(3,(void *)0x88);
 assert(all[7]&&obj(all[7],3)==(void *)0x77&&all[69000]&&obj(all[69000],3)==(void *)0x88);assert(!make_iface(3,(void *)0x1234));
 for(uint32_t i=0;i<n;i++)obj_drop(all[i]);free(all);
 assert(make_iface(3,(void *)0x1234));puts("interfaces: guest allocation reclamation, growth and host table exhaustion passed");
}
