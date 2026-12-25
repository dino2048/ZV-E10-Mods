#include "zvm.h"

#define CALL(n,a,b,c) zvm_sys((n),(long)(a),(long)(b),(long)(c),0,0,0)
#define RX 5
#define RW 3
#define RWX 7
#define MAP_PRIVATE_ANON 0x22
#define CACHEFLUSH 0xf0002
#define MY_MENU_RESTORE_CALL 0x5bcbf8u

typedef i32 (*ReadFn)(u32, void *);
typedef i32 (*InitFn)(struct Node *, struct Node **, i32, i32);
typedef i32 (*ChildrenFn)(struct Node *, struct Node ***, i32 *);
struct Module { u32 base, end; };
struct Modules { struct Module caution, backup, caution_data; u32 view_base, view4_base; };

static struct Config config = {0, 0, 2, 22, 0, 0};
static InitFn native_init;
static ReadFn native_read, native_caution_bkup;
static u32 caution_base, caution_end, caution_got_ready, wifi_ready, caution_bkup_done;
static u32 min_done, lookup_done, wifi_done, exposure_lock;
static u32 menu_logged;
static u32 view_base, view4_base;

static struct Modules read_maps(void);
static i32 children_hook(struct Node *parent, struct Node ***children, i32 *count);

/* Tab 1 is expanded to twelve pages with a new anonymous page table.  The
   static page table is never extended in place: viewUnified2+0xc2ada4 is the
   first slot of the adjacent SetupUSBConnection array. */
static struct Node *tab1_pages[12];
static struct Node *page2_children[3];
static struct Node *exposure6[6];
static struct Node page2;
static u32 tab1_done, tab1_failed;
static struct Node *tab1_waiting_for_depth;
static struct Node *softskin2[2];
static u32 awb_lock_done, awb_lock_failed, awb_lock_v2_done, my_menu_restore_done;

struct ExposureRows {
    struct Node *ev, *iso, *meter, *face, *step;
};

#define MINSS_PROPERTY_LIST 0xe0964cu
enum { MINSS_PROPERTY_COUNT = 8, MY_MENU_PROPERTY = 41, MINSS_MY_MENU_ID = 0xfc };
struct SettingProperty { u32 id, type, value; };
struct SettingProperties {
    const struct SettingProperty *entries;
    i32 search_bound;
};
static struct SettingProperty minss_property_entries[MINSS_PROPERTY_COUNT+1];
static struct SettingProperties minss_properties;

/* Native init recursively writes node fields and can replace child pointers.
   Journal only the subtrees that the extension initializes. */
#define MAX_INIT_NODES 128
#define MAX_INIT_SLOTS 128
#define MAX_INIT_DEPTH 8
static struct {
    struct { struct Node *node; struct Node value; } nodes[MAX_INIT_NODES];
    struct { struct Node **slot; struct Node *value; } slots[MAX_INIT_SLOTS];
    u32 node_count, slot_count;
} init_undo;

static void save_init_node(struct Node *node)
{
    u32 i = init_undo.node_count++;
    init_undo.nodes[i].node = node;
    init_undo.nodes[i].value = *node;
}

static int save_init_tree(struct Node *node, u32 depth)
{
    if (!node || !node->vtable || node->count < 0 || node->count > 32 ||
        (node->count && !node->children) || depth >= MAX_INIT_DEPTH ||
        init_undo.node_count == MAX_INIT_NODES)
        return 0;
    u32 getter = node->vtable[CHILDREN_SLOT];
    if (getter != caution_base+STOCK_CHILDREN && getter != (u32)&children_hook)
        return 0;
    /* A shared or foreign-owned child would cause native init to clone it. */
    for (u32 i = 0; i < init_undo.node_count; i++)
        if (init_undo.nodes[i].node == node)
            return 0;
    save_init_node(node);
    for (i32 j = 0; j < node->count; j++) {
        struct Node **slot = &node->children[j];
        struct Node *child = *slot;
        if (!child || (child->parent && child->parent != node) ||
            init_undo.slot_count == MAX_INIT_SLOTS)
            return 0;
        u32 k = init_undo.slot_count++;
        init_undo.slots[k].slot = slot;
        init_undo.slots[k].value = child;
        if (!save_init_tree(child, depth+1))
            return 0;
    }
    return 1;
}

static void finish_menu_init(int rollback)
{
    if (rollback) {
        for (u32 i = 0; i < init_undo.slot_count; i++)
            if (*init_undo.slots[i].slot != init_undo.slots[i].value)
                *init_undo.slots[i].slot = init_undo.slots[i].value;
        for (u32 i = 0; i < init_undo.node_count; i++)
            *init_undo.nodes[i].node = init_undo.nodes[i].value;
    }
    init_undo.node_count = init_undo.slot_count = 0;
}

static int equal(const void *a, const void *b, u32 size)
{
    const u8 *p = a, *q = b;
    while (size--)
        if (*p++ != *q++)
            return 0;
    return 1;
}

static u32 length(const char *s)
{
    u32 n = 0;
    while (s[n])
        n++;
    return n;
}

static char *put_text(char *p, const char *s)
{
    while (*s)
        *p++ = *s++;
    return p;
}

static char *put_hex(char *p, u32 value)
{
    static const char digits[] = "0123456789abcdef";
    for (int shift = 28; shift >= 0; shift -= 4)
        *p++ = digits[(value >> shift) & 15];
    return p;
}

static void log_line(const char *message)
{
    /* ARM Linux O_NOFOLLOW is 0100000. Open nonblocking, including on a FIFO. */
    long fd = CALL(5, "/tmp/zvm_mod.log", 0x8c41, 0600);
    if (fd >= 0) {
        CALL(4, fd, message, length(message));
        CALL(6, fd, 0, 0);
    }
}

static void minss_property_gate(const char *stage, u32 actual, u32 expected)
{
    char message[112], *p = message;
    p = put_text(p, "exposure: My Menu Min SS gate ");
    p = put_text(p, stage);
    p = put_text(p, " actual=0x");
    p = put_hex(p, actual);
    p = put_text(p, " expected=0x");
    p = put_hex(p, expected);
    p = put_text(p, "\n");
    *p = 0;
    log_line(message);
}

static void register_minss_for_my_menu(struct Node *minss)
{
    const struct SettingProperties *stock = minss->properties;
    const struct SettingProperty *entries = (void *)(caution_base+MINSS_PROPERTY_LIST);
    u8 resident;
    i32 rc = CALL(219, (u32)stock & ~(PAGE_SIZE-1), PAGE_SIZE, &resident);
    if (rc) {
        minss_property_gate("object mincore", rc, 0);
        return;
    }
    if (stock->entries != entries) {
        minss_property_gate("entries offset", (u32)stock->entries-caution_base,
                            MINSS_PROPERTY_LIST);
        return;
    }
    if (stock->search_bound != MINSS_PROPERTY_COUNT) {
        minss_property_gate("search bound", stock->search_bound, MINSS_PROPERTY_COUNT);
        return;
    }
    rc = CALL(219, (u32)entries & ~(PAGE_SIZE-1), PAGE_SIZE, &resident);
    if (rc) {
        minss_property_gate("table mincore", rc, 0);
        return;
    }

    /* The stock object stores 8 for eight entries. The binary search
       probes that bound inclusively, but the next stock record belongs to a
       different table. In the copy, index 8 is our final, valid entry. */
    for (unsigned i = 0; i < MINSS_PROPERTY_COUNT; i++) {
        if (entries[i].id >= MY_MENU_PROPERTY) {
            minss_property_gate("key range", entries[i].id, MY_MENU_PROPERTY-1);
            return;
        }
        if (i && entries[i-1].id >= entries[i].id) {
            minss_property_gate("key order", entries[i].id, entries[i-1].id+1);
            return;
        }
        minss_property_entries[i] = entries[i];
    }
    minss_property_entries[MINSS_PROPERTY_COUNT] =
        (struct SettingProperty){MY_MENU_PROPERTY, 1, MINSS_MY_MENU_ID};
    minss_properties.entries = minss_property_entries;
    minss_properties.search_bound = MINSS_PROPERTY_COUNT;
    minss->properties = &minss_properties;
}

enum MenuEvent {
    GATE_INIT_TREE, GATE_TAB1_PAGE, GATE_MINSS, GATE_SPOT, GATE_AEL, GATE_STD,
    GATE_AWB_LOCK
};

static int first_menu_event(enum MenuEvent event)
{
    u32 bit = 1u << event;
    return !(__atomic_fetch_or(&menu_logged, bit, __ATOMIC_RELAXED) & bit);
}

