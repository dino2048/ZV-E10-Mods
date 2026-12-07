#ifndef ZVM_H
#define ZVM_H

typedef unsigned char u8;
typedef unsigned int u32;
typedef int i32;

struct Config { u32 min_ss, wifi_5g, wifi_b, wifi_c; };
struct Node {
    const u32 *vtable;
    struct Node **children;
    i32 count;
    const void *properties;
    struct Node *parent;
    i32 depth, sort, order, serial, state;
};
_Static_assert(sizeof(struct Node) == 40, "Sony ARM menu node ABI");
_Static_assert(__builtin_offsetof(struct Node, children) == 4, "Sony children ABI");

#define PAGE_SIZE 4096u
#define MINSS_NODE 0x10e81b4u
#define ISO_NODE 0x10e7d54u
#define EXPOSURE_NODE 0x10ea7d8u
#define METERING_NODE 0x10e818cu
#define MINSS_PROPERTIES 0x1110178u
#define MINSS_VTABLE 0xfab968u
#define BASE_VTABLE 0xfab968u
#define CHILDREN_SLOT 60
#define STOCK_CHILDREN 0xb8e7ddu
#define INIT_VA 0xb8e83cu
#define WIFI_VA 0xd778e4u
#define BACKUP_READ_VA 0x1204u
#define WLAN_B 0x00a5000bu
#define WLAN_C 0x00a5000cu
#define WIFI_MENU 0x01071c54u

long zvm_sys(long n, long a, long b, long c, long d, long e, long f);
long zvm_clone(void *stack);
void zvm_worker(void);
void zvm_init(void);
#endif
