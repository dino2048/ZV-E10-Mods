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

/* Sony's stock exposure definitions have up to seven rows. */
#define MAX_ROWS 7
#define MAX_PAGES 24
static struct { struct Node *parent; struct Node *children[MAX_ROWS]; } exposure[MAX_PAGES];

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
    LATE_ORDER, LATE_OWNER, LATE_INIT, EARLY_APPLIED, LATE_APPLIED, NO_SPACE
};

static int first_menu_event(enum MenuEvent event)
{
    u32 bit = 1u << event;
    return !(__atomic_fetch_or(&menu_logged, bit, __ATOMIC_RELAXED) & bit);
}

static void log_exposure(enum MenuEvent event, const struct Node *parent,
                        const char *reason, int late)
{
    if (!first_menu_event(event))
        return;
    static const char prefix[] = "min_ss: parent=00000000 children=00000000 rows=00 applied=0 ";
    char message[144];
    for (u32 i = 0; i < sizeof(prefix)-1; i++)
        message[i] = prefix[i];
    static const char digits[] = "0123456789abcdef";
    u32 node = (u32)parent, children = (u32)parent->children;
    for (u32 i = 0; i < 8; i++) {
        message[22-i] = digits[node & 15];
        message[40-i] = digits[children & 15];
        node >>= 4;
        children >>= 4;
    }
    u32 count = parent->count;
    message[47] = '0' + count / 10;
    message[48] = '0' + count % 10;
    message[58] = '0' + (event == EARLY_APPLIED || event == LATE_APPLIED);
    u32 n = sizeof(prefix)-1;
    const char *source = late ? "lookup " : "init ";
    while (*source)
        message[n++] = *source++;
    while (*reason)
        message[n++] = *reason++;
    static const char view_label[] = " view_base=";
    for (u32 i = 0; i < sizeof(view_label)-1; i++)
        message[n++] = view_label[i];
    if (!view_base)
        view_base = read_maps().view_base;
    for (int shift = 28; shift >= 0; shift -= 4)
        message[n++] = digits[(view_base >> shift) & 15];
    message[n++] = '\n';
    message[n] = 0;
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
            if (key == 6 && equal(input, "min_ss", 6) && v < 2) {
                bit = 1; parsed.min_ss = v;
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
    static const u32 addresses[] = {MINSS_NODE, ISO_NODE, EXPOSURE_NODE, METERING_NODE, MINSS_VTABLE};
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

static i32 children_hook(struct Node *parent, struct Node ***children, i32 *count);

static int init_late_minss(struct Node *parent, struct Node *minss)
{
    /* Existing siblings can have cached indexes and selection state. Keep
       those fields and append at the end only after a complete stock init. */
    i32 order = 0;
    if (parent->depth < 1 || parent->depth >= 64)
        return 0;
    for (i32 i = 0; i < parent->count; i++) {
        const struct Node *child = parent->children[i];
        if (child->parent != parent || child->serial != i+1 ||
            (child->state && child->order != ++order))
            return 0;
    }
    minss->parent = parent;
    minss->sort = -1;
    minss->order = order + 1;
    minss->serial = parent->count + 1;
    minss->state = 1;
    if (native_init(minss, (struct Node **)0, 0, parent->depth+1))
        return 1;
    minss->parent = (struct Node *)0;
    minss->state = 0;
    return -1;
}

static void append_minss(struct Node *parent, int late)
{
    if (!parent || !parent->children || parent->count < 1 || parent->count > 32)
        return;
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
    if (late && minss->parent) {
        log_exposure(LATE_OWNER, parent, "skip=minss_owned", late);
        return;
    }
    for (u32 i = 0; i < MAX_PAGES; i++) {
        if (!exposure[i].parent) {
            i32 count = parent->count;
            if (late) {
                int initialized = init_late_minss(parent, minss);
                if (initialized <= 0) {
                    log_exposure(LATE_INIT, parent, initialized ? "skip=late_native_init" :
                                 "skip=page_init_state", late);
                    return;
                }
                iso_index = count - 1;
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
        log_line("min_ss: init entered\n");
    u32 unlocked = 0;
    if (__atomic_compare_exchange_n(&exposure_lock, &unlocked, 1, 0,
                                    __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
        append_minss(self, 0);
        __atomic_store_n(&exposure_lock, 0, __ATOMIC_RELEASE);
    }
    return native_init(self, all, count, depth);
}

static i32 children_hook(struct Node *parent, struct Node ***children, i32 *count)
{
    if (first_menu_event(LOOKUP_ENTERED))
        log_line("min_ss: lookup entered\n");
    u32 unlocked = 0;
    if (__atomic_compare_exchange_n(&exposure_lock, &unlocked, 1, 0,
                                    __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) {
        append_minss(parent, 1);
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
        log_line("min_ss: lookup slot gate failed\n");
        return;
    }
    log_line("min_ss: lookup hook ready\n");
}

static void try_install(struct Modules m, int deferred)
{
    if (config.min_ss && !min_done && m.caution.base && node_pages_ready(m.caution.base)) {
        static const u8 original[] = {0x2d,0xe9,0xf0,0x4f,0x87,0xb0,0x00,0xaf,0x99,0x46,0x00,0x23};
        struct Hook h;
        min_done = 1;
        if (has_span(m.caution, INIT_VA, sizeof(original)) &&
            equal((void *)(m.caution.base+INIT_VA), original, sizeof(original)) &&
            stage_hook(&h, m.caution.base+INIT_VA, (u32)&node_init_hook)) {
            caution_base = m.caution.base;
            native_init = (InitFn)((h.island + 8) | 1);
            if (enable_hook(h)) {
                log_line(deferred ? "min_ss: native init hook ready (deferred)\n" :
                                    "min_ss: native init hook ready (DT_INIT)\n");
            } else {
                lookup_done = 1;
                log_line("min_ss: could not install native init branch\n");
            }
        } else {
            lookup_done = 1;
            log_line("min_ss: native byte gate or branch staging failed\n");
        }
    }
    if (config.min_ss && min_done && !lookup_done)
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
    return (config.min_ss && !lookup_done) || (config.wifi_5g && !wifi_done);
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
