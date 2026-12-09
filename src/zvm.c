#include "zvm.h"

#define CALL(n,a,b,c) zvm_sys((n),(long)(a),(long)(b),(long)(c),0,0,0)
#define RX 5
#define RW 3
#define RWX 7
#define MAP_PRIVATE_ANON 0x22
#define CACHEFLUSH 0xf0002

typedef i32 (*ReadFn)(u32, void *);
typedef i32 (*InitFn)(struct Node *, struct Node **, i32, i32);
typedef i32 (*ChildrenFn)(struct Node *, struct Node ***, i32 *);
struct Module { u32 base, end; };
struct Modules { struct Module caution, backup, caution_data; u32 view_base; };

static struct Config config = {0, 0, 2, 22};
static InitFn native_init;
static ReadFn native_read;
static u32 caution_base, wifi_ready;
static u32 min_done, lookup_done, wifi_done, exposure_lock;
static u32 read_logged, menu_logged;
static u32 view_base;

static struct Modules read_maps(void);
static i32 children_hook(struct Node *parent, struct Node ***children, i32 *count);

/* Sony's stock exposure definitions have up to seven rows. */
#define MAX_ROWS 7
#define MAX_PAGES 24
static struct { struct Node *parent; struct Node *children[MAX_ROWS]; } exposure[MAX_PAGES];

/* Tab 1 is expanded to twelve pages with a new anonymous page table.  The
   static page table is never extended in place: viewUnified2+0xc2ada4 is the
   first slot of the adjacent SetupUSBConnection array. */
static struct Node *tab1_pages[12];
static struct Node *page2_children[3];
static struct Node *exposure6[6];
static struct Node page2;
static u32 tab1_done, tab1_failed;

struct ExposureRows {
    struct Node *ev, *iso, *meter, *face, *step;
};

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