static void log_gate(enum MenuEvent event, const char *name,
                     const char *part, const struct Node *node)
{
    if (!first_menu_event(event))
        return;
    char message[112], *p = message;
    p = put_text(p, "exposure: gate ");
    p = put_text(p, name);
    p = put_text(p, " ");
    p = put_text(p, part);
    if (node) {
        p = put_text(p, " node=");
        p = put_hex(p, (u32)node);
    }
    p = put_text(p, "\n");
    *p = 0;
    log_line(message);
}

static int read_small(const char *path, char *buffer, u32 size)
{
    long fd = CALL(5, path, 0, 0);
    if (fd < 0)
        return (int)fd;
    long got = 0;
    while (got < (long)size) {
        long n = CALL(3, fd, buffer + got, size - got);
        if (n == -4)
            continue;
        if (n < 0) {
            got = n;
            break;
        }
        if (!n)
            break;
        got += n;
    }
    CALL(6, fd, 0, 0);
    return (int)got;
}

static int parse_config(const char *input, u32 size, struct Config *out)
{
    u32 seen = 0;
    struct Config parsed = {0, 0, 2, 22, 0, 0};
    while (size) {
        u32 n = 0;
        while (n < size && input[n] != '\n')
            n++;
        u32 len = n;
        if (len && input[len - 1] == '\r')
            len--;
        if (len && input[0] != '#') {
            u32 key = 0;
            while (key < len && input[key] != '=')
                key++;
            if (key == len || key + 1 == len)
                return 0;
            u32 v = 0;
            for (u32 i = key + 1; i < len; i++) {
                if (input[i] < '0' || input[i] > '9' || v > 26)
                    return 0;
                v = v * 10 + (u32)(input[i] - '0');
            }
            u32 bit;
            if (key == 8 && equal(input, "exposure", 8) && v < 2) {
                bit = 1; parsed.exposure = v;
            } else if (key == 7 && equal(input, "wifi_5g", 7) && v < 2) {
                bit = 2; parsed.wifi_5g = v;
            } else if (key == 6 && equal(input, "wifi_b", 6) && v && v <= 26) {
                bit = 4; parsed.wifi_b = v;
            } else if (key == 6 && equal(input, "wifi_c", 6) && v && v <= 26) {
                bit = 8; parsed.wifi_c = v;
            } else if (key == 4 && equal(input, "mfnr", 4) && v < 2) {
                bit = 32; parsed.mfnr = v;
            } else if (key == 8 && equal(input, "awb_lock", 8) && v < 2) {
                bit = 64; parsed.awb_lock = v;
            } else if (key == 7 && equal(input, "lcd_cal", 7) && v < 2) {
                bit = 16; /* Accept the legacy setting on upgrade. */
            } else {
                return 0;
            }
            if (seen & bit)
                return 0;
            seen |= bit;
        }
        u32 consumed = n + (n < size);
        input += consumed;
        size -= consumed;
    }
    *out = parsed;
    return 1;
}

static u32 hex(const char **text)
{
    u32 result = 0;
    const char *p = *text;
    for (;;) {
        char c = *p;
        if (c >= '0' && c <= '9')
            result = (result << 4) | (u32)(c - '0');
        else if (c >= 'a' && c <= 'f')
            result = (result << 4) | (u32)(c - 'a' + 10);
        else
            break;
        p++;
    }
    *text = p;
    return result;
}

static void map_line(char *line, u32 size, struct Modules *out)
{
    line[size] = 0;
    const char *p = line;
    u32 base = hex(&p);
    if (*p++ != '-')
        return;
    u32 end = hex(&p);
    static const char executable[] = " r-xp 00000000 ";
    static const char data[] = " rw-p 00f8f000 ";
    if (!base || end <= base || (u32)(line + size - p) < sizeof(executable)-1)
        return;
    static const char caution[] = "/CautionConfig.so";
    static const char backup[] = "/libbackup.so";
    static const char view[] = "/viewUnified2.so";
    static const char view4[] = "/viewUnified4.so";
    if (size >= sizeof(caution)-1 && equal(line+size-(sizeof(caution)-1), caution, sizeof(caution)-1)) {
        if (equal(p, data, sizeof(data)-1))
            out->caution_data = (struct Module){base, end};
        if (equal(p, executable, sizeof(executable)-1))
            out->caution = (struct Module){base, end};
    }
    if (!equal(p, executable, sizeof(executable)-1))
        return;
    if (size >= sizeof(backup)-1 && equal(line+size-(sizeof(backup)-1), backup, sizeof(backup)-1))
        out->backup = (struct Module){base, end};
    if (size >= sizeof(view)-1 && equal(line+size-(sizeof(view)-1), view, sizeof(view)-1))
        out->view_base = base;
    if (size >= sizeof(view4)-1 && equal(line+size-(sizeof(view4)-1), view4, sizeof(view4)-1))
        out->view4_base = base;
}

static struct Modules read_maps(void)
{
    struct Modules found = {0};
    char buf[512], line[320];
    long fd = CALL(5, "/proc/self/maps", 0, 0);
    if (fd < 0)
        return found;
    u32 used = 0;
    long size;
    while ((size = CALL(3, fd, buf, sizeof(buf))) > 0) {
        for (long i = 0; i < size; i++) {
            if (buf[i] == '\n') {
                if (used < sizeof(line))
                    map_line(line, used, &found);
                used = 0;
            } else if (used < sizeof(line)) {
                line[used++] = buf[i];
            }
        }
    }
    CALL(6, fd, 0, 0);
    return found;
}

static int has_span(struct Module m, u32 offset, u32 bytes)
{
    return m.base && offset <= m.end - m.base && bytes <= m.end - m.base - offset;
}

static int node_pages_ready(u32 base)
{
    u8 resident;
    static const u32 addresses[] = {
        MINSS_NODE, ISO_NODE, EXPOSURE_NODE, METERING_NODE, MINSS_VTABLE,
        SPOT_NODE, AEL_NODE, STD_NODE, CUSTOM_STEP_NODE, FACE_NODE,
        SOFTSKIN_NODE, AWB_LOCK_NODE,
    };
    for (u32 i = 0; i < sizeof(addresses)/sizeof(addresses[0]); i++)
        if (CALL(219, (base+addresses[i]) & ~(PAGE_SIZE-1), PAGE_SIZE, &resident))
            return 0;
    return 1;
}

static u32 make_branch(u32 source, u32 target)
{
    i32 delta = (i32)(target - (source + 4));
    if ((delta & 1) || delta < -0x1000000 || delta >= 0x1000000)
        return 0;
    u32 d = (u32)delta;
    u32 s = (d >> 24) & 1, j1 = ((d >> 23) & 1) ^ s ^ 1, j2 = ((d >> 22) & 1) ^ s ^ 1;
    return (0xf000 | (s << 10) | ((d >> 12) & 0x3ff)) |
           ((0x9000 | (j1 << 13) | (j2 << 11) | ((d >> 1) & 0x7ff)) << 16);
}

static u32 map_branch_island(u32 site, u32 hint, u32 *branch)
{
    u32 p = (u32)zvm_sys(192, hint, PAGE_SIZE, RW, MAP_PRIVATE_ANON, -1, 0);
    if (p >= 0xfffff001u)
        return 0;
    *branch = make_branch(site, p);
    if (*branch)
        return p;
    CALL(91, p, PAGE_SIZE, 0);
    return 0;
}

static u32 allocate_near(u32 site, u32 *branch)
{
    const u32 page = site & ~(PAGE_SIZE-1);
    for (u32 step = 0x10000; step < 0x1000000; step <<= 1) {
        for (u32 above = 0; above < 2; above++) {
            u32 hint = above ? page + step : page - step;
            u32 p = map_branch_island(site, hint, branch);
            if (p)
                return p;
        }
    }
    return 0;
}

struct Hook { u32 site, island, branch; };
static u32 allocate_my_menu_gap(u32 site, u32 *branch);
static int stage_hook(struct Hook *out, u32 site, u32 replacement)
{
    u32 branch;
    u32 p = allocate_near(site, &branch);
    if (!p)
        p = allocate_my_menu_gap(site, &branch);
    if (!p)
        return 0;
    u32 *code = (u32 *)p;
    code[0] = 0xf000f8df; /* ldr.w pc,[pc] */
    code[1] = replacement;
    code[2] = *(const u32 *)site; /* The gated four bytes are PC independent. */
    code[3] = 0xf000f8df;
    code[4] = (site + 4) | 1;
    if (CALL(CACHEFLUSH, p, p+20, 0) || CALL(125, p, PAGE_SIZE, RX)) {
        CALL(91, p, PAGE_SIZE, 0);
        return 0;
    }
    *out = (struct Hook){site, p, branch};
    return 1;
}

