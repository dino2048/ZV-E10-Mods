#ifndef ZVM_H
#define ZVM_H

typedef unsigned char u8;
typedef unsigned int u32;
typedef int i32;

struct Config { u32 exposure, wifi_5g, wifi_b, wifi_c, mfnr, awb_lock; };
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

/* CmnViewSettingNode objects and the shared base vtable (object vptr). */
#define BASE_VTABLE 0xfab968u
#define INIT_VA 0xb8e83cu
#define STOCK_CHILDREN 0xb8e7ddu
#define CHILDREN_SLOT 60

/* Existing six-row Exposure page (Tab 1 index 5, 6/11). */
#define EXPOSURE_NODE 0x10ea7d8u
#define ISO_RK_TABLE 0x10a280cu
#define ISO_RK_COUNT 34
#define ISO_VTABLE 0xfb2798u
/* Native Type24 ISO list (MFNR at index 0, ISO AUTO at index 1). */
#define ISO_TYPE24_TABLE 0x109224cu
#define ISO_TYPE24_COUNT 30
#define ISO_TYPE24_COUNT_VA 0x10a469cu
#define ISO_AUTO_NODE 0x10fec5cu
#define ISO_AUTO_VTABLE 0xfb2d38u
#define ISO_SRNUM_SLOT 0x24u
#define ISO_SRNUM_WRAPPER 0xb8e0d7u
#define ISO_SUBITEM_WRAPPER 0xb8e0cbu
#define ISO_SELECTED_WRAPPER 0xb8e0e3u
#define MFNR_NODE 0x10feab4u
#define MFNR_VTABLE 0xfacb80u
#define MFNR_DEFAULT_TABLE 0x109c3ecu
#define MFNR_DEFAULT_COUNT 40
#define MFNR_TYPE14_TABLE 0x10931bcu
#define MFNR_TYPE14_COUNT 22
#define MFNR_TYPE14_COUNT_VA 0x10949dcu
#define MFNR_AUTO_OPTION 0x10fc2ccu
#define MFNR_HIGH_51200_OPTION 0x10ef71cu
/* MFNR dual-column UI and High persistence patch sites (2.02 & 2.03). */
#define VIEW4_MFNR_MODE_VA 0x24f794u
#define VIEW2_MFNR_LEVEL_READ_VA 0x705ddcu
#define VIEW2_PROC_TO_MODEL_VA 0x59b184u
#define VIEW2_MODEL_TO_PROC_VA 0x59b210u
#define ISO_NODE 0x10e7d54u
#define METERING_NODE 0x10e818cu
#define FACE_NODE 0x10ea328u
#define CUSTOM_STEP_NODE 0x10ec0b0u

/* The four unlocked rows. */
#define MINSS_NODE 0x10e81b4u
#define MINSS_PROPERTIES 0x1110178u
#define MINSS_VTABLE BASE_VTABLE
#define SPOT_NODE 0x10e8e10u
#define SPOT_PROPERTIES 0x10f069cu
#define AEL_NODE 0x10eb110u
#define AEL_VTABLE 0xfb2c28u   /* _ZTV29CmnViewSettingNodeAelWShutter + 8 */
#define AEL_PROPERTIES 0x110b574u
#define STD_NODE 0x10ea8c8u
#define STD_PROPERTIES 0x11275a4u

/* Native AWB Lock (Shut. AWB Lock on Tab 1 Soft Skin page + AWB_LOCK_SUPPORT). */
#define SOFTSKIN_NODE 0x10eb8e0u
#define AWB_LOCK_NODE 0x10ea5d0u
#define AWB_LOCK_PROPERTIES 0x10ef754u
#define TAB1_PAGE_SOFTSKIN 0xdb0c0cu
#define TAB1_PAGE_SOFTSKIN_ROWS 0xc3128cu
#define VIEW2_AWB_LOCK_SUPPORT_VA 0x1c1804u

/* Tab 1 page table in viewUnified2.so.  The 12th static slot belongs to the
   adjacent SetupUSBConnection array and must never be written. */
#define TAB1_PAGES 0xc2ad78u
#define TAB1_PAGE_EXPOSURE 0xdb1df8u
#define TAB1_PAGE_FLASH 0xdb036cu
#define TAB1_PAGE_COUNT 11

#define WIFI_VA 0xd778e4u
#define BACKUP_READ_VA 0x1204u
#define CAUTION_BKUP_READ_GOT 0x1035a54u
#define MODEL_ID_PROP 0x01070316u
#define WLAN_B 0x00a5000bu
#define WLAN_C 0x00a5000cu
#define WIFI_MENU 0x01071c54u

long zvm_sys(long n, long a, long b, long c, long d, long e, long f);
long zvm_clone(void *stack);
void zvm_worker(void);
void zvm_init(void);
#endif