static char *put_dec2(char *p, u32 value)
{
    char tens = '0';
    while (value >= 10) {
        value -= 10;
        tens++;
    }
    *p++ = tens;
    *p++ = '0' + (char)value;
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

enum MenuEvent {
    INIT_ENTERED, LOOKUP_ENTERED, INIT_EXPOSURE, LOOKUP_EXPOSURE,
    NO_EV, BAD_COUNT, BAD_GETTER, BAD_LIST,
    MINSS_VPTR, MINSS_PROPS, ISO_PROPS, EV_PROPS, MINSS_OPTIONS,
    LATE_ORDER, LATE_OWNER, LATE_INIT, EARLY_APPLIED, LATE_APPLIED, NO_SPACE,
    TAB1_OWNER, TAB1_EXPANDED, GATE_INIT_TREE,
    GATE_TAB1_PAGE, GATE_MINSS, GATE_SPOT, GATE_AEL, GATE_STD,
    PAGE6_EARLY, PAGE6_LATE, PAGE7_EARLY, PAGE7_LATE, TAB1_ROLLBACK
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

static void log_exposure(enum MenuEvent event, const struct Node *parent,
                         const char *reason, int late)
{
    if (!first_menu_event(event))
        return;
    char message[144], *p = message;
    p = put_text(p, "exposure: parent=");
    p = put_hex(p, (u32)parent);
    p = put_text(p, " children=");
    p = put_hex(p, (u32)parent->children);
    p = put_text(p, " rows=");
    p = put_dec2(p, (u32)parent->count);
    p = put_text(p, " applied=");
    *p++ = (char)('0' + (event == EARLY_APPLIED || event == LATE_APPLIED));
    *p++ = ' ';
    p = put_text(p, late ? "lookup " : "init ");
    p = put_text(p, reason);
    p = put_text(p, " view_base=");
    if (!view_base)
        view_base = read_maps().view_base;
    p = put_hex(p, view_base);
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
    struct Config parsed = {0, 0, 2, 22};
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
}

static struct Modules read_maps(void)
{
    struct Modules found = {{0,0},{0,0},{0,0},0};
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

static u32 allocate_near(u32 site, u32 *branch)
{
    const u32 page = site & ~(PAGE_SIZE-1);
    for (u32 step = 0x10000; step < 0x1000000; step <<= 1) {
        for (u32 above = 0; above < 2; above++) {
            u32 hint = above ? page + step : page - step;
            u32 p = (u32)zvm_sys(192, hint, PAGE_SIZE, RW, MAP_PRIVATE_ANON, -1, 0);
            if (p >= 0xfffff001u)
                continue;
            *branch = make_branch(site, p);
            if (*branch)
                return p;
            CALL(91, p, PAGE_SIZE, 0);
        }
    }
    return 0;
}

struct Hook { u32 site, island, branch; };
static int stage_hook(struct Hook *out, u32 site, u32 replacement)
{
    u32 branch;
    u32 p = allocate_near(site, &branch);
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

static i32 backup_read_hook(u32 id, void *out)
{
    if (__atomic_load_n(&wifi_ready, __ATOMIC_ACQUIRE) && out) {
        u8 value;
        u32 bit;
        switch (id) {
        case WIFI_MENU: value = 1; bit = 1; break;
        case WLAN_B: value = (u8)config.wifi_b; bit = 2; break;
        case WLAN_C: value = (u8)config.wifi_c; bit = 4; break;
        default: return native_read(id, out);
        }
        *(u8 *)out = value;
        if (!(__atomic_fetch_or(&read_logged, bit, __ATOMIC_RELAXED) & bit))
            log_line(bit == 1 ? "wifi: menu attribute read\n" :
                     bit == 2 ? "wifi: GO attribute read\n" : "wifi: STA attribute read\n");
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

static i32 exposure_page_count(const struct Node *page)
{
    i32 count = page->count;
    /* The page manager may publish the verified five-row children array
       before the node's own count field.  Never write that guess back. */
    if (count < 5 && view_base && page->children &&
        (u32)page->children == view_base+EXPOSURE_CHILDREN)
        count = 5;
    return count;
}

static int find_exposure_rows(const struct Node *page, struct ExposureRows *rows)
{
    if (!page || !page->children)
        return 0;
    i32 count = exposure_page_count(page);
    if (count != 5 && count != 6)
        return 0;
    static const u32 offsets[] = {
        EXPOSURE_NODE, ISO_NODE, METERING_NODE, FACE_NODE, CUSTOM_STEP_NODE
    };
    struct Node **stock_rows[] = {&rows->ev, &rows->iso, &rows->meter, &rows->face, &rows->step};
    const struct Node *minss = (void *)(caution_base+MINSS_NODE);
    i32 stock_index = 0, have_minss = 0;
    for (i32 i = 0; i < count; i++) {
        struct Node *child = page->children[i];
        if (!child)
            return 0;
        if (count == 6 && !have_minss && (i == 2 || i == 5) && same_node(child, minss)) {
            have_minss = 1;
            continue;
        }
        if (stock_index == 5 ||
            !same_node(child, (void *)(caution_base+offsets[stock_index])))
            return 0;
        *stock_rows[stock_index++] = child;
    }
    return stock_index == 5;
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

/* Both stock init and lookup supply a fully initialized page here. */
static int init_fallback_minss(struct Node *page, struct Node *minss, i32 index)
{
    i32 order = 0, before = 0;
    if (page->depth < 1 || page->depth >= 64)
        return 0;
    for (i32 i = 0; i < page->count; i++) {
        const struct Node *child = page->children[i];
        if (child->parent != page || child->serial != i+1)
            return 0;
        if (child->order > 0 && child->order != ++order)
            return 0;
        if (i < index)
            before = order;
    }
    save_init_node(page);
    for (i32 i = 0; i < page->count; i++)
        save_init_node(page->children[i]);
    if (!save_init_tree(minss, 0)) {
        finish_menu_init(0);
        return -1;
    }
    i32 selected = page->sort;
    int ready = init_exposure_child(page, minss, index+1, before+1);
    finish_menu_init(!ready);
    if (!ready)
        return -1;
    if (selected > 0 && selected <= page->count)
        page->sort = selected + (selected > index);
    for (i32 i = index; i < page->count; i++) {
        struct Node *child = page->children[i];
        child->serial++;
        if (child->order > 0)
            child->order++;
    }
    return 1;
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
    log_line("exposure: tab1 gate failed; fallback=minss_only\n");
}

static int expand_tab1(struct Node *owner, int late)
{
    if (!tab1_owner(owner))
        return 0;
    if (tab1_done)
        return 1;
    if (tab1_failed)
        return 0;
    if (first_menu_event(TAB1_OWNER)) {
        char message[80], *p = message;
        p = put_text(p, "exposure: tab1 owner=");
        p = put_hex(p, (u32)owner);
        p = put_text(p, " matched pages=11\n");
        *p = 0;
        log_line(message);
    }
    struct Node *page6 = owner->children[5];
    struct ExposureRows rows;
    if (!build_page7(page6, &rows)) {
        tab1_fail();
        return 0;
    }
    if (owner->depth < 0 || owner->depth >= 63) {
        log_gate(GATE_TAB1_PAGE, "owner", "depth", owner);
        tab1_fail();
        return 0;
    }
    if (page6->depth < 1 || page6->depth >= 64) {
        log_gate(GATE_TAB1_PAGE, "page6", "depth", page6);
        if (!late || page6->depth != 0)
            tab1_fail();
        return 0;
    }

    /* Keep the stock pages and their selectable ordinals until all new
       subtrees have initialized successfully. */
    struct Node *minss = (void *)(caution_base+MINSS_NODE);
    struct Node *spot = (void *)(caution_base+SPOT_NODE);
    struct Node *step = rows.step;
    int have_minss = page6->count == 6 &&
        (page6->children[2] == minss || page6->children[5] == minss);
    if (!have_minss && page6->count != 5) {
        log_gate(GATE_INIT_TREE, "tab1", "subtree", page6);
        tab1_fail();
        return 0;
    }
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
    for (i32 i = 0; i < TAB1_PAGE_COUNT; i++)
        save_init_node(old[i]);
    for (i32 i = 0; i < page6->count; i++)
        if (page6->children[i] != step)
            save_init_node(page6->children[i]);
    if ((!have_minss && !save_init_tree(minss, 0)) ||
        !save_init_tree(spot, 0) || !save_init_tree(step, 0) ||
        !save_init_tree(page2_children[1], 0) || !save_init_tree(page2_children[2], 0)) {
        finish_menu_init(0); /* Preflight has not touched the live tree. */
        log_gate(GATE_INIT_TREE, "tab1", "subtree", page6);
        tab1_fail();
        return 0;
    }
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
    if ((!have_minss && !init_exposure_child(page6, minss, 3, iso_order+1)) ||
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
        page2.parent = (struct Node *)0;
        page2.depth = page2.sort = page2.order = page2.serial = page2.state = 0;
        if (first_menu_event(TAB1_ROLLBACK))
            log_line("exposure: page 7/12 init failed; tab1 restored\n");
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
    if (first_menu_event(late ? PAGE6_LATE : PAGE6_EARLY))
        log_line(late ? "exposure: page 6/12 assembled rows=6 lookup\n" :
                        "exposure: page 6/12 assembled rows=6 init\n");
    if (first_menu_event(late ? PAGE7_LATE : PAGE7_EARLY))
        log_line(late ? "exposure: page 7/12 assembled rows=3 lookup\n" :
                        "exposure: page 7/12 assembled rows=3 init\n");
    if (first_menu_event(TAB1_EXPANDED))
        log_line(late ? "exposure: tab1 expanded to 12 pages lookup\n" :
                        "exposure: tab1 expanded to 12 pages init\n");
    return 1;
}

enum FallbackTiming { BEFORE_INIT, AFTER_INIT, DURING_LOOKUP };

static void append_minss(struct Node *parent, enum FallbackTiming timing)
{
    if (!parent || !parent->children || parent->count < 1 || parent->count > 32)
        return;
    if (tab1_done)
        return;
    int late = timing == DURING_LOOKUP;
    const struct Node *iso = (void *)(caution_base + ISO_NODE);
    const struct Node *ev = (void *)(caution_base + EXPOSURE_NODE);
    struct Node *minss = (void *)(caution_base + MINSS_NODE);
    i32 iso_index = -1, ev_index = -1, complete = 1, present = 0;
    for (i32 i = 0; i < parent->count; i++) {
        const struct Node *child = parent->children[i];
        if (!child) {
            complete = 0;
            continue;
        }
        if (same_node(child, minss))
            present = 1;
        if (same_node(child, iso))
            iso_index = i;
        if (same_node(child, ev))
            ev_index = i;
    }
    if (iso_index < 0)
        return;
    const struct Node *meter = (void *)(caution_base+METERING_NODE);
    int exposure_order = parent->count >= 3 && ev_index == 0 && iso_index == 1 &&
                         parent->children[2] && same_node(parent->children[2], meter);
    if (exposure_order)
        log_exposure(late ? LOOKUP_EXPOSURE : INIT_EXPOSURE, parent, "matched=exposure_order", late);
    if (present)
        return;
    if (ev_index < 0) {
        log_exposure(NO_EV, parent, "skip=has_ev=0", late);
        return;
    }
    if (parent->count >= MAX_ROWS) {
        log_exposure(BAD_COUNT, parent, "skip=count", late);
        return;
    }
    if (!complete) {
        log_exposure(BAD_LIST, parent, "skip=missing_child", late);
        return;
    }
    /* getSubNode must describe the same array as the fields we modify.
       The base vtable can now dispatch through our gated lookup wrapper. */
    u32 getter = parent->vtable ? parent->vtable[CHILDREN_SLOT] : 0;
    if (getter != caution_base+STOCK_CHILDREN && getter != (u32)&children_hook) {
        log_exposure(BAD_GETTER, parent, "skip=vtable_getter", late);
        return;
    }
    if (minss->vtable != (const u32 *)(caution_base+MINSS_VTABLE)) {
        log_exposure(MINSS_VPTR, parent, "skip=minss_vtable", late);
        return;
    }
    if (minss->properties != (const void *)(caution_base+MINSS_PROPERTIES)) {
        log_exposure(MINSS_PROPS, parent, "skip=minss_properties", late);
        return;
    }
    if (!iso->properties) {
        log_exposure(ISO_PROPS, parent, "skip=iso_properties", late);
        return;
    }
    if (!ev->properties) {
        log_exposure(EV_PROPS, parent, "skip=ev_properties", late);
        return;
    }
    if (!minss->children || minss->count < 1 || minss->count > 32) {
        log_exposure(MINSS_OPTIONS, parent, "skip=minss_options", late);
        return;
    }
    if (late && !exposure_order) {
        log_exposure(LATE_ORDER, parent, "skip=late_page_order", late);
        return;
    }
    if (timing != BEFORE_INIT && minss->parent) {
        log_exposure(LATE_OWNER, parent, "skip=minss_owned", late);
        return;
    }
    for (u32 i = 0; i < MAX_PAGES; i++) {
        if (!exposure[i].parent) {
            i32 count = parent->count;
            if (late)
                iso_index = count - 1;
            if (timing != BEFORE_INIT) {
                int initialized = init_fallback_minss(parent, minss, iso_index+1);
                if (initialized <= 0) {
                    log_exposure(LATE_INIT, parent, initialized ? "skip=late_native_init" :
                                 "skip=page_init_state", late);
                    return;
                }
            }
            for (i32 j = 0; j < count; j++)
                exposure[i].children[j + (j > iso_index)] = parent->children[j];
            exposure[i].children[iso_index+1] = minss;
            exposure[i].parent = parent;
            log_exposure(late ? LATE_APPLIED : EARLY_APPLIED, parent, "inserted", late);
            parent->children = exposure[i].children;
            parent->count = count+1;
            return;
        }
    }
    log_exposure(NO_SPACE, parent, "skip=capacity", late);
}

static i32 node_init_hook(struct Node *self, struct Node **all, i32 count, i32 depth)
{
    /* Native init supplies parent links, clones and all selection ordinals. */
    if (first_menu_event(INIT_ENTERED))
        log_line("exposure: init entered\n");
    u32 unlocked = 0;
    if (__atomic_compare_exchange_n(&exposure_lock, &unlocked, 1, 0,
                                    __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
        if (!tab1_done && !tab1_failed && self->count == TAB1_PAGE_COUNT) {
            if (!view_base)
                refresh_view();
            if (tab1_owner(self)) {
                i32 ready = native_init(self, all, count, depth);
                if (!ready) {
                    log_gate(GATE_INIT_TREE, "tab1", "stock_init", self);
                    tab1_fail();
                } else if (!expand_tab1(self, 0)) {
                    append_minss((struct Node *)(view_base+TAB1_PAGE_EXPOSURE), AFTER_INIT);
                }
                __atomic_store_n(&exposure_lock, 0, __ATOMIC_RELEASE);
                return ready;
            }
        }
        append_minss(self, BEFORE_INIT);
        __atomic_store_n(&exposure_lock, 0, __ATOMIC_RELEASE);
    }
    return native_init(self, all, count, depth);
}

static i32 children_hook(struct Node *parent, struct Node ***children, i32 *count)
{
    if (first_menu_event(LOOKUP_ENTERED))
        log_line("exposure: lookup entered\n");
    u32 unlocked = 0;
    if (__atomic_compare_exchange_n(&exposure_lock, &unlocked, 1, 0,
                                    __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
        if (!tab1_done && !tab1_failed && parent->count == TAB1_PAGE_COUNT) {
            if (!view_base)
                refresh_view();
            if (tab1_owner(parent))
                expand_tab1(parent, 1);
        }
        append_minss(parent, DURING_LOOKUP);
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
    log_line("exposure: lookup hook ready\n");
}

static void try_install(struct Modules m, int deferred)
{
    if (!view_base && m.view_base)
        view_base = m.view_base;
    if (config.exposure && !min_done && m.caution.base && node_pages_ready(m.caution.base)) {
        static const u8 original[] = {0x2d,0xe9,0xf0,0x4f,0x87,0xb0,0x00,0xaf,0x99,0x46,0x00,0x23};
        struct Hook h;
        min_done = 1;
        if (has_span(m.caution, INIT_VA, sizeof(original)) &&
            equal((void *)(m.caution.base+INIT_VA), original, sizeof(original)) &&
            stage_hook(&h, m.caution.base+INIT_VA, (u32)&node_init_hook)) {
            caution_base = m.caution.base;
            native_init = (InitFn)((h.island + 8) | 1);
            if (enable_hook(h)) {
                log_line(deferred ? "exposure: native init hook ready (deferred)\n" :
                                    "exposure: native init hook ready (DT_INIT)\n");
            } else {
                lookup_done = 1;
                log_line("exposure: could not install native init branch\n");
            }
        } else {
            lookup_done = 1;
            log_line("exposure: native byte gate or branch staging failed\n");
        }
    }
    if (config.exposure && min_done && !lookup_done)
        prepare_lookup(m);
    if (config.wifi_5g && !wifi_done && m.caution.base) {
        volatile u8 *menu = (u8 *)(m.caution.base+WIFI_VA);
        wifi_done = 1;
        if (has_span(m.caution, WIFI_VA-16, 24) && patch_wifi(menu)) {
            __atomic_store_n(&wifi_ready, 1, __ATOMIC_RELEASE);
            log_line("wifi: native reader and RAM menu byte ready\n");
        } else {
            log_line("wifi: patch skipped; native reads retained\n");
        }
    }
}

static int pending(void)
{
    return (config.exposure && !lookup_done) || (config.wifi_5g && !wifi_done);
}

void zvm_worker(void)
{
    static const i32 pause[2] = {0, 50000000};
    for (u32 i = 0; i < 100 && pending(); i++) {
        CALL(162, pause, 0, 0);
        try_install(read_maps(), 1);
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
        return; /* Both optional modules default off. */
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
    try_install(initial, 0);
    if (pending()) {
        const u32 stack = (u32)zvm_sys(192, 0, 0x8000, RW, MAP_PRIVATE_ANON, -1, 0);
        if (stack >= 0xfffff001u || zvm_clone((void *)(stack+0x8000)) < 0) {
            if (stack < 0xfffff001u)
                CALL(91, stack, 0x8000, 0);
            log_line("startup: deferred worker unavailable\n");
        }
    }
}