static int enable_hook(struct Hook h)
{
    u32 page = h.site & ~(PAGE_SIZE-1);
    volatile u32 *site = (volatile u32 *)h.site;
    if (CALL(125, page, PAGE_SIZE, RWX) || *site != ((const u32 *)h.island)[2]) {
        CALL(125, page, PAGE_SIZE, RX);
        CALL(91, h.island, PAGE_SIZE, 0);
        return 0;
    }
    __atomic_store_n(site, h.branch, __ATOMIC_RELEASE);
    if (CALL(CACHEFLUSH, h.site, h.site+4, 0) || CALL(125, page, PAGE_SIZE, RX)) {
        __atomic_store_n(site, ((const u32 *)h.island)[2], __ATOMIC_RELEASE);
        CALL(CACHEFLUSH, h.site, h.site+4, 0);
        CALL(125, page, PAGE_SIZE, RX);
        /* A different core may already have followed the new branch. */
        return 0;
    }
    return 1;
}

static void log_patch_error(const char *step, u32 site, i32 result, u32 observed)
{
    char message[144], *p = message;
    p = put_text(p, "patch: ");
    p = put_text(p, step);
    p = put_text(p, " site=0x");
    p = put_hex(p, site);
    p = put_text(p, " rc=0x");
    p = put_hex(p, (u32)result);
    p = put_text(p, " observed=0x");
    p = put_hex(p, observed);
    p = put_text(p, "\n");
    *p = 0;
    log_line(message);
}

static void restore_my_menu_position(void *settings, i32 mode, u8 *group, u8 *row)
{
    typedef void (*ReadPosition)(void *, i32, u8 *, u8 *);
    typedef i32 (*GroupCount)(void *);
    typedef i32 (*RowCount)(void *, i32);
    ((ReadPosition)(view_base+0x435dc1u))(settings, mode, group, row);

    /* The caller passes options+0x18 and consumes signed group/row bytes. */
    void *options = (u8 *)settings-0x18;
    i32 groups = ((GroupCount)(view_base+0x5bcc59u))(options);
    if (*group >= 128 || *group >= groups) {
        *group = *row = 0;
        return;
    }
    i32 rows = ((RowCount)(view_base+0x5bcc67u))(options, *group);
    if (*row >= 128 || *row >= rows)
        *row = 0;
}

static u32 allocate_my_menu_gap(u32 site, u32 *branch)
{
    /* Only page starts within Thumb BL range are usable. Keep mmap as a
       hint, so a mapping added after this snapshot cannot be overwritten. */
    const u32 origin = site+4;
    const u32 page_mask = ~(PAGE_SIZE-1);
    u32 next = origin > 0x1000000u ? (origin-0x1000000u+PAGE_SIZE-1) & page_mask : PAGE_SIZE;
    u32 limit = origin <= 0xfeffffffu ? (origin+0xffffffu) & page_mask : 0xffffe000u;
    long fd = CALL(5, "/proc/self/maps", 0, 0);
    if (fd < 0) {
        log_patch_error("my_menu maps open", site, fd, 0);
        return 0;
    }

    char buf[512], line[24];
    unsigned used = 0;
    long size = 0;
    u32 island = 0;
    int saw_range = 0;
    while (!island && next <= limit && (size = CALL(3, fd, buf, sizeof(buf))) > 0) {
        for (long i = 0; i < size && !island && next <= limit; i++) {
            if (buf[i] != '\n') {
                if (used < sizeof(line)-1)
                    line[used++] = buf[i];
                continue;
            }
            line[used] = 0;
            used = 0;
            const char *p = line;
            u32 base = hex(&p);
            if (*p++ != '-')
                continue;
            u32 end = hex(&p);
            if (end <= base || *p != ' ' || ((base|end) & (PAGE_SIZE-1)))
                continue;
            saw_range = 1;
            if (base > next) {
                /* Try the end of a gap on the left, or its start on the right. */
                u32 hint = base <= site ? base-PAGE_SIZE : next;
                if (hint > limit)
                    hint = limit;
                island = map_branch_island(site, hint, branch);
            }
            if (end > next)
                next = end;
        }
    }
    if (size < 0)
        log_patch_error("my_menu maps read", site, size, 0);
    else if (!island && size == 0 && saw_range && next <= limit)
        island = map_branch_island(site, next, branch);
    CALL(6, fd, 0, 0);
    return island;
}

static u32 stage_my_menu_island(u32 site, u32 *branch)
{
    u32 island = allocate_near(site, branch);
    if (!island)
        island = allocate_my_menu_gap(site, branch);
    if (!island) {
        log_patch_error("my_menu no reachable island", site, -12, 0);
        return 0;
    }
    u32 *code = (u32 *)island;
    code[0] = 0xf000f8df; /* ldr.w pc,[pc], preserving LR from the new BL. */
    code[1] = (u32)&restore_my_menu_position;
    i32 rc = CALL(CACHEFLUSH, island, island+8, 0);
    const char *stage = "my_menu island cacheflush";
    if (!rc) {
        stage = "my_menu island mprotect RX";
        rc = CALL(125, island, PAGE_SIZE, RX);
    }
    if (rc) {
        log_patch_error(stage, site, rc, island);
        CALL(91, island, PAGE_SIZE, 0);
        return 0;
    }
    *branch |= 0x40000000u; /* Convert the Thumb B.W encoding to BL. */
    return island;
}

static int patch_my_menu_restore(void)
{
    if (__atomic_load_n(&my_menu_restore_done, __ATOMIC_ACQUIRE))
        return 1;
    const u32 address = view_base+MY_MENU_RESTORE_CALL;
    const u32 page = address & ~(PAGE_SIZE-1);
    volatile u32 *site = (volatile u32 *)address;
    const u32 stock = 0xf8e2f679u;
    /* movs r1,#0; strh r1,[r7,#6] zeros the two adjacent index bytes. */
    const u32 first_item = 0x80f92100u;
    const u8 before[] = {0xbb,0x71,0x00,0xf1,0x18,0x00,0xbb,0x1d};
    const u8 after[] = {0x20,0x46,0x97,0xf9,0x07,0x10};
    i32 rc = CALL(219, page, PAGE_SIZE, &(u8){0});
    if (rc) {
        log_patch_error("my_menu mincore", address, rc, 0);
        return 0;
    }
    u32 actual = *site;
    if ((actual != stock && actual != first_item) ||
        !equal((const u8 *)address-8, before, sizeof(before)) ||
        !equal((const u8 *)address+4, after, sizeof(after))) {
        log_patch_error("my_menu signature", address, -2, actual);
        return 0;
    }
    if (actual == first_item) {
        __atomic_store_n(&my_menu_restore_done, 1, __ATOMIC_RELEASE);
        return 1;
    }

    u32 instruction = first_item, branch;
    u32 island = stage_my_menu_island(address, &branch);
    if (island)
        instruction = branch;

    rc = CALL(125, page, PAGE_SIZE, RWX);
    if (rc) {
        log_patch_error("my_menu mprotect RWX", address, rc, actual);
        if (island)
            CALL(91, island, PAGE_SIZE, 0);
        return 0;
    }
    actual = stock;
    if (!__atomic_compare_exchange_n(site, &actual, instruction, 0,
                                     __ATOMIC_RELEASE, __ATOMIC_RELAXED)) {
        log_patch_error("my_menu changed before publish", address, -2, actual);
        CALL(125, page, PAGE_SIZE, RX);
        if (island)
            CALL(91, island, PAGE_SIZE, 0);
        return 0;
    }
    rc = CALL(CACHEFLUSH, address, address+4, 0);
    const char *step = "my_menu cacheflush";
    if (!rc) {
        step = "my_menu mprotect RX";
        rc = CALL(125, page, PAGE_SIZE, RX);
    }
    if (rc) {
        actual = instruction;
        __atomic_compare_exchange_n(site, &actual, stock, 0, __ATOMIC_RELEASE, __ATOMIC_RELAXED);
        CALL(CACHEFLUSH, address, address+4, 0);
        CALL(125, page, PAGE_SIZE, RX);
        /* The branch may already have been executed on another core. */
        log_patch_error(step, address, rc, instruction);
        return 0;
    }
    __atomic_store_n(&my_menu_restore_done, 1, __ATOMIC_RELEASE);
    return 1;
}

static int wifi_gate(const u8 *p)
{
    static const u8 before[] = {0xdf,0xe8,0x03,0xf0,0x0c,0x07,0x25,0x25,0x11,0x25,0x25,0x25,0x16,0x25,0x1b,0x25};
    static const u8 after[] = {0x00,0x16,0x4b,0xe3,0x58,0x6b,0x60};
    return equal(p-16, before, sizeof(before)) && (*p == 0x20 || *p == 0x1b) &&
           equal(p+1, after, sizeof(after));
}

static int patch_wifi(volatile u8 *p)
{
    if (!wifi_gate((const u8 *)p))
        return 0;
    if (*p == 0x1b)
        return 1;
    const u32 page = (u32)p & ~(PAGE_SIZE-1);
    if (CALL(125, page, PAGE_SIZE, RWX))
        return 0;
    *p = 0x1b;
    if (CALL(CACHEFLUSH, p, p+1, 0) || CALL(125, page, PAGE_SIZE, RX)) {
        *p = 0x20;
        CALL(CACHEFLUSH, p, p+1, 0);
        CALL(125, page, PAGE_SIZE, RX);
        return 0;
    }
    return 1;
}

static u8 custom_key_model(u32 lr_off)
{
    if (config.awb_lock) {
        switch (lr_off) {
        /* Still Custom Key WbColorProcessing1/2: stock tables with AWB Lock
           that preserve ZV-E10's Soft Skin / Picture Profile / DRO Auto HDR. */
        case 0xd4efa1u: case 0xd4f0cdu: /* C1 (CustomOne3) */
        case 0xd18f61u: case 0xd1908du: /* Trash (CustomTwo1) */
        case 0xd71421u: case 0xd71545u: /* Lens Focus Hold (FocusHoldButtonP4) */
            return 0x43;
        case 0xcf2f8du: case 0xcf30d1u: /* Center (CenterButton1) */
        case 0xd1f019u: case 0xd1f15du: /* Left (LeftButton1) */
            return 0x45;
        case 0xd219cdu: case 0xd21b11u: /* Right (RightButton1) */
            return 0x4d;
        }
    }
    if (config.exposure) {
        switch (lr_off) {
        /* Still Custom Key Exposure1/2 + Still Fn Menu 1..12: stock tables
           that add ISO AUTO Min. SS without dropping ZV-E10 items. */
        case 0xd4d8c5u: case 0xd4d9f1u: /* C1 (CustomOne3) */
        case 0xd17a09u: case 0xd17b3du: /* Trash (CustomTwo1) */
        case 0xcf1a95u: case 0xcf1c01u: /* Center (CenterButton1) */
        case 0xd6ff25u: case 0xd70051u: /* Lens Focus Hold (FocusHoldButtonP4) */
        case 0xc1a6b1u: case 0xc1b4edu: case 0xc40ba9u: case 0xc41cd5u:
        case 0xc42cf9u: case 0xc43b35u: case 0xc473b5u: case 0xc481f1u:
        case 0xc4902du: case 0xc44971u: case 0xc4578du: case 0xc46591u:
            return 0x4c;
        }
    }
    return 0;
}

static i32 caution_bkup_read_hook(u32 id, void *out)
{
    if (id == MODEL_ID_PROP && out) {
        u32 cb = __atomic_load_n(&caution_base, __ATOMIC_ACQUIRE);
        if (cb) {
            u32 lr = (u32)__builtin_return_address(0);
            if (lr > cb) {
                u8 model = custom_key_model(lr - cb);
                if (model) {
                    *(u8 *)out = model;
                    return 0;
                }
            }
        }
    }
    return native_caution_bkup(id, out);
}

static void prepare_caution_bkup_got(void)
{
    if ((!config.awb_lock && !config.exposure) || !lookup_done ||
        !__atomic_load_n(&caution_got_ready, __ATOMIC_ACQUIRE) ||
        __atomic_load_n(&caution_bkup_done, __ATOMIC_ACQUIRE))
        return;
    u32 cb = __atomic_load_n(&caution_base, __ATOMIC_ACQUIRE);
    u32 ce = __atomic_load_n(&caution_end, __ATOMIC_ACQUIRE);
    if (!cb || !ce)
        return;
    u32 *slot = (u32 *)(cb + CAUTION_BKUP_READ_GOT);
    u32 cur = __atomic_load_n(slot, __ATOMIC_ACQUIRE);
    u8 resident;
    if (!cur || cur == 0x00b6ede0u || (cur >= cb && cur < ce) ||
        cur == (u32)&caution_bkup_read_hook ||
        CALL(219, cur & ~(PAGE_SIZE - 1), PAGE_SIZE, &resident))
        return;
    __atomic_store_n(&native_caution_bkup, (ReadFn)cur, __ATOMIC_RELAXED);
    if (__atomic_compare_exchange_n(slot, &cur, (u32)&caution_bkup_read_hook, 0,
                                    __ATOMIC_RELEASE, __ATOMIC_RELAXED))
        __atomic_store_n(&caution_bkup_done, 1, __ATOMIC_RELEASE);
}

static i32 backup_read_hook(u32 id, void *out)
{
    if (__atomic_load_n(&wifi_ready, __ATOMIC_ACQUIRE) && out) {
        u8 value;
        switch (id) {
        case WIFI_MENU: value = 1; break;
        case WLAN_B: value = (u8)config.wifi_b; break;
        case WLAN_C: value = (u8)config.wifi_c; break;
        default: return native_read(id, out);
        }
        *(u8 *)out = value;
        return 0;
    }
    return native_read(id, out);
}

static int same_node(const struct Node *node, const struct Node *original)
{
    return node == original || (original->properties && node->properties == original->properties);
}

static int gate_node(const struct Node *node, u32 vtable, u32 properties,
                     enum MenuEvent event, const char *name)
{
    if (!node) {
        log_gate(event, name, "missing", node);
        return 0;
    }
    if (node->vtable != (const u32 *)(caution_base+vtable)) {
        log_gate(event, name, "vtable", node);
        return 0;
    }
    if (node->properties != (const void *)(caution_base+properties)) {
        log_gate(event, name, "properties", node);
        return 0;
    }
    return 1;
}

static int find_exposure_rows(const struct Node *page, struct ExposureRows *rows)
{
    if (!page || !page->children || page->count != 5)
        return 0;
    static const u32 offsets[] = {
        EXPOSURE_NODE, ISO_NODE, METERING_NODE, FACE_NODE, CUSTOM_STEP_NODE
    };
    struct Node **stock_rows[] = {&rows->ev, &rows->iso, &rows->meter, &rows->face, &rows->step};
    for (unsigned i = 0; i < sizeof(offsets)/sizeof(offsets[0]); i++) {
        struct Node *child = page->children[i];
        if (!child || !same_node(child, (void *)(caution_base+offsets[i])))
            return 0;
        *stock_rows[i] = child;
    }
    return 1;
}

/* Reuse the original 6/11 page's vtable, properties and title for the new
   7/12 page, with 曝光步级 / 带快门的 AEL / 曝光标准调整 as rows. */
static int build_page7(struct Node *source, struct ExposureRows *rows)
{
    if (source->vtable != (const u32 *)(caution_base+BASE_VTABLE)) {
        log_gate(GATE_TAB1_PAGE, "page6", "vtable", source);
        return 0;
    }
    if (!source->properties) {
        log_gate(GATE_TAB1_PAGE, "page6", "properties", source);
        return 0;
    }
    if (!find_exposure_rows(source, rows)) {
        log_gate(GATE_TAB1_PAGE, "page6", "rows", source);
        return 0;
    }
    const struct Node *minss = (void *)(caution_base+MINSS_NODE);
    const struct Node *spot = (void *)(caution_base+SPOT_NODE);
    const struct Node *ael = (void *)(caution_base+AEL_NODE);
    const struct Node *std = (void *)(caution_base+STD_NODE);
    if (!gate_node(minss, BASE_VTABLE, MINSS_PROPERTIES, GATE_MINSS, "minss"))
        return 0;
    if (!gate_node(spot, BASE_VTABLE, SPOT_PROPERTIES, GATE_SPOT, "spot"))
        return 0;
    if (!gate_node(ael, AEL_VTABLE, AEL_PROPERTIES, GATE_AEL, "ael"))
        return 0;
    if (!gate_node(std, BASE_VTABLE, STD_PROPERTIES, GATE_STD, "std"))
        return 0;
    if (!minss->children || minss->count < 1 || minss->count > 32) {
        log_gate(GATE_MINSS, "minss", "options", minss);
        return 0;
    }
    if (!spot->children || spot->count < 1 || spot->count > 32) {
        log_gate(GATE_SPOT, "spot", "options", spot);
        return 0;
    }
    if (!ael->children || ael->count < 1 || ael->count > 32) {
        log_gate(GATE_AEL, "ael", "options", ael);
        return 0;
    }
    if (!std->children || std->count < 1 || std->count > 32) {
        log_gate(GATE_STD, "std", "options", std);
        return 0;
    }
    page2.vtable = source->vtable;
    page2.children = page2_children;
    page2.count = 3;
    page2.properties = source->properties;
    page2.parent = (struct Node *)0;
    page2.depth = page2.sort = page2.order = page2.serial = page2.state = 0;
    page2_children[0] = rows->step;
    page2_children[1] = (struct Node *)ael;
    page2_children[2] = (struct Node *)std;
    return 1;
}

static int init_exposure_child(struct Node *page, struct Node *child,
                               i32 serial, i32 order)
{
    child->parent = page;
    child->sort = -1;
    child->serial = serial;
    child->order = order;
    child->state = 1;
    return native_init(child, (struct Node **)0, 0, page->depth+1);
}

static int tab1_owner(const struct Node *owner)
{
    if (!view_base || !owner || owner->count != TAB1_PAGE_COUNT || !owner->children)
        return 0;
    if ((u32)owner->children != view_base+TAB1_PAGES)
        return 0;
    return (u32)owner->children[5] == view_base+TAB1_PAGE_EXPOSURE &&
           (u32)owner->children[6] == view_base+TAB1_PAGE_FLASH;
}

static void refresh_view(void)
{
    if (!view_base) {
        struct Modules maps = read_maps();
        if (!view_base)
            view_base = maps.view_base;
    }
}

static void tab1_fail(void)
{
    tab1_failed = 1;
    log_line("exposure: tab1 gate failed; stock exposure retained\n");
}

static int expand_tab1(struct Node *owner)
{
    if (!tab1_owner(owner))
        return 0;
    if (tab1_done)
        return 1;
    if (tab1_failed)
        return 0;
    struct Node *page6 = owner->children[5];
    if (owner->depth < 0 || owner->depth >= 63) {
        log_gate(GATE_TAB1_PAGE, "owner", "depth", owner);
        tab1_fail();
        return 0;
    }
    i32 depth = page6->depth;
    if (depth < 1 || depth >= 64) {
        /* The native tree can publish an unusable depth before lookup. */
        tab1_waiting_for_depth = owner;
        return 0;
    }
    tab1_waiting_for_depth = 0;
    struct ExposureRows rows;
    if (!build_page7(page6, &rows)) {
        tab1_fail();
        return 0;
    }

    /* Keep the stock pages and their selectable ordinals until all new
       subtrees have initialized successfully. */
    struct Node *minss = (void *)(caution_base+MINSS_NODE);
    struct Node *spot = (void *)(caution_base+SPOT_NODE);
    struct Node *step = rows.step;
    for (i32 i = 0; i < page6->count; i++) {
        if (page6->children[i]->parent != page6 || page6->children[i]->serial != i+1) {
            log_gate(GATE_INIT_TREE, "tab1", "row_links", page6);
            tab1_fail();
            return 0;
        }
    }
    struct Node **old = owner->children;
    for (i32 i = 0; i < TAB1_PAGE_COUNT; i++) {
        if (!old[i] || old[i]->parent != owner || old[i]->serial != i+1) {
            log_gate(GATE_INIT_TREE, "tab1", "page_links", owner);
            tab1_fail();
            return 0;
        }
    }
    /* Native selection helpers can also update a row's parent and peers. */
    save_init_node(owner);
    save_init_node(&page2);
    for (i32 i = 0; i < TAB1_PAGE_COUNT; i++)
        save_init_node(old[i]);
    for (i32 i = 0; i < page6->count; i++)
        if (page6->children[i] != step)
            save_init_node(page6->children[i]);
    if (!save_init_tree(minss, 0) ||
        !save_init_tree(spot, 0) || !save_init_tree(step, 0) ||
        !save_init_tree(page2_children[1], 0) || !save_init_tree(page2_children[2], 0)) {
        finish_menu_init(0); /* Preflight has not touched the live tree. */
        log_gate(GATE_INIT_TREE, "tab1", "subtree", page6);
        tab1_fail();
        return 0;
    }
    /* The journal already owns Min SS, including the original property pointer. */
    register_minss_for_my_menu(minss);
    i32 selected_page = owner->sort;
    struct Node *selected_row = (struct Node *)0;
    if (page6->sort > 0 && page6->sort <= page6->count)
        selected_row = page6->children[page6->sort-1];

    exposure6[0] = rows.ev;
    exposure6[1] = rows.iso;
    exposure6[2] = minss;
    exposure6[3] = rows.meter;
    exposure6[4] = rows.face;
    exposure6[5] = spot;
    i32 iso_order = (rows.ev->order > 0) + (rows.iso->order > 0);
    i32 spot_order = iso_order + (rows.meter->order > 0) + (rows.face->order > 0) + 2;
    if (!init_exposure_child(page6, minss, 3, iso_order+1) ||
        !init_exposure_child(page6, spot, 6, spot_order)) {
        finish_menu_init(1);
        log_gate(GATE_INIT_TREE, "page6", "init", page6);
        tab1_fail();
        return 0;
    }

    i32 page_order = 1;
    for (u32 i = 0; i < 6; i++) {
        tab1_pages[i] = old[i];
        page_order += old[i]->order > 0;
    }
    tab1_pages[6] = &page2;
    for (u32 i = 6; i < TAB1_PAGE_COUNT; i++)
        tab1_pages[i+1] = old[i];
    /* The already initialized exposure-step row is moving to page 7.
       Set its parent so native init keeps this exact object. */
    i32 step_state = step->state, step_order = step->order;
    step->parent = &page2;
    if (!init_exposure_child(owner, &page2, 7, page_order)) {
        finish_menu_init(1);
        log_line("exposure: page 7/12 init failed; tab1 restored\n");
        tab1_fail();
        return 0;
    }
    /* Protect selection restoration before publishing the new candidates. */
    if (!patch_my_menu_restore()) {
        finish_menu_init(1);
        log_gate(GATE_TAB1_PAGE, "tab1", "my_menu_restore", owner);
        tab1_fail();
        return 0;
    }
    finish_menu_init(0);

    if (selected_row == step) {
        page6->sort = -1;
        page2.sort = 1;
    } else if (page2.sort == 1 && step->state != step_state) {
        page2.sort = -1;
    }
    step->state = step_state;
    step->order = step_order > 0 ? 1 : step_order;
    i32 order = step_order > 0;
    for (u32 i = 1; i < 3; i++)
        if (page2_children[i]->order > 0)
            page2_children[i]->order = ++order;

    order = 0;
    for (i32 i = 0; i < 6; i++) {
        struct Node *row = exposure6[i];
        row->serial = i+1;
        if (row == selected_row)
            page6->sort = row->serial;
        if (row == minss || row == spot || row->order > 0)
            row->order = ++order;
    }
    for (i32 i = 7; i < 12; i++) {
        struct Node *page = tab1_pages[i];
        page->serial = i+1;
        if (page->order > 0)
            page->order++;
    }
    if (selected_page > 0 && selected_page <= TAB1_PAGE_COUNT)
        owner->sort = selected_page + (selected_page > 6);
    page6->children = exposure6;
    page6->count = 6;
    owner->children = tab1_pages;
    owner->count = 12;
    tab1_done = 1;
    return 1;
}

/* The viewUnified4 ViewIsoSensitivity wrapper exposes the ISO root clone.
   Under Type24, SRNum 1 is MFNR and SRNum 2 is ISO AUTO.  Dual-column MFNR
   helpers (0x250ea0/0x250f58/0x2510e4/0x251d7c) intentionally query SRNum 1
   to obtain the MFNR node, whereas the ISO AUTO Min/Max combo builders below
   still expect ISO AUTO at SRNum 1.  Match 16 bytes at the call site instead
   of scanning /proc/self/maps in this hot path. */
#define ANCHOR_SIG_SIZE 16
static const u8 iso_anchor_sites[][ANCHOR_SIG_SIZE] = {
    {0x98,0x47,0x3b,0x6b,0x00,0x2b,0x00,0xf0,0xd0,0x80,0x95,0xf8,0x9c,0x31,0x2b,0xb1}, /* 0x252854 */
    {0x98,0x47,0x38,0x6b,0x4f,0xf0,0xff,0x33,0x3b,0x62,0x0f,0x21,0x07,0xf1,0x20,0x02}, /* 0x2528ce */
    /* viewUnified6.so viewISORange options builder at VMA 0x19FC2. */
    {0x98,0x47,0x38,0x69,0x00,0x28,0x59,0xd0,0x03,0x68,0xd3,0xf8,0xac,0x30,0x98,0x47},
};
typedef i32 (*SrNumFn)(struct Node *, i32, struct Node **);
typedef void *(*ProcToModelFn)(void *, i32, i32);
typedef i32 (*ModelToProcFn)(const void *, i32);
static ProcToModelFn native_proc_to_model;
static ModelToProcFn native_model_to_proc;
static u32 mfnr_done, mfnr_lock, mfnr_ready;
static u32 mfnr_v2_done, mfnr_v4_done;
static u32 srnum_hook_done, srnum_hook_failed;

static int pages_resident(u32 addr, u32 bytes)
{
    u32 page = addr & ~(PAGE_SIZE - 1);
    u32 last = (addr + bytes - 1) & ~(PAGE_SIZE - 1);
    u8 resident;
    for (;;) {
        if (CALL(219, page, PAGE_SIZE, &resident))
            return 0;
        if (page == last)
            return 1;
        page += PAGE_SIZE;
    }
}

static int patch_thumb32(u32 addr, const u8 *sig, u32 sig_len, u32 replacement, const char *name)
{
    if (!pages_resident(addr, sig_len)) {
        log_patch_error(name, addr, -14, 0);
        return 0;
    }
    volatile u32 *site = (volatile u32 *)addr;
    u32 actual = *site;
    if (actual == replacement)
        return 1;
    if (!equal((const void *)addr, sig, sig_len)) {
        log_patch_error(name, addr, -2, actual);
        return 0;
    }
    u32 page = addr & ~(PAGE_SIZE - 1);
    i32 rc = CALL(125, page, PAGE_SIZE, RWX);
    if (rc) {
        log_patch_error(name, addr, rc, actual);
        return 0;
    }
    u32 expected = actual;
    if (!__atomic_compare_exchange_n(site, &expected, replacement, 0,
                                     __ATOMIC_RELEASE, __ATOMIC_RELAXED)) {
        CALL(125, page, PAGE_SIZE, RX);
        log_patch_error(name, addr, -2, expected);
        return 0;
    }
    rc = CALL(CACHEFLUSH, addr, addr + 4, 0);
    i32 rc2 = CALL(125, page, PAGE_SIZE, RX);
    if (rc || rc2) {
        log_patch_error(name, addr, rc ? rc : rc2, replacement);
        return 0;
    }
    return 1;
}

static void *mfnr_proc_to_model_hook(void *out, i32 proc, i32 param534)
{
    if ((proc >= 0x51 && proc <= 0x54) || (proc >= 0x63 && proc <= 0x66))
        proc -= 4;
    return native_proc_to_model(out, proc, param534);
}

static i32 mfnr_model_to_proc_hook(const void *iso_nrlevel, i32 param534)
{
    i32 v = native_model_to_proc(iso_nrlevel, param534);
    if ((v >= 0x4d && v <= 0x50) || (v >= 0x5f && v <= 0x62))
        v += 4;
    return v;
}

static void prepare_awb_lock_view2(void)
{
    if (!config.awb_lock || !view_base || __atomic_load_n(&awb_lock_v2_done, __ATOMIC_ACQUIRE))
        return;
    static const u8 awb_sig[] = {
        0x04,0x4b,0x05,0x4a,0x7b,0x44,0x80,0xb5,0x00,0xaf,0x9b,0x58,0x93,0xf8,0xc4,0x01,
        0x80,0xbd,
    };
    __atomic_store_n(&awb_lock_v2_done, 1, __ATOMIC_RELEASE);
    /* Replace AWB_LOCK_SUPPORT() [0x1c4] getter with `movs r0,#1; bx lr`. */
    patch_thumb32(view_base + VIEW2_AWB_LOCK_SUPPORT_VA, awb_sig, sizeof(awb_sig),
                  0x47702001u, "awb_lock_support");
}

static int softskin_page_match(const struct Node *page)
{
    return view_base && page && (u32)page == view_base + TAB1_PAGE_SOFTSKIN &&
           page->count == 1 && (u32)page->children == view_base + TAB1_PAGE_SOFTSKIN_ROWS;
}

/* Append Sony's stock Shut. AWB Lock node as row 2 on the single-row Tab 1
   Soft Skin page (9/11 stock, 10/12 with two-page exposure). Caller holds
   exposure_lock so init_undo is never shared concurrently. */
static int expand_softskin_page(struct Node *page)
{
    if (!softskin_page_match(page))
        return 0;
    if (awb_lock_done)
        return 1;
    if (awb_lock_failed)
        return 0;
    if (page->depth < 1 || page->depth >= 64)
        return 0;
    struct Node *softskin = page->children[0];
    if (!softskin || !same_node(softskin, (void *)(caution_base + SOFTSKIN_NODE)) ||
        softskin->parent != page || softskin->serial != 1) {
        log_gate(GATE_AWB_LOCK, "softskin", "row_links", page);
        awb_lock_failed = 1;
        return 0;
    }
    struct Node *awb = (void *)(caution_base + AWB_LOCK_NODE);
    if (!gate_node(awb, BASE_VTABLE, AWB_LOCK_PROPERTIES, GATE_AWB_LOCK, "awb_lock") ||
        !awb->children || awb->count < 1 || awb->count > 32) {
        log_gate(GATE_AWB_LOCK, "awb_lock", "options", awb);
        awb_lock_failed = 1;
        return 0;
    }
    save_init_node(page);
    save_init_node(softskin);
    if (!save_init_tree(awb, 0)) {
        finish_menu_init(0);
        log_gate(GATE_AWB_LOCK, "awb_lock", "subtree", awb);
        awb_lock_failed = 1;
        return 0;
    }
    i32 awb_order = (softskin->order > 0) + 1;
    if (!init_exposure_child(page, awb, 2, awb_order)) {
        finish_menu_init(1);
        log_gate(GATE_AWB_LOCK, "awb_lock", "init", page);
        awb_lock_failed = 1;
        return 0;
    }
    if (!patch_my_menu_restore()) {
        finish_menu_init(1);
        log_gate(GATE_AWB_LOCK, "awb_lock", "my_menu_restore", page);
        awb_lock_failed = 1;
        return 0;
    }
    finish_menu_init(0);
    softskin2[0] = softskin;
    softskin2[1] = awb;
    page->children = softskin2;
    page->count = 2;
    awb_lock_done = 1;
    return 1;
}

static void prepare_mfnr_view2(void)
{
    if (!config.mfnr || !view_base || __atomic_load_n(&mfnr_v2_done, __ATOMIC_ACQUIRE))
        return;
    static const u8 level_sig[] = {
        0x31,0xf5,0xd6,0xfd,0x02,0x28,0x01,0xd0,0x03,0x28,0x04,0xd1,0x10,0x48,0x07,0xf1,
    };
    static const u8 p2m_sig[] = {
        0x2d,0xe9,0xf0,0x41,0x84,0xb0,0x00,0xaf,0x4f,0xf0,0xff,0x33,0x04,0x46,0x0e,0x46,
    };
    static const u8 m2p_sig[] = {
        0xf0,0xb5,0x83,0xb0,0x16,0x4c,0x00,0xaf,0x06,0x46,0x0d,0x46,0xff,0xf7,0x26,0xfe,
    };
    __atomic_store_n(&mfnr_v2_done, 1, __ATOMIC_RELEASE);
    /* Replace `bl 0x43798c` with `movs r0,#3; nop` so 0x705dbc reads Backup 0x01070B2A. */
    patch_thumb32(view_base + VIEW2_MFNR_LEVEL_READ_VA, level_sig, sizeof(level_sig),
                  0xbf002003u, "mfnr_level_read");

    struct Hook h1, h2;
    u32 p2m = view_base + VIEW2_PROC_TO_MODEL_VA;
    u32 m2p = view_base + VIEW2_MODEL_TO_PROC_VA;
    if (pages_resident(p2m, sizeof(p2m_sig)) && equal((const void *)p2m, p2m_sig, sizeof(p2m_sig)) &&
        stage_hook(&h1, p2m, (u32)&mfnr_proc_to_model_hook)) {
        native_proc_to_model = (ProcToModelFn)((h1.island + 8) | 1);
        if (!enable_hook(h1))
            log_line("mfnr: proc_to_model hook enable failed\n");
    } else {
        log_line("mfnr: proc_to_model gate failed\n");
    }
    if (pages_resident(m2p, sizeof(m2p_sig)) && equal((const void *)m2p, m2p_sig, sizeof(m2p_sig)) &&
        stage_hook(&h2, m2p, (u32)&mfnr_model_to_proc_hook)) {
        native_model_to_proc = (ModelToProcFn)((h2.island + 8) | 1);
        if (!enable_hook(h2))
            log_line("mfnr: model_to_proc hook enable failed\n");
    } else {
        log_line("mfnr: model_to_proc gate failed\n");
    }
}

static void prepare_mfnr_view4(void)
{
    if (!config.mfnr || !view4_base || __atomic_load_n(&mfnr_v4_done, __ATOMIC_ACQUIRE))
        return;
    static const u8 mode_sig[] = {
        0x04,0x4b,0x05,0x4a,0x7b,0x44,0x80,0xb5,0x00,0xaf,0x9b,0x58,0x93,0xf8,0xa7,0x00,
        0x80,0xbd,
    };
    __atomic_store_n(&mfnr_v4_done, 1, __ATOMIC_RELEASE);
    /* Replace ViewIsoSensitivity-only [0xa7] getter with `movs r0,#3; bx lr`. */
    patch_thumb32(view4_base + VIEW4_MFNR_MODE_VA, mode_sig, sizeof(mode_sig),
                  0x47702003u, "mfnr_view4_mode");
}

static int find_iso_auto(const struct Node *iso, struct Node **out)
{
    if (!iso->children || iso->count != ISO_TYPE24_COUNT)
        return 0;
    for (i32 i = 0; i < iso->count; i++) {
        struct Node *child = iso->children[i];
        if (child && (u32)child->vtable == caution_base + ISO_AUTO_VTABLE) {
            if (out)
                *out = child;
            return 1;
        }
    }
    return 0;
}

static int match_anchor(u32 lr, const u8 *table, u32 entries)
{
    u32 site = lr & ~1u;
    u32 offset = site & (PAGE_SIZE - 1);
    if (offset < 2 || offset > PAGE_SIZE - (ANCHOR_SIG_SIZE - 2))
        return 0;
    const u8 *start = (const u8 *)(site - 2);
    for (u32 i = 0; i < entries; i++)
        if (equal(start, table + i*ANCHOR_SIG_SIZE, ANCHOR_SIG_SIZE))
            return 1;
    return 0;
}

static void try_patch_view4_from_lr(u32 lr)
{
    static const u8 v4_init_sig[ANCHOR_SIG_SIZE] = {
        0x98,0x47,0x39,0x69,0x00,0x29,0x41,0xd0,0xd4,0xf8,0xc4,0x02,0x23,0xf6,0x56,0xec,
    }; /* viewUnified4.so + 0x25079c */
    u32 site = (lr & ~1u) - 2u;
    u32 base = 0;
    if (match_anchor(lr, v4_init_sig, 1))
        base = site - 0x25079cu;
    else if (match_anchor(lr, iso_anchor_sites[0], 1))
        base = site - 0x252854u;
    if (base && !(base & (PAGE_SIZE - 1))) {
        view4_base = base;
        prepare_mfnr_view4();
    }
}

static i32 iso_srnum_hook(struct Node *self, i32 srnum, struct Node **out)
{
    u32 lr = (u32)__builtin_return_address(0);
    if (config.mfnr && !__atomic_load_n(&mfnr_v4_done, __ATOMIC_ACQUIRE))
        try_patch_view4_from_lr(lr);
    if (srnum == 1 && self &&
        (u32)self->vtable == caution_base + ISO_VTABLE &&
        self->count == ISO_TYPE24_COUNT &&
        match_anchor(lr, (const u8 *)iso_anchor_sites,
                     sizeof(iso_anchor_sites)/sizeof(iso_anchor_sites[0])) &&
        find_iso_auto(self, out))
        return 1;
    SrNumFn original = (SrNumFn)(caution_base + ISO_SRNUM_WRAPPER);
    return original(self, srnum, out);
}

static void install_iso_srnum_hook(void)
{
    if (srnum_hook_done || srnum_hook_failed)
        return;
    u32 *slot = (u32 *)(caution_base + ISO_VTABLE + ISO_SRNUM_SLOT);
    u32 expected = caution_base + ISO_SRNUM_WRAPPER;
    if (slot[-1] != caution_base + ISO_SUBITEM_WRAPPER || slot[0] != expected ||
        slot[1] != caution_base + ISO_SELECTED_WRAPPER ||
        !__atomic_compare_exchange_n(slot, &expected, (u32)&iso_srnum_hook, 0,
                                     __ATOMIC_RELEASE, __ATOMIC_RELAXED)) {
        if (slot[0] == (u32)&iso_srnum_hook)
            srnum_hook_done = 1;
        else {
            srnum_hook_failed = 1;
            log_line("mfnr: ISO SRNum hook gate failed\n");
        }
        return;
    }
    srnum_hook_done = 1;
}

static void prepare_mfnr(struct Node *iso, int initializing)
{
    if (!config.mfnr || !mfnr_ready || iso != (void *)(caution_base + ISO_NODE) ||
        __atomic_load_n(&mfnr_done, __ATOMIC_ACQUIRE))
        return;
    while (__atomic_exchange_n(&mfnr_lock, 1, __ATOMIC_ACQUIRE)) {}
    struct Node *nr = (void *)(caution_base + MFNR_NODE);
    struct Node **type24 = (void *)(caution_base + ISO_TYPE24_TABLE);
    struct Node **type14 = (void *)(caution_base + MFNR_TYPE14_TABLE);
    i32 n = iso->count;
    struct Node **old = iso->children;
    int nr_default = nr->count == MFNR_DEFAULT_COUNT &&
        (u32)nr->children == caution_base + MFNR_DEFAULT_TABLE;
    int nr_type14 = nr->count == MFNR_TYPE14_COUNT && nr->children == type14;
    if (__atomic_load_n(&mfnr_done, __ATOMIC_RELAXED) || !nr->children ||
        (!initializing && iso->depth > 0) ||
        (u32)iso->vtable != caution_base + ISO_VTABLE ||
        (u32)nr->vtable != caution_base + MFNR_VTABLE ||
        !(nr_default || nr_type14) ||
        *(const u32 *)(caution_base + ISO_TYPE24_COUNT_VA) != ISO_TYPE24_COUNT ||
        (u32)type24[0] != caution_base + MFNR_NODE ||
        (u32)type24[1] != caution_base + ISO_AUTO_NODE ||
        *(const u32 *)(caution_base + MFNR_TYPE14_COUNT_VA) != MFNR_TYPE14_COUNT ||
        (u32)type14[0] != caution_base + MFNR_AUTO_OPTION ||
        (u32)type14[MFNR_TYPE14_COUNT-1] != caution_base + MFNR_HIGH_51200_OPTION)
        goto out;
    if (n == ISO_TYPE24_COUNT && old == type24) {
        /* Native Type24 list already selected. */
    } else if (n == ISO_RK_COUNT && (u32)old == caution_base + ISO_RK_TABLE) {
        iso->children = type24;
        iso->count = ISO_TYPE24_COUNT;
    } else {
        goto out;
    }
    if (nr_default) {
        nr->parent = iso;
        nr->state = 1;
        nr->order = nr->serial = -1;
        nr->children = type14;
        nr->count = MFNR_TYPE14_COUNT;
    }
    __atomic_store_n(&mfnr_done, 1, __ATOMIC_RELEASE);
    install_iso_srnum_hook();
out:
    __atomic_store_n(&mfnr_lock, 0, __ATOMIC_RELEASE);
}

static i32 node_init_hook(struct Node *self, struct Node **all, i32 count, i32 depth)
{
    prepare_mfnr(self, 1);
    prepare_caution_bkup_got();
    if (!config.exposure && !config.awb_lock)
        return native_init(self, all, count, depth);
    /* Native init supplies parent links, clones and all selection ordinals. */
    u32 unlocked = 0;
    if (__atomic_compare_exchange_n(&exposure_lock, &unlocked, 1, 0,
                                    __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
        if (config.exposure && !tab1_done && !tab1_failed && self->count == TAB1_PAGE_COUNT) {
            if (!view_base)
                refresh_view();
            if (tab1_owner(self)) {
                i32 ready = native_init(self, all, count, depth);
                if (!ready) {
                    log_gate(GATE_INIT_TREE, "tab1", "stock_init", self);
                    tab1_fail();
                } else {
                    expand_tab1(self);
                    if (config.awb_lock && !awb_lock_done && !awb_lock_failed)
                        expand_softskin_page((struct Node *)(view_base + TAB1_PAGE_SOFTSKIN));
                }
                __atomic_store_n(&exposure_lock, 0, __ATOMIC_RELEASE);
                return ready;
            }
        }
        if (config.awb_lock && !awb_lock_done && !awb_lock_failed && self->count == 1) {
            if (!view_base)
                refresh_view();
            if (softskin_page_match(self)) {
                i32 ready = native_init(self, all, count, depth);
                if (ready)
                    expand_softskin_page(self);
                __atomic_store_n(&exposure_lock, 0, __ATOMIC_RELEASE);
                return ready;
            }
        }
        __atomic_store_n(&exposure_lock, 0, __ATOMIC_RELEASE);
    }
    return native_init(self, all, count, depth);
}

static i32 children_hook(struct Node *parent, struct Node ***children, i32 *count)
{
    prepare_caution_bkup_got();
    u32 unlocked = 0;
    if (__atomic_compare_exchange_n(&exposure_lock, &unlocked, 1, 0,
                                    __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
        if (config.exposure && !tab1_done && !tab1_failed) {
            if (parent->count == TAB1_PAGE_COUNT) {
                if (!view_base)
                    refresh_view();
                expand_tab1(parent);
            } else if (tab1_waiting_for_depth && (u32)parent == view_base+TAB1_PAGE_EXPOSURE &&
                       parent->parent == tab1_waiting_for_depth) {
                expand_tab1(tab1_waiting_for_depth);
            }
        }
        if (config.awb_lock && !awb_lock_done && !awb_lock_failed && parent->count == 1) {
            if (!view_base)
                refresh_view();
            expand_softskin_page(parent);
        }
        __atomic_store_n(&exposure_lock, 0, __ATOMIC_RELEASE);
    }
    ChildrenFn original = (ChildrenFn)(caution_base+STOCK_CHILDREN);
    return original(parent, children, count);
}

static int prepare_backup(struct Module backup)
{
    static const u8 original[] = {0x80,0xb5,0x84,0xb0,0x02,0xaf,0x07,0xf1,0x08,0x03,0x4f,0xf0,0xff,0x32};
    struct Hook hook;
    u32 site = backup.base + BACKUP_READ_VA;
    if (!has_span(backup, BACKUP_READ_VA, sizeof(original)) ||
        !equal((void *)site, original, sizeof(original)) ||
        !stage_hook(&hook, site, (u32)&backup_read_hook))
        return 0;
    native_read = (ReadFn)((hook.island + 8) | 1);
    return enable_hook(hook);
}

static void prepare_lookup(struct Modules m)
{
    /* The second PT_LOAD begins at VMA 0xf97534, file offset 0xf8f534.
       Touch the slot only in its verified private, writable mapping. */
    const u32 start = caution_base+0xf97000u;
    u32 *slot = (u32 *)(caution_base+BASE_VTABLE+4*CHILDREN_SLOT);
    if (m.caution.base != caution_base || m.caution_data.base != start ||
        (u32)(slot+3) > m.caution_data.end)
        return;
    if (!slot[-1] || !slot[0] || !slot[1] || !slot[2])
        return; /* The loader has not finished relocating the table. */
    lookup_done = 1;
    u32 expected = caution_base+STOCK_CHILDREN;
    if (slot[-1] != caution_base+0xb8e803u || slot[1] != caution_base+0xb8e80bu ||
        slot[2] != caution_base+INIT_VA+1 ||
        !__atomic_compare_exchange_n(slot, &expected, (u32)&children_hook, 0,
                                     __ATOMIC_RELEASE, __ATOMIC_RELAXED)) {
        log_line("exposure: lookup slot gate failed\n");
        return;
    }
}

static void try_install(struct Modules m)
{
    if (!view_base && m.view_base)
        view_base = m.view_base;
    if (!view4_base && m.view4_base)
        view4_base = m.view4_base;
    if ((config.exposure || config.mfnr || config.awb_lock) && !min_done && m.caution.base && node_pages_ready(m.caution.base)) {
        static const u8 original[] = {0x2d,0xe9,0xf0,0x4f,0x87,0xb0,0x00,0xaf,0x99,0x46,0x00,0x23};
        struct Hook h;
        min_done = 1;
        if (has_span(m.caution, INIT_VA, sizeof(original)) &&
            equal((void *)(m.caution.base+INIT_VA), original, sizeof(original)) &&
            stage_hook(&h, m.caution.base+INIT_VA, (u32)&node_init_hook)) {
            __atomic_store_n(&caution_end, m.caution.end, __ATOMIC_RELEASE);
            __atomic_store_n(&caution_base, m.caution.base, __ATOMIC_RELEASE);
            u8 resident;
            mfnr_ready = config.mfnr &&
                m.caution_data.base == caution_base + 0xf97000u &&
                m.caution_data.end >= caution_base + ISO_TYPE24_COUNT_VA + 4 &&
                !CALL(219, (caution_base + MFNR_NODE) & ~(PAGE_SIZE-1), PAGE_SIZE, &resident);
            native_init = (InitFn)((h.island + 8) | 1);
            if (!enable_hook(h)) {
                mfnr_ready = 0;
                lookup_done = 1;
                log_line("menu: could not install native init branch\n");
            }
        } else {
            lookup_done = 1;
            log_line("menu: native byte gate or branch staging failed\n");
        }
    }
    if (mfnr_ready && m.caution.base == caution_base)
        prepare_mfnr((void *)(caution_base + ISO_NODE), 0);
    if (config.mfnr && view_base && !__atomic_load_n(&mfnr_v2_done, __ATOMIC_ACQUIRE))
        prepare_mfnr_view2();
    if (config.awb_lock && view_base && !__atomic_load_n(&awb_lock_v2_done, __ATOMIC_ACQUIRE))
        prepare_awb_lock_view2();
    if (config.mfnr && view4_base && !__atomic_load_n(&mfnr_v4_done, __ATOMIC_ACQUIRE))
        prepare_mfnr_view4();
    if ((config.exposure || config.awb_lock) && min_done && !lookup_done)
        prepare_lookup(m);
    if ((config.exposure || config.awb_lock) && min_done && !__atomic_load_n(&caution_bkup_done, __ATOMIC_ACQUIRE)) {
        if (m.caution.base == caution_base && m.caution_data.base == caution_base + 0xf97000u &&
            m.caution_data.end >= caution_base + CAUTION_BKUP_READ_GOT + 4)
            __atomic_store_n(&caution_got_ready, 1, __ATOMIC_RELEASE);
        prepare_caution_bkup_got();
    }
    if (config.wifi_5g && !wifi_done && m.caution.base) {
        volatile u8 *menu = (u8 *)(m.caution.base+WIFI_VA);
        wifi_done = 1;
        if (has_span(m.caution, WIFI_VA-16, 24) && patch_wifi(menu)) {
            __atomic_store_n(&wifi_ready, 1, __ATOMIC_RELEASE);
        } else {
            log_line("wifi: patch skipped; native reads retained\n");
        }
    }
}

static int pending(void)
{
    return (config.mfnr && (!min_done || (mfnr_ready &&
            !__atomic_load_n(&mfnr_done, __ATOMIC_ACQUIRE)) ||
            !__atomic_load_n(&mfnr_v2_done, __ATOMIC_ACQUIRE))) ||
           (config.awb_lock && (!min_done || !lookup_done ||
            !__atomic_load_n(&awb_lock_v2_done, __ATOMIC_ACQUIRE))) ||
           (config.exposure && !lookup_done) || (config.wifi_5g && !wifi_done);
}

void zvm_worker(void)
{
    static const i32 pause[2] = {0, 50000000};
    for (u32 i = 0; i < 100 && pending(); i++) {
        CALL(162, pause, 0, 0);
        struct Modules modules = read_maps();
        try_install(modules);
    }
    if (pending())
        log_line("startup: module mapping deadline reached\n");
}

__attribute__((visibility("default"))) void zvm_init(void)
{
    char data[256];
    int n = read_small("/proc/self/comm", data, sizeof("im.elf\n"));
    if (n != 7 || !equal(data, "im.elf\n", 7))
        return;
    n = read_small("/version.txt", data, 32);
    static const char v202[] = "30110_05.2025031501";
    static const char v203[] = "30110_06.2026060501";
    while (n > 0 && (data[n-1] == '\r' || data[n-1] == '\n'))
        n--;
    if (n != (int)(sizeof(v202)-1) ||
        (!equal(data, v202, sizeof(v202)-1) && !equal(data, v203, sizeof(v203)-1)))
        return;
    n = read_small("/setting/zvm/zvm.cfg", data, sizeof(data));
    if (n == -2)
        return; /* All optional modules default off. */
    if (n < 0 || n == sizeof(data) || !parse_config(data, (u32)n, &config)) {
        log_line("startup: invalid configuration; features off\n");
        return;
    }
    if (!pending())
        return;
    struct Modules initial = read_maps();
    if (config.wifi_5g) {
        /* libbackup is a DT_NEEDED of 2.02 im.elf. Never edit its entry
           from a background thread after callers may have started. */
        if ((initial.caution.base &&
             (!has_span(initial.caution, WIFI_VA-16, 24) ||
              !wifi_gate((void *)(initial.caution.base+WIFI_VA)))) ||
            !prepare_backup(initial.backup)) {
            wifi_done = 1;
            log_line("wifi: startup byte gate or reader hook failed\n");
        }
    }
    try_install(initial);
    if (pending()) {
        const u32 stack = (u32)zvm_sys(192, 0, 0x8000, RW, MAP_PRIVATE_ANON, -1, 0);
        if (stack >= 0xfffff001u || zvm_clone((void *)(stack+0x8000)) < 0) {
            if (stack < 0xfffff001u)
                CALL(91, stack, 0x8000, 0);
            log_line("startup: deferred worker unavailable\n");
        }
    }
}
