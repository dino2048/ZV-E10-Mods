"""Execute the real preload and gated native ARM snippets in Unicorn."""
import argparse
import os
from pathlib import Path
import struct
import sys
import unittest

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R7, UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from build import check_elf, run, tool

PRELOAD, CAUTION, BACKUP, OBJ = 0x20000000, 0x30000000, 0x41000000, 0x50000000
VIEW, WLAN, VIEW6, VIEW4 = 0x53000000, 0x55000000, 0x57000000, 0x59000000
STACK = 0x70010000
RETURN = 0x70000000
SCRATCH = 0x70020000
INIT, BACKUP_READ, WIFI = 0xB8E83C, 0x1204, 0xD778E4
BASE_VT, SUBNODE = CAUTION+0xFAB968, CAUTION+0xB8E7DD
ISO, EV, METER, MINSS_NODE = (CAUTION+n for n in (0x10E7D54,0x10EA7D8,0x10E818C,0x10E81B4))
MINSS_VT, MINSS_PROPS = BASE_VT, CAUTION+0x1110178
MINSS_PROPERTY_LIST = CAUTION+0xE0964C
FACE, STEP, SPOT, AEL, STD = (CAUTION+n for n in
    (0x10EA328, 0x10EC0B0, 0x10E8E10, 0x10EB110, 0x10EA8C8))
SOFTSKIN, AWB_LOCK, AWB_LOCK_PROPS = (CAUTION+n for n in (0x10EB8E0, 0x10EA5D0, 0x10EF754))
SOFTSKIN_PAGE, SOFTSKIN_ROWS = VIEW+0xDB0C0C, VIEW+0xC3128C
AWB_LOCK_SUPPORT_VA = 0x1C1804
AEL_VT = CAUTION+0xFB2C28
SPOT_PROPS, AEL_PROPS, STD_PROPS = (CAUTION+n for n in (0x10F069C, 0x110B574, 0x11275A4))
ISO_VT = CAUTION+0xFB2798
MFNR_VT = CAUTION+0xFACB80
ISO_AUTO_VT = CAUTION+0xFB2D38
ISO_RK_TABLE = CAUTION+0x10A280C
ISO_TYPE24_TABLE = CAUTION+0x109224C
ISO_TYPE24_COUNT_VA = CAUTION+0x10A469C
ISO_AUTO_NODE = CAUTION+0x10FEC5C
MFNR_OBJ = CAUTION+0x10FEAB4
MFNR_DEFAULT_TABLE = CAUTION+0x109C3EC
MFNR_TYPE14_TABLE = CAUTION+0x10931BC
MFNR_TYPE14_COUNT_VA = CAUTION+0x10949DC
MFNR_AUTO_OPTION = CAUTION+0x10FC2CC
MFNR_HIGH_51200_OPTION = CAUTION+0x10EF71C
ISO_SRNUM_WRAPPER = CAUTION+0xB8E0D7
ISO_SUBITEM_WRAPPER = CAUTION+0xB8E0CB
ISO_SELECTED_WRAPPER = CAUTION+0xB8E0E3
ISO_GETID_SRNUM = CAUTION+0xB8E1A9
ISO_ANCHORS_V4 = (0x250ece, 0x250f8a, 0x251116, 0x251db2, 0x251e90,
                  0x252854, 0x2528ce)
ISO_SRNUM2_MFNR_V4 = (0x2528ce,)
ISO_GENERIC_V2 = (0x6a3efa, 0x870fa8, 0x870a76)
ISO_GENERIC_V4 = (0x25129e,)
VIEW6_FILE = None
TAB1, PAGE6, FLASH, P6ROWS = VIEW+0xC2AD78, VIEW+0xDB1DF8, VIEW+0xDB036C, VIEW+0xC2B644
TAB1_NODES = (0xDB02A4, 0xDB02CC, 0xDB02F4, 0xDB1328, 0xDB0344, 0xDB1DF8,
              0xDB036C, 0xDB26B8, 0xDB0C0C, 0xDB5698, 0xDB3768)
NATIVE_INIT = bytes.fromhex("2d e9 f0 4f 87 b0 00 af 99 46 00 23")
NATIVE_BACKUP = bytes.fromhex("80 b5 84 b0 02 af 07 f1 08 03 4f f0 ff 32")
B, C, MENU = 0x00A5000B, 0x00A5000C, 0x01071C54
ENABLED = b"exposure=1\nwifi_5g=1\nwifi_b=13\nwifi_c=24\n"
FIXTURE_VERSION = b"30110_05.2025031501\n"


def load(u, base, data):
    hdr = struct.unpack_from("<16sHHIIIIIHHHHHH", data)
    ph = [struct.unpack_from("<8I", data, hdr[5]+i*hdr[9]) for i in range(hdr[10])]
    end = max(p[2]+p[5] for p in ph if p[0] == 1)
    top = (end + 4095) & ~4095
    u.mem_map(base, top)
    for kind, offset, va, _, size, _, _, _ in ph:
        if kind == 1 and size:
            u.mem_write(base+va, data[offset:offset+size])
    return next((p[4] for p in ph if p[0] == 1 and p[2] == 0), top)


class Replay:
    def __init__(self, config=ENABLED, comm=b"im.elf\n", version=None,
                 late=False, old_wifi=False):
        self.u = u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.config = config
        self.late = late
        self.fds = {}
        self.requests = []
        self.original_reads = []
        self.stock_value = 0x63
        self.stock_status = 0xfffffff9
        self.clones = []
        self.fail_protect = None
        self.fail_cache = None
        self.fail_mmap = False
        self.mmap_only_hint = None
        self.fail_mincore = None
        self.pause_count = 0
        self.symbols = {}
        for line in run(tool("nm"), ROOT / "build/libzvm_preload.so").splitlines():
            address, _, name = line.split()
            self.symbols[name] = PRELOAD + int(address, 16)
        preload, init = check_elf(ROOT / "build/libzvm_preload.so")
        self.init = PRELOAD+init
        load(u, PRELOAD, preload)
        caution = load(u, CAUTION, (MINSS / "CautionConfig.so").read_bytes())
        backup = load(u, BACKUP, (FIXTURES / "libbackup.so").read_bytes())
        obj = load(u, OBJ, (MINSS / "libObj.so").read_bytes())
        view = load(u, VIEW, (VIEWS / "viewUnified2.so").read_bytes())
        load(u, VIEW6, VIEW6_FILE.read_bytes())
        view4 = load(u, VIEW4, (VIEWS / "viewUnified4.so").read_bytes())
        load(u, WLAN, (FIXTURES / "libWlanResource.so").read_bytes())
        self.maps = b"".join(f"{base:08x}-{(base+size+4095)&~4095:08x} r-xp 00000000 00:01 5 /usr/lib/{name}\n".encode()
                             for base, size, name in ((CAUTION,caution,"CautionConfig.so"),
                                 (BACKUP,backup,"libbackup.so"), (OBJ,obj,"libObj.so"),
                                 (VIEW,view,"viewUnified2.so"), (VIEW4,view4,"viewUnified4.so")))
        self.maps += (f"{CAUTION+0xF97000:08x}-{CAUTION+0x10EA000:08x} rw-p 00f8f000 "
                      "00:01 5 /usr/lib/CautionConfig.so\n").encode()
        self.paths = {"/proc/self/maps": self.maps, "/proc/self/comm": comm,
                      "/version.txt": FIXTURE_VERSION if version is None else version,
                      "/tmp/zvm_mod.log": b""}
        if config is not None:
            self.paths["/setting/zvm/zvm.cfg"] = config
        u.mem_map(RETURN, 0x30000)
        u.mem_write(CAUTION+WIFI, bytes([0x1b if old_wifi else 0x20]))
        u.hook_add(UC_HOOK_INTR, self.syscall)
        u.hook_add(UC_HOOK_CODE, self.stock_backup, begin=BACKUP+0xDA8, end=BACKUP+0xDA8)
        # Supply the three JUMP_SLOT relocations and the wrapper's flag
        # pointer. The actual ARM PLT and C++ status translation execute.
        backup_got, flags_got = ((0x13D99B0, 0x13DEB28) if b"05." in FIXTURE_VERSION else
                                 (0x13D99F8, 0x13DEB70))
        self.put(OBJ+backup_got, (BACKUP+BACKUP_READ)|1)
        self.put(OBJ+flags_got, SCRATCH+0x200)
        self.put(VIEW+0xC1AF78, (OBJ+0x168320)|1)
        self.put(WLAN+0x8208, (BACKUP+BACKUP_READ)|1)
        self.put(BASE_VT+0xec, CAUTION+0xB8E803, SUBNODE,
                 CAUTION+0xB8E80B, CAUTION+INIT+1)
        u.hook_add(UC_HOOK_CODE, self.return_to_lr, begin=WLAN+0x2418, end=WLAN+0x2418)
        assert u.mem_read(CAUTION+INIT, len(NATIVE_INIT)) == NATIVE_INIT
        assert u.mem_read(BACKUP+BACKUP_READ, len(NATIVE_BACKUP)) == NATIVE_BACKUP

    def word(self, addr):
        return struct.unpack("<I", self.u.mem_read(addr,4))[0]

    def put(self, addr, *values):
        self.u.mem_write(addr, struct.pack(f"<{len(values)}I", *values))

    def syscall(self, u, interrupt, _):
        assert interrupt == 2
        n = u.reg_read(UC_ARM_REG_R7)
        a,b,c,d,e,f = (u.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                              UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5))
        self.requests.append((n,a,b,c))
        if n == 5:
            path = bytes(u.mem_read(a,128)).split(b"\0",1)[0].decode()
            if path not in self.paths:
                result = -2
            else:
                result = next(i for i in range(10,100) if i not in self.fds)
                self.fds[result] = [path,0]
        elif n == 3:
            path, pos = self.fds[a]
            data = self.paths[path]
            if self.late and path == "/proc/self/maps":
                data = b"\n".join(line for line in data.split(b"\n") if b"CautionConfig.so" not in line)
            part = data[pos:pos+c]
            if part:
                u.mem_write(b,part)
            self.fds[a][1] += len(part)
            result = len(part)
        elif n == 4:
            path, _ = self.fds[a]
            assert path == "/tmp/zvm_mod.log"
            self.paths[path] += bytes(u.mem_read(b,c))
            result = c
        elif n == 6:
            del self.fds[a]
            result = 0
        elif n == 192:
            if self.fail_mmap:
                u.reg_write(UC_ARM_REG_R0, 0xfffffff4)  # -ENOMEM
                return
            result = a if a and self.mmap_only_hint in (None, a) else 0x60000000
            # Linux mmap treats the nonzero address as a hint, never MAP_FIXED.
            while any(lo < result+b and result <= hi for lo,hi,_ in u.mem_regions()):
                result += 4096
            u.mem_map(result,b,c)
        elif n == 125:
            result = -1 if (a,c) == self.fail_protect else 0
            if not result:
                u.mem_protect(a,b,c)
        elif n == 91:
            u.mem_unmap(a,b)
            result = 0
        elif n == 0xF0002:
            result = -1 if a == self.fail_cache else 0
            u.ctl_remove_cache(a,b)
        elif n == 120:
            self.clones.append((a,b))
            result = 123
        elif n == 162:
            self.pause_count += 1
            result = 0
        elif n == 219:
            present = any(lo <= a and a+b-1 <= hi for lo,hi,_ in u.mem_regions())
            result = 0 if present and a != self.fail_mincore else -12
        else:
            raise AssertionError((n,a,b,c,d,e,f))
        u.reg_write(UC_ARM_REG_R0, result & 0xffffffff)

    def stock_backup(self, u, address, size, data):
        sp = u.reg_read(UC_ARM_REG_SP)
        key,out = self.word(sp),self.word(sp+4)
        self.original_reads.append(key)
        self.put(u.reg_read(UC_ARM_REG_R0), self.stock_status)
        if out:
            u.mem_write(out,bytes([self.stock_value]))
        u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))

    def return_to_lr(self, u, address, size, data):
        u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR))

    def call(self, entry, *args, stop=RETURN):
        u = self.u
        u.reg_write(UC_ARM_REG_SP,STACK)
        u.reg_write(UC_ARM_REG_LR,RETURN|1)
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3),args):
            u.reg_write(reg,value)
        u.emu_start(entry,stop,count=5000000)
        assert u.reg_read(UC_ARM_REG_PC) == stop
        if stop == RETURN:
            assert u.reg_read(UC_ARM_REG_SP) == STACK
        return u.reg_read(UC_ARM_REG_R0)

    def read(self,key,result,value):
        self.u.mem_write(SCRATCH,b"\xa5"*4)
        assert self.call((BACKUP+BACKUP_READ)|1,key,SCRATCH) == result
        assert self.u.mem_read(SCRATCH,4) == bytes([value,0xa5,0xa5,0xa5])


def prepare_exposure_tree(arm, late=False):
    """Synthesize the runtime Tab 1 shape: eleven page nodes, an eleven-page
    table and the stock five-row 6/11 Exposure page."""
    stub1, stub0, stubself = SCRATCH+0x1000, SCRATCH+0x1008, SCRATCH+0x1010
    arm.u.mem_write(stub1, bytes.fromhex("01 20 70 47"))
    arm.u.mem_write(stub0, bytes.fromhex("00 20 70 47"))
    arm.u.mem_write(stubself, bytes.fromhex("70 47"))
    for table in (BASE_VT, CAUTION+0xFB2C28):
        for off, entry in ((0x28, stub0), (0x8c, stub1), (0x94, stub1),
                           (0xac, stub1), (0xb8, stub1), (0xfc, stub1),
                           (0xe4, stubself)):
            arm.put(table+off, entry|1)
    # Unicorn does not apply CautionConfig's RELATIVE vtable slots.
    arm.put(CAUTION+0xFB2C28+0xf0, CAUTION+0xB8E7DD)
    arm.put(CAUTION+0xFB2C28+0xf8, CAUTION+INIT+1)

    def node(address, vtable, properties, children=0, count=0,
             parent=0, depth=0, sort=0, order=0, serial=0, state=0):
        arm.put(address, vtable, children, count, properties, parent,
                depth, sort, order, serial, state)

    leaf = SCRATCH+0x2000
    for i in range(12):
        node(leaf+i*0x40, BASE_VT, 0x2000+i)
    options = (SCRATCH+0x3000, SCRATCH+0x3040, SCRATCH+0x3080, SCRATCH+0x30C0)
    arm.put(options[0], leaf)
    arm.put(options[1], leaf+0x40, leaf+0x80)
    arm.put(options[2], leaf+0xC0, leaf+0x100, leaf+0x140)
    page1 = SCRATCH+0x3200
    node(page1, BASE_VT, 0x3200)
    arm.put(options[3], page1)

    rows = (EV, ISO, METER, FACE, STEP)
    for i, address in enumerate(rows):
        node(address, BASE_VT, 0x100+i)
    arm.put(MINSS_PROPS, MINSS_PROPERTY_LIST, 8)  # Observed on the camera.
    node(MINSS_NODE, BASE_VT, MINSS_PROPS, options[0], 1)
    node(SPOT, BASE_VT, SPOT_PROPS, options[1], 2)
    node(AEL, CAUTION+0xFB2C28, AEL_PROPS, options[2], 3)
    node(STD, BASE_VT, STD_PROPS, options[3], 1)

    node(PAGE6, BASE_VT, SCRATCH+0x800, P6ROWS, 5)
    arm.put(P6ROWS, *rows)
    owner = SCRATCH+0x400
    node(owner, BASE_VT, 0x700, TAB1, 11, depth=2 if late else 0)
    for i, vma in enumerate(TAB1_NODES):
        address = VIEW+vma
        if address not in (PAGE6, FLASH):
            node(address, BASE_VT, 0x500+i)
        arm.put(TAB1+4*i, address)
    node(FLASH, BASE_VT, 0x600)
    if late:
        for i, vma in enumerate(TAB1_NODES):
            address = VIEW+vma
            arm.put(address+16, owner, 3, 0xffffffff, i+1, i+1, 1)
        for i, address in enumerate(rows):
            arm.put(address+16, PAGE6, 4, 0xffffffff, i+1, i+1, 1)
    return owner


def prepare_my_menu_scan(arm, owner):
    """Bind the stock candidate builder and the widget's initial selection."""
    for table in (BASE_VT, AEL_VT):
        for slot, offset in ((0x14, 0xB8E030), (0x20, 0xB8E0CA),
                             (0x34, 0xB8E15E), (0x5c, 0xB8EA28)):
            arm.put(table+slot, (CAUTION+offset)|1)
    for got, offset in ((0x10338D4, 0xB8ED46), (0x1034424, 0xB8ED7E),
                        (0x1038B20, 0xB8EE0E)):
        arm.put(CAUTION+got, (CAUTION+offset)|1)

    for i, (row, properties, entries) in enumerate((
            (EV, 0xF3C580, 9), (ISO, 0xE08404, 13),
            (METER, 0xE19850, 9), (FACE, 0xDE881C, 8), (SPOT, 0xDE9710, 8),
            (STEP, 0xE4063C, 7), (AEL, 0xDFD280, 7), (STD, 0xE4AADC, 8))):
        address = arm.word(row+12)
        if address < CAUTION:
            address = SCRATCH+0x3400+8*i
            arm.put(row+12, address)
        arm.put(address, CAUTION+properties, entries-1)
    # Four synthetic Flash candidates provide a valid pre-expansion saved row.
    # The final page also carries a candidate so truncation at 11 is observable.
    rows = [SCRATCH+0x3800+40*i for i in range(5)]
    last = VIEW+TAB1_NODES[-1]
    for i, row in enumerate(rows):
        arm.put(row, BASE_VT, 0, 0, arm.word(EV+12), FLASH if i < 4 else last,
                4, 0xffffffff, i+1 if i < 4 else 1, i+1 if i < 4 else 1, 1)
    arm.put(SCRATCH+0x3900, *rows)
    arm.put(FLASH+4, SCRATCH+0x3900, 4)
    arm.put(last+4, SCRATCH+0x3910, 1)

    root, model, proc = SCRATCH+0x3500, SCRATCH+0x3600, SCRATCH+0x3700
    widget = SCRATCH+0x8000
    arm.put(root, BASE_VT, root+40, 1, 0)
    arm.put(root+40, owner)
    arm.put(owner+12, 0, root, 2, 0xffffffff, 1, 1, 1)
    arm.put(proc, proc+4)
    arm.put(proc+4+0x34, (SCRATCH+0x1008)|1)  # Model reports no grayed-out rows.
    arm.put(widget+0x7034, 0)  # PAS_MyMenuListTab Add Item mode.
    arm.put(widget+0x7048, model)
    for got in (0xC1D424, 0xC21F70):
        arm.put(VIEW+got, VIEW+arm.word(VIEW+got))
    for slot in (0x10, 0x14, 0x18, 0x2c, 0x30):
        address = VIEW+0xBB0578+slot
        arm.put(address, VIEW+arm.word(address))

    heap = 0x78000000
    arm.u.mem_map(heap, 0x10000)
    saved_position = bytearray(b"\x00\x00")
    registrations = []

    def native_support(u, address, size, _):
        nonlocal heap
        a, b, c = (u.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        offset = address-VIEW
        if offset in (0x186CA8, 0x186CAC):
            u.reg_write(UC_ARM_REG_R0, heap)
            heap += (a+7) & ~7
        elif offset == 0x189454:
            u.mem_write(a, bytes([b])*c)
        elif offset == 0x1884B4:
            u.mem_write(b, bytes(saved_position))
            u.reg_write(UC_ARM_REG_R0, 0)
        elif offset == 0x5BCF70:
            # Capture the real builder's map input before stubbing map insertion.
            registrations.append(struct.unpack("<4I", u.mem_read(c, 16)))
            arm.put(a, 0, 0)
        elif offset == 0x1888F4:
            raise AssertionError("native My Menu selection raised std::out_of_range")
        arm.return_to_lr(u, address, size, None)

    for offset in (0x186CA8, 0x186CAC, 0x189454, 0x1884B4, 0x1884C0, 0x1884C4,
                   0x188140, 0x1888F4, 0x5BCF70, 0x18A010):
        arm.u.hook_add(UC_HOOK_CODE, native_support, begin=VIEW+offset, end=VIEW+offset)
    arm.call((VIEW+0x5BCD7C)|1, model)
    arm.call((VIEW+0x5BD000)|1, model, root, proc)
    return model, widget, saved_position, registrations


def mfnr_tree(arm):
    prepare_exposure_tree(arm)
    for vt in (ISO_VT, MFNR_VT, ISO_AUTO_VT):
        arm.u.mem_write(vt, bytes(arm.u.mem_read(BASE_VT, 0x100)))
    for slot, target in ((0x20, 0xB8E0CB), (0x24, 0xB8E0D7),
                         (0x28, 0xB8E0E3), (0x38, 0xB8E1A9)):
        arm.put(ISO_VT+slot, CAUTION+target)
    opts = SCRATCH+0x5000
    auto_opts = SCRATCH+0x5100
    mf_leaves = [SCRATCH+0x6000+40*i for i in range(40)]
    auto_leaves = [SCRATCH+0x7000+40*i for i in range(28)]
    iso_leaves = [SCRATCH+0x7800+40*i for i in range(28)]
    rk_leaves = [SCRATCH+0xB000+40*i for i in range(33)]
    for i, node in enumerate(mf_leaves):
        arm.put(node, BASE_VT, 0, 0, 0x1000+i)
    for i, node in enumerate(auto_leaves):
        arm.put(node, BASE_VT, 0, 0, 0x1100+i)
    for i, node in enumerate(iso_leaves):
        arm.put(node, BASE_VT, 0, 0, 0x1200+i)
    for i, node in enumerate(rk_leaves):
        arm.put(node, BASE_VT, 0, 0, 0x1300+i)
    arm.put(MFNR_AUTO_OPTION, BASE_VT, 0, 0, 0x1400)
    arm.put(MFNR_HIGH_51200_OPTION, BASE_VT, 0, 0, 0x1401)
    type14_leaves = [MFNR_AUTO_OPTION] + mf_leaves[:20] + [MFNR_HIGH_51200_OPTION]
    arm.put(opts, *mf_leaves)
    arm.put(auto_opts, *auto_leaves)
    arm.put(MFNR_DEFAULT_TABLE, *mf_leaves)
    arm.put(MFNR_TYPE14_TABLE, *type14_leaves)
    arm.put(MFNR_TYPE14_COUNT_VA, 22)
    arm.put(MFNR_OBJ, MFNR_VT, MFNR_DEFAULT_TABLE, 40, 0x7000)
    arm.put(ISO_AUTO_NODE, ISO_AUTO_VT, auto_opts, 28, 0x7100)
    arm.put(ISO_TYPE24_TABLE, MFNR_OBJ, ISO_AUTO_NODE, *iso_leaves)
    arm.put(ISO_RK_TABLE, ISO_AUTO_NODE, *rk_leaves)
    arm.put(ISO_TYPE24_COUNT_VA, 30)
    arm.put(CAUTION+0x1099B64, 34)
    arm.put(ISO, ISO_VT, ISO_RK_TABLE, 34)
    return {"nr": MFNR_OBJ, "type24": ISO_TYPE24_TABLE, "auto": ISO_AUTO_NODE,
            "rk": ISO_RK_TABLE, "opts": opts, "auto_opts": auto_opts,
            "default": MFNR_DEFAULT_TABLE, "type14": MFNR_TYPE14_TABLE,
            "type14_leaves": type14_leaves,
            "mf_leaves": mf_leaves, "auto_leaves": auto_leaves,
            "iso_leaves": iso_leaves, "rk_leaves": rk_leaves}


def make_clone_node(arm, tree, sort=2, base=0x4000):
    """Build the runtime clone shape: same ISO vtable/count, private children array."""
    clone, children = SCRATCH+base, SCRATCH+base+0x50
    arm.put(children, tree["nr"], tree["auto"], *tree["iso_leaves"])
    arm.put(clone, ISO_VT, children, 30, 0x6000, 0, 0, sort, 0, 0, 1)
    assert children != tree["type24"]
    return clone, children


def call_iso_hook(arm, lr, self_node, srnum=1, out=None, entry="iso_srnum_hook"):
    """Call an ISO hook with the supplied Thumb return address (raw LR)."""
    u = arm.u
    if out is None:
        out = SCRATCH+0xF000
    save = {r: u.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1,
                                        UC_ARM_REG_R2, UC_ARM_REG_R3,
                                        UC_ARM_REG_SP, UC_ARM_REG_LR)}
    u.reg_write(UC_ARM_REG_SP, STACK)
    u.reg_write(UC_ARM_REG_LR, lr)
    u.reg_write(UC_ARM_REG_R0, self_node)
    u.reg_write(UC_ARM_REG_R1, srnum)
    u.reg_write(UC_ARM_REG_R2, out)
    target = lr & ~1
    stopped = []

    def stop(u, address, size, _):
        if address == target:
            stopped.append(True)
            u.emu_stop()

    hook = u.hook_add(UC_HOOK_CODE, stop, begin=target, end=target)
    try:
        u.emu_start(arm.symbols[entry], 0, count=1000000)
        result = u.reg_read(UC_ARM_REG_R0)
    finally:
        u.hook_del(hook)
        for r, value in save.items():
            u.reg_write(r, value)
    assert stopped, f"hook did not return to {target:#x}"
    return result


def view_isorange_lookup(arm, root):
    """Execute the verified viewISORange prefix through its BLX at 0x19FC2."""
    u = arm.u
    view, sp = SCRATCH+0xE000, STACK-0x400
    arm.put(view+0x158, root)
    saved = {r: u.reg_read(r) for r in (UC_ARM_REG_R4, UC_ARM_REG_R5,
                                         UC_ARM_REG_R7, UC_ARM_REG_SP, UC_ARM_REG_LR)}
    u.reg_write(UC_ARM_REG_R4, view)
    u.reg_write(UC_ARM_REG_R7, sp)
    u.reg_write(UC_ARM_REG_SP, sp)
    u.reg_write(UC_ARM_REG_LR, RETURN|1)
    stopped = []

    def stop(u, address, size, _):
        if address == VIEW6+0x19FC4:
            stopped.append(True)
            u.emu_stop()

    hook = u.hook_add(UC_HOOK_CODE, stop, begin=VIEW6+0x19FC4, end=VIEW6+0x19FC4)
    try:
        u.emu_start((VIEW6+0x19FA4)|1, 0, count=10000)
    finally:
        u.hook_del(hook)
        for r, value in saved.items():
            u.reg_write(r, value)
    assert stopped, "viewISORange did not reach 0x19FC4"
    return arm.word(sp+16)


class Prototype(unittest.TestCase):
    def test_mfnr_before_recursive_init(self):
        for exposure in (0, 1):
            arm = Replay(config=f"mfnr=1\nexposure={exposure}\n".encode())
            arm.call(arm.init)
            tree = mfnr_tree(arm)
            self.assertEqual(arm.call((CAUTION+INIT)|1, ISO, 0, 0, 4), 1)
            self.assertEqual(arm.word(ISO+4), tree["type24"])
            self.assertEqual(arm.word(ISO+8), 30)
            self.assertEqual(struct.unpack("<30I", arm.u.mem_read(tree["type24"], 120)),
                             (tree["nr"], tree["auto"], *tree["iso_leaves"]))
            for i, node in enumerate((tree["nr"], tree["auto"], *tree["iso_leaves"])):
                self.assertEqual(arm.word(node+16), ISO)
                self.assertEqual(arm.word(node+28), i+1)
                self.assertEqual(arm.word(node+32), i+1)
            self.assertEqual(arm.word(tree["nr"]+4), tree["type14"])
            self.assertEqual(arm.word(tree["nr"]+8), 22)
            self.assertEqual(struct.unpack("<22I", arm.u.mem_read(tree["type14"], 88)),
                             tuple(tree["type14_leaves"]))
            for i, node in enumerate(tree["type14_leaves"]):
                self.assertEqual(arm.word(node+16), tree["nr"])
                self.assertEqual(arm.word(node+28), i+1)
                self.assertEqual(arm.word(node+32), i+1)
            self.assertEqual(struct.unpack("<40I", arm.u.mem_read(tree["default"], 160)),
                             tuple(tree["mf_leaves"]))
            self.assertEqual(arm.word(tree["auto"]+8), 28)
            self.assertEqual(struct.unpack("<28I", arm.u.mem_read(tree["auto_opts"], 112)),
                             tuple(tree["auto_leaves"]))
            self.assertEqual(arm.word(ISO_VT+0x20), ISO_SUBITEM_WRAPPER)
            self.assertEqual(arm.word(ISO_VT+0x24), arm.symbols["iso_srnum_hook"])
            before = len(arm.requests)
            self.assertEqual(view_isorange_lookup(arm, ISO), tree["auto"])
            self.assertEqual(len(arm.requests), before)
            out = SCRATCH+0xDF00
            arm.put(out, 0)
            before = len(arm.requests)
            self.assertEqual(arm.call(arm.symbols["iso_srnum_hook"], ISO, 1, out), 1)
            self.assertEqual(arm.word(out), tree["nr"])
            self.assertEqual(len(arm.requests), before)
            arm.call(arm.symbols["zvm_worker"])
            self.assertEqual(arm.word(ISO+4), tree["type24"])
            self.assertEqual(arm.word(ISO+8), 30)

    def test_mfnr_clone_anchor_whitelist(self):
        arm = Replay(config=b"mfnr=1\n")
        arm.call(arm.init)
        tree = mfnr_tree(arm)
        self.assertEqual(arm.call((CAUTION+INIT)|1, ISO, 0, 0, 4), 1)
        self.assertEqual(arm.word(ISO_VT+0x20), ISO_SUBITEM_WRAPPER)
        self.assertEqual(arm.word(ISO_VT+0x24), arm.symbols["iso_srnum_hook"])
        auto_clone, children = make_clone_node(arm, tree, sort=2, base=0x4000)
        mfnr_clone, _ = make_clone_node(arm, tree, sort=1, base=0x4200)
        self.assertEqual(arm.word(auto_clone), ISO_VT)
        self.assertEqual(arm.word(auto_clone+8), 30)
        self.assertEqual(arm.word(auto_clone+4), children)
        out = SCRATCH+0xF000
        before = len(arm.requests)
        for offset in ISO_ANCHORS_V4:
            expected = tree["auto"] if offset in (0x252854, 0x2528CE) else tree["nr"]
            for label, clone in (("auto", auto_clone), ("mfnr", mfnr_clone)):
                with self.subTest(selected=label, offset=hex(offset)):
                    arm.put(out, 0)
                    lr = (VIEW4+offset+2) | 1
                    self.assertEqual(call_iso_hook(arm, lr, clone, 1, out), 1)
                    self.assertEqual(arm.word(out), expected)
        for offset in ISO_GENERIC_V2:
            with self.subTest(module="viewUnified2", offset=hex(offset)):
                arm.put(out, 0)
                lr = (VIEW+offset+2) | 1
                self.assertEqual(call_iso_hook(arm, lr, auto_clone, 1, out), 1)
                self.assertEqual(arm.word(out), tree["nr"])
        for offset in ISO_GENERIC_V4:
            with self.subTest(module="viewUnified4", offset=hex(offset)):
                arm.put(out, 0)
                lr = (VIEW4+offset+2) | 1
                self.assertEqual(call_iso_hook(arm, lr, auto_clone, 1, out), 1)
                self.assertEqual(arm.word(out), tree["nr"])
        # viewUnified6 anchor redirects to ISO AUTO regardless of initial sort.
        arm.put(out, 0)
        lr = (VIEW6+0x19FC2+2) | 1
        self.assertEqual(call_iso_hook(arm, lr, auto_clone, 1, out), 1)
        self.assertEqual(arm.word(out), tree["auto"])
        arm.put(out, 0)
        self.assertEqual(call_iso_hook(arm, lr, mfnr_clone, 1, out), 1)
        self.assertEqual(arm.word(out), tree["auto"])
        self.assertEqual(len(arm.requests), before)
        self.assertEqual(view_isorange_lookup(arm, auto_clone), tree["auto"])
        self.assertEqual(len(arm.requests), before)

    def test_mfnr_dualcol_and_high_persistence(self):
        # mfnr=0 must leave viewUnified4/viewUnified2 untouched.
        stock = Replay(config=b"mfnr=0\n")
        orig_v4 = stock.word(VIEW4+0x24F794)
        orig_lvl = stock.word(VIEW+0x705DDC)
        orig_p2m = stock.word(VIEW+0x59B184)
        orig_m2p = stock.word(VIEW+0x59B210)
        stock.call(stock.init)
        self.assertEqual(stock.word(VIEW4+0x24F794), orig_v4)
        self.assertEqual(stock.word(VIEW+0x705DDC), orig_lvl)
        self.assertEqual(stock.word(VIEW+0x59B184), orig_p2m)
        self.assertEqual(stock.word(VIEW+0x59B210), orig_m2p)

        # mfnr=1 activates dual-column UI, Backup level readback, and Type14 51200 mapping.
        arm = Replay(config=b"mfnr=1\n")
        arm.call(arm.init)
        self.assertEqual(arm.word(VIEW4+0x24F794), 0x47702003)
        self.assertEqual(arm.call((VIEW4+0x24F794)|1), 3)
        self.assertEqual(arm.word(VIEW+0x705DDC), 0xBF002003)
        self.assertNotEqual(arm.word(VIEW+0x59B184), orig_p2m)
        self.assertNotEqual(arm.word(VIEW+0x59B210), orig_m2p)
        self.assertEqual(arm.paths["/tmp/zvm_mod.log"], b"")

        # Intercept native body right after the 4-byte prologue of 0x59B184 (stmdb sp!,{r4-r8,lr}).
        seen_proc = []
        def stub_p2m(u, address, size, data):
            seen_proc.append(u.reg_read(UC_ARM_REG_R1))
            sp = u.reg_read(UC_ARM_REG_SP)
            lr = arm.word(sp + 20)
            u.reg_write(UC_ARM_REG_SP, sp + 24)
            u.reg_write(UC_ARM_REG_PC, lr)
        arm.u.hook_add(UC_HOOK_CODE, stub_p2m, begin=VIEW+0x59B188, end=VIEW+0x59B188)
        for inp, expected in ((0x51, 0x4D), (0x54, 0x50), (0x63, 0x5F), (0x66, 0x62),
                              (0x24, 0x24), (0x4D, 0x4D), (0x55, 0x55), (0x67, 0x67)):
            seen_proc.clear()
            self.assertEqual(arm.call((VIEW+0x59B184)|1, SCRATCH, inp, 0), SCRATCH)
            self.assertEqual(seen_proc, [expected])

        # Intercept native body right after the 4-byte prologue of 0x59B210 (push {r4-r7,lr}; sub sp,#12).
        mock_ret = [0]
        def stub_m2p(u, address, size, data):
            sp = u.reg_read(UC_ARM_REG_SP)
            lr = arm.word(sp + 12 + 16)
            u.reg_write(UC_ARM_REG_SP, sp + 12 + 20)
            u.reg_write(UC_ARM_REG_R0, mock_ret[0])
            u.reg_write(UC_ARM_REG_PC, lr)
        arm.u.hook_add(UC_HOOK_CODE, stub_m2p, begin=VIEW+0x59B214, end=VIEW+0x59B214)
        for native_val, expected in ((0x4D, 0x51), (0x50, 0x54), (0x5F, 0x63), (0x62, 0x66),
                                     (0x24, 0x24), (0x51, 0x51), (0x55, 0x55), (0x63, 0x63)):
            mock_ret[0] = native_val
            self.assertEqual(arm.call((VIEW+0x59B210)|1, SCRATCH, -1 & 0xffffffff), expected)

        # Lazy-loaded viewUnified4.so: absent at boot, 0 syscalls on main-menu
        # callers (viewUnified2), patched via LR on first ViewIsoSensitivity call.
        lazy = Replay(config=b"mfnr=1\n")
        full_maps = lazy.paths["/proc/self/maps"]
        lazy.paths["/proc/self/maps"] = b"\n".join(
            line for line in full_maps.split(b"\n") if b"viewUnified4.so" not in line
        )
        lazy.call(lazy.init)
        tree = mfnr_tree(lazy)
        self.assertEqual(lazy.call((CAUTION+INIT)|1, ISO, 0, 0, 4), 1)
        self.assertEqual(lazy.word(VIEW4+0x24F794), orig_v4)
        self.assertEqual(lazy.paths["/tmp/zvm_mod.log"], b"")
        out = SCRATCH+0xF100
        # Calling from viewUnified2 (main menu 6/12 Exposure page) must do 0 syscalls.
        before = len(lazy.requests)
        self.assertEqual(call_iso_hook(lazy, (VIEW+0x6A3EFA+2)|1, ISO, 1, out), 1)
        self.assertEqual(len(lazy.requests), before)
        self.assertEqual(lazy.word(VIEW4+0x24F794), orig_v4)
        # First call from viewUnified4 + 0x25079c derives view4_base and patches 0x24F794.
        self.assertEqual(call_iso_hook(lazy, (VIEW4+0x25079C+2)|1, ISO, 1, out), 1)
        self.assertEqual(lazy.word(VIEW4+0x24F794), 0x47702003)
        self.assertEqual(lazy.call((VIEW4+0x24F794)|1), 3)
        before = len(lazy.requests)
        self.assertEqual(call_iso_hook(lazy, (VIEW4+0x25079C+2)|1, ISO, 1, out), 1)
        self.assertEqual(len(lazy.requests), before)

    def test_mfnr_worker_and_gates(self):
        cases = ("worker", "disabled", "iso", "nr", "count", "original", "existing",
                 "late", "table", "missing", "version", "type_count", "type_auto",
                 "type14_count")
        for case in cases:
            with self.subTest(case=case):
                arm = Replay(config=b"mfnr=0\n" if case == "disabled" else b"mfnr=1\n")
                if case == "version":
                    arm.paths["/version.txt"] = b"unknown"
                if case == "missing":
                    arm.fail_mincore = CAUTION + 0x10FE000
                if case == "original":
                    arm.u.mem_write(CAUTION+INIT+11, b"\x24")
                arm.call(arm.init)
                tree = mfnr_tree(arm)
                if case == "iso": arm.put(ISO, BASE_VT)
                if case == "nr": arm.put(tree["nr"], BASE_VT)
                if case == "table":
                    arm.put(ISO+4, tree["rk"]+4)
                if case == "count": arm.put(tree["nr"]+8, 39)
                if case == "existing": arm.put(ISO+4, tree["type24"], 30)
                if case == "late": arm.put(ISO+20, 4)
                if case == "type_count": arm.put(ISO_TYPE24_COUNT_VA, 29)
                if case == "type_auto": arm.put(tree["type24"]+4, 0)
                if case == "type14_count": arm.put(MFNR_TYPE14_COUNT_VA, 21)
                arm.call(arm.symbols["zvm_worker"])
                if case in ("worker", "existing"):
                    self.assertEqual((arm.word(ISO+4), arm.word(ISO+8)),
                                     (tree["type24"], 30))
                    self.assertEqual(arm.word(ISO_VT+0x20), ISO_SUBITEM_WRAPPER)
                    self.assertEqual(arm.word(ISO_VT+0x24), arm.symbols["iso_srnum_hook"])
                    self.assertEqual((arm.word(tree["nr"]+4), arm.word(tree["nr"]+8)),
                                     (tree["type14"], 22))
                else:
                    expected = tree["rk"]+4 if case == "table" else tree["rk"]
                    self.assertEqual((arm.word(ISO+4), arm.word(ISO+8)), (expected, 34))
                    self.assertEqual(arm.word(ISO_VT+0x20), ISO_SUBITEM_WRAPPER)
                    self.assertEqual(arm.word(ISO_VT+0x24), ISO_SRNUM_WRAPPER)

    def test_mfnr_disabled_keeps_native_typerk(self):
        arm = Replay(config=b"mfnr=0\n")
        arm.call(arm.init)
        tree = mfnr_tree(arm)
        self.assertEqual(arm.call((CAUTION+INIT)|1, ISO, 0, 0, 4), 1)
        self.assertEqual((arm.word(ISO+4), arm.word(ISO+8)), (tree["rk"], 34))
        self.assertEqual(struct.unpack("<34I", arm.u.mem_read(tree["rk"], 136)),
                         (tree["auto"], *tree["rk_leaves"]))
        self.assertEqual(arm.word(tree["auto"]+16), ISO)
        self.assertEqual(arm.word(tree["auto"]+28), 1)
        self.assertEqual(arm.word(tree["auto"]+32), 1)
        self.assertEqual(arm.word(ISO_VT+0x20), ISO_SUBITEM_WRAPPER)
        self.assertEqual(arm.word(ISO_VT+0x24), ISO_SRNUM_WRAPPER)
        before = len(arm.requests)
        self.assertEqual(view_isorange_lookup(arm, ISO), tree["auto"])
        self.assertEqual(len(arm.requests), before)

    def test_my_menu_add_item_restores_valid_position_or_falls_back(self):
        for exposure, late, island_mode in ((0, False, "normal"), (1, False, "normal"),
                                             (1, True, "normal"), (1, True, "unavailable"),
                                             (1, True, "gap")):
            with self.subTest(exposure=exposure, late=late, island_mode=island_mode):
                arm = Replay(config=f"exposure={exposure}\n".encode())
                arm.call(arm.init)
                arm.fail_mmap = island_mode == "unavailable"
                if island_mode == "gap":
                    site_page = (VIEW+0x5BCBF8) & ~4095
                    gap = site_page-0x785000
                    arm.mmap_only_hint = gap
                    arm.paths["/proc/self/maps"] = (
                        f"{site_page-0x1100000:08x}-{gap:08x} r--p 00000000 00:00 0\n"
                        f"{gap+4096:08x}-{site_page+0x1100000:08x} r-xp 00000000 00:00 0 /usr/lib/viewUnified2.so\n"
                    ).encode()
                owner = prepare_exposure_tree(arm, late=late)
                if not late:
                    self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 2), 1)
                model, widget, saved, registrations = prepare_my_menu_scan(arm, owner)
                self.assertEqual(arm.word(owner+8), 11+exposure)
                begin, end = arm.word(model+12), arm.word(model+16)
                groups = []
                for group in range(begin, end, 12):
                    first, last = arm.word(group), arm.word(group+4)
                    groups.append(list(struct.iter_unpack("<3I", arm.u.mem_read(first, last-first))))
                if exposure:
                    copy = arm.word(arm.word(MINSS_NODE+12))
                    self.assertEqual(arm.u.mem_read(copy, 96),
                                     arm.u.mem_read(MINSS_PROPERTY_LIST, 96))
                    self.assertEqual(struct.unpack("<3I", arm.u.mem_read(copy+96, 12)),
                                     (41, 1, 0xfc))
                    self.assertIn((0xfc, 1, 6, 3), registrations)
                    self.assertIn((0x15, 1, 6, 6), registrations)
                    self.assertIn((0x16, 1, 7, 2), registrations)
                    self.assertIn((0x17, 1, 7, 3), registrations)
                    self.assertEqual(groups, [
                        [(1, 6, i) for i in range(1, 7)], [(1, 7, i) for i in range(1, 4)],
                        [(1, 8, i) for i in range(1, 5)], [(1, 12, 1)],
                    ])
                    selections = [(1, 3, (1, 7, 1)), (0, 5, (1, 6, 6)),
                                  (1, 2, (1, 7, 3)), (3, 0, (1, 12, 1)),
                                  (4, 0, (1, 6, 1)), (255, 255, (1, 6, 1))]
                else:
                    self.assertEqual(groups, [
                        [(1, 6, i) for i in range(1, 6)],
                        [(1, 7, i) for i in range(1, 5)], [(1, 11, 1)],
                    ])
                    selections = [(1, 3, (1, 7, 4))]
                for group, row, expected in selections:
                    saved[:] = bytes((group, row))
                    arm.u.mem_write(widget+0x7044, b"\x01")  # Restore saved highlight.
                    # Run the actual entry and checked vector lookup, up to rendering.
                    output = arm.call((VIEW+0x8A91D8)|1, widget, stop=VIEW+0x8A90CA)
                    self.assertEqual(struct.unpack("<3I", arm.u.mem_read(output, 12)),
                                     (1, 6, 1) if arm.fail_mmap else expected)
                log = arm.paths["/tmp/zvm_mod.log"]
                if arm.fail_mmap:
                    self.assertIn(b"my_menu no reachable island", log)
                else:
                    self.assertEqual(log, b"")
                if island_mode == "gap":
                    self.assertEqual(arm.word(gap), 0xf000f8df)

    def test_tab1_requires_stock_my_menu_restore_call(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm)
        site = VIEW+0x5BCBF8
        arm.put(site, 0)
        self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 2), 1)
        self.assertEqual((arm.word(owner+4), arm.word(owner+8)), (TAB1, 11))
        self.assertEqual(arm.word(site), 0)
        self.assertEqual((arm.word(PAGE6+4), arm.word(PAGE6+8)), (P6ROWS, 5))
        self.assertEqual(arm.word(MINSS_NODE+16), 0)
        self.assertIn(b"my_menu_restore", arm.paths["/tmp/zvm_mod.log"])

    def test_scope_configuration_and_deferred_module(self):
        for kwargs in ({"comm":b"other\n"}, {"version":b"30110_07.2027010101\n"},
                       {"config":None}, {"config":b"exposure=0\nwifi_5g=0\n"},
                       {"config":b"exposure=1\nexposure=0\n"},
                       {"config":b"min_ss=1\n"}):
            arm = Replay(**kwargs)
            arm.call(arm.init)
            self.assertEqual(arm.u.mem_read(CAUTION+INIT,12),NATIVE_INIT)
            self.assertEqual(arm.u.mem_read(BACKUP+BACKUP_READ,14),NATIVE_BACKUP)
            self.assertFalse(arm.clones)
        arm = Replay(version=b"30110_06.2026060501\n")
        arm.call(arm.init)
        self.assertNotEqual(arm.u.mem_read(CAUTION+INIT,4),NATIVE_INIT[:4])
        self.assertEqual(arm.u.mem_read(CAUTION+WIFI,1),b"\x1b")
        arm.read(MENU,0,1)
        arm.read(B,0,13)
        arm.read(C,0,24)
        arm = Replay(late=True)
        arm.call(arm.init)
        arm.read(B,0xfffffff9,0x63)
        self.assertEqual(arm.clones,[(0x50f00,0x60008000)])
        arm.late = False
        arm.call(arm.symbols["zvm_worker"])
        self.assertEqual(arm.pause_count,1)
        arm.read(B,0,13)
        arm = Replay(late=True)
        arm.call(arm.init)
        arm.call(arm.symbols["zvm_worker"])
        self.assertEqual(arm.pause_count,100)
        self.assertIn(b"deadline reached",arm.paths["/tmp/zvm_mod.log"])

    def test_real_backup_abi_build_and_legacy_byte(self):
        for old in (False,True):
            arm = Replay(old_wifi=old)
            arm.call(arm.init)
            self.assertEqual(arm.u.mem_read(CAUTION+WIFI,1),b"\x1b")
            for key,val in ((MENU,1),(B,13),(C,24)):
                arm.read(key,0,val)
            arm.read(0x00a50008,0xfffffff9,0x63)
            self.assertEqual(arm.call((BACKUP+BACKUP_READ)|1,MENU,0),0xfffffff9)
            self.assertEqual(arm.original_reads,[0x00a50008,MENU])
            # Execute the real C++ wrapper through its Backup_read call.
            arm.u.mem_write(SCRATCH,b"\xa5"*4)
            self.assertEqual(arm.call((OBJ+0x168320)|1,MENU,SCRATCH,stop=OBJ+0x168332),0)
            self.assertEqual(arm.u.mem_read(SCRATCH,4),b"\x01\xa5\xa5\xa5")

    def test_real_ui_and_wlan_plt_routes(self):
        arm = Replay(config=b"wifi_5g=1\n")
        arm.stock_status, arm.stock_value = 0, 0
        self.assertEqual(arm.call((VIEW+0x764DE0)|1),1)
        self.assertEqual(arm.original_reads,[MENU])
        arm.call(arm.init)
        self.assertEqual(arm.call((VIEW+0x764DE0)|1),0)
        for mode, value in ((1, 2), (0, 22)):
            arm.put(STACK, mode)  # Fifth AAPCS argument: GO versus STA.
            self.assertEqual(arm.call((WLAN+0x6884)|1,0,SCRATCH,0,0,stop=WLAN+0x68C4),0)
            frame = arm.u.reg_read(UC_ARM_REG_R7)
            self.assertEqual(arm.u.mem_read(frame+135,1),bytes([value]))
        self.assertEqual(arm.original_reads,[MENU])

    def test_gate_and_rollback(self):
        for gate in (CAUTION+WIFI-1, BACKUP+BACKUP_READ+13):
            arm = Replay(config=b"wifi_5g=1\n")
            arm.u.mem_write(gate,bytes([arm.u.mem_read(gate,1)[0]^1]))
            arm.call(arm.init)
            self.assertEqual(arm.u.mem_read(CAUTION+WIFI,1),b"\x20")
            expected = bytearray(NATIVE_BACKUP)
            if gate == BACKUP+BACKUP_READ+13:
                expected[-1] ^= 1
            self.assertEqual(arm.u.mem_read(BACKUP+BACKUP_READ,14),expected)
        arm = Replay(config=b"wifi_5g=1\n")
        arm.fail_cache = CAUTION+WIFI
        arm.call(arm.init)
        self.assertEqual(arm.u.mem_read(CAUTION+WIFI,1),b"\x20")
        arm.read(MENU,0xfffffff9,0x63)
        arm = Replay(config=b"exposure=1\n")
        arm.u.mem_write(CAUTION+INIT+11,b"\x24")
        arm.call(arm.init)
        self.assertEqual(arm.u.mem_read(CAUTION+INIT,4),NATIVE_INIT[:4])
        self.assertEqual(arm.word(BASE_VT+0xf0),SUBNODE)
        arm = Replay(config=b"exposure=1\n")
        arm.put(BASE_VT+0xec, 0x1234)
        arm.call(arm.init)
        self.assertEqual(arm.word(BASE_VT+0xf0),SUBNODE)
        self.assertIn(b"lookup slot gate failed",arm.paths["/tmp/zvm_mod.log"])

    def test_real_native_init_keeps_unmatched_page_stock(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        self.assertNotEqual(arm.u.mem_read(CAUTION+INIT,4),NATIVE_INIT[:4])
        vt, misc, parent, children = SCRATCH, SCRATCH+0x300, SCRATCH+0x400, SCRATCH+0x500
        iso, ev, minss = ISO, EV, MINSS_NODE
        min_vt = MINSS_VT
        stub = SCRATCH + 0x1000
        arm.u.mem_write(stub,bytes.fromhex("01 20 70 47 00 20 70 47"))
        for table in (vt,min_vt):
            for off in (0x28,0x8c,0xac,0x94):
                arm.put(table+off,stub+(1 if off in (0x28,0x8c) else 5))
            arm.put(table+0xf0,CAUTION+0xB8E7DD)
        for address, props in ((iso,0x100), (ev,0x200), (misc,0x300), (minss,MINSS_PROPS)):
            arm.put(address, min_vt if address == minss else vt, 0,0,props,0,0,0,0,0,0)
        arm.put(minss+4, children+0x20, 1)
        arm.put(children+0x20, SCRATCH+0x900)
        arm.put(SCRATCH+0x900, vt,0,0,0x900,0,0,0,0,0,0)
        arm.put(parent,vt,children,3,0,0,0,0,0,0,0)
        arm.put(children,ev,iso,misc)
        init = (CAUTION+INIT)|1
        self.assertEqual(arm.call(init,parent,children,3,3),1)
        current = arm.word(parent+4)
        self.assertEqual(arm.word(parent+8),3)
        self.assertEqual(struct.unpack("<3I", arm.u.mem_read(current,12)), (ev, iso, misc))
        self.assertEqual(struct.unpack("<6I",arm.u.mem_read(minss+0x10,24)),
                         (0,0,0,0,0,0))
        self.assertEqual(arm.call(init,parent,children,3,3),1)
        self.assertEqual(arm.word(parent+4),current)
        self.assertEqual(arm.word(parent+8),3)


    def check_assembled_pages(self, arm, owner, depth=2):
        tab1 = arm.symbols["tab1_pages"]
        page2 = arm.symbols["page2"]
        page2_children = arm.symbols["page2_children"]
        exposure6 = arm.symbols["exposure6"]
        self.assertEqual(arm.word(owner+4), tab1)
        self.assertEqual(arm.word(owner+8), 12)
        pages = struct.unpack("<12I", arm.u.mem_read(tab1, 48))
        self.assertEqual(pages[:6], tuple(VIEW+n for n in TAB1_NODES[:6]))
        self.assertEqual(pages[6], page2)
        self.assertEqual(pages[7:], tuple(VIEW+n for n in TAB1_NODES[6:]))
        self.assertEqual(arm.word(page2), BASE_VT)
        self.assertEqual(arm.word(page2+4), page2_children)
        self.assertEqual(arm.word(page2+8), 3)
        self.assertEqual(arm.word(page2+12), SCRATCH+0x800)
        self.assertEqual((arm.word(page2+16), arm.word(page2+20)), (owner, depth))
        self.assertEqual((arm.word(page2+24), arm.word(page2+28),
                          arm.word(page2+32), arm.word(page2+36)), (0xffffffff, 7, 7, 1))
        self.assertEqual(struct.unpack("<3I", arm.u.mem_read(page2_children, 12)),
                         (STEP, AEL, STD))
        for address, serial in ((STEP, 1), (AEL, 2), (STD, 3)):
            self.assertEqual(arm.word(address+16), page2)
            self.assertEqual((arm.word(address+28), arm.word(address+32),
                              arm.word(address+36)), (serial, serial, 1))
        self.assertEqual((arm.word(PAGE6+4), arm.word(PAGE6+8)), (exposure6, 6))
        rows = struct.unpack("<6I", arm.u.mem_read(exposure6, 24))
        self.assertEqual(rows, (EV, ISO, MINSS_NODE, METER, FACE, SPOT))
        for i, address in enumerate(rows):
            self.assertEqual(arm.word(address+16), PAGE6)
            self.assertEqual((arm.word(address+28), arm.word(address+32)), (i+1, i+1))
        self.assertEqual((arm.word(FLASH+28), arm.word(FLASH+32)), (8, 8))
        self.assertEqual(arm.word(STEP+16), page2)
        self.assertEqual(arm.paths["/tmp/zvm_mod.log"], b"")

    def test_tab1_twelve_page_early_and_idempotent(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm)
        self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
        self.check_assembled_pages(arm, owner)
        pages = arm.u.mem_read(arm.symbols["tab1_pages"], 48)
        self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
        self.assertEqual(arm.u.mem_read(arm.symbols["tab1_pages"], 48), pages)
        self.assertEqual(arm.word(owner+8), 12)
        self.assertEqual(arm.paths["/tmp/zvm_mod.log"], b"")

    def test_tab1_retries_on_page6_lookup_after_invalid_early_depth(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm)
        expand, = (address for name, address in arm.symbols.items()
                   if name.split(".", 1)[0] == "expand_tab1")
        restore_call = VIEW + 0x5BCBF8
        original_restore = arm.word(restore_call)
        depth = []

        def defer_page_depth(_u, _address, _size, _user):
            depth.append(arm.word(PAGE6+20))
            arm.put(PAGE6+20, 0xffffffff)

        hook = arm.u.hook_add(UC_HOOK_CODE, defer_page_depth, begin=expand, end=expand)
        self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
        arm.u.hook_del(hook)
        self.assertEqual(depth, [2])
        self.assertEqual((arm.word(owner+4), arm.word(owner+8)), (TAB1, 11))
        self.assertEqual((arm.word(PAGE6+4), arm.word(PAGE6+8)), (P6ROWS, 5))
        self.assertEqual(arm.word(restore_call), original_restore)

        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        lookup = arm.symbols["children_hook"]
        self.assertEqual(arm.call(lookup, PAGE6, out, count), 1)
        self.assertEqual((arm.word(out), arm.word(count)), (P6ROWS, 5))
        self.assertEqual(arm.word(restore_call), original_restore)

        arm.put(PAGE6+20, depth[0])
        self.assertEqual(arm.call(lookup, PAGE6, out, count), 1)
        self.assertEqual(arm.word(count), 6)
        self.assertEqual(arm.word(owner+8), 12)
        self.assertNotEqual(arm.word(restore_call), original_restore)
        self.check_assembled_pages(arm, owner)
        self.assertEqual(arm.paths["/tmp/zvm_mod.log"], b"")

    def test_tab1_installs_inline_my_menu_patch_when_island_unavailable(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        site = VIEW+0x5BCBF8
        arm.fail_mmap = True

        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        self.assertEqual(arm.call(arm.symbols["children_hook"], owner, out, count), 1)
        self.assertEqual(arm.word(count), 12)
        self.assertEqual(arm.word(site), 0x80f92100)

    def test_tab1_patch_protection_error_logs_step_and_keeps_stock_pages(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        site = VIEW+0x5BCBF8
        arm.fail_protect = (site & ~4095, 7)
        out, count = SCRATCH+0x3800, SCRATCH+0x3808

        self.assertEqual(arm.call(arm.symbols["children_hook"], owner, out, count), 1)
        self.assertEqual((arm.word(out), arm.word(count)), (TAB1, 11))
        self.assertEqual(arm.word(site), 0xf8e2f679)
        self.assertEqual((arm.word(PAGE6+4), arm.word(PAGE6+8)), (P6ROWS, 5))
        log = arm.paths["/tmp/zvm_mod.log"]
        self.assertIn(b"patch: my_menu mprotect RWX site=0x535bcbf8 rc=0xffffffff", log)

    def test_tab1_stock_init_failure_leaves_pages_unexpanded(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm)
        flash_vtable = SCRATCH+0x1500
        arm.u.mem_write(flash_vtable, bytes(arm.u.mem_read(BASE_VT, 0x100)))
        arm.put(flash_vtable+0xf8, (SCRATCH+0x1008)|1)
        arm.put(FLASH, flash_vtable)
        self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 0)
        self.assertEqual((arm.word(owner+4), arm.word(owner+8)), (TAB1, 11))
        self.assertEqual((arm.word(PAGE6+4), arm.word(PAGE6+8)), (P6ROWS, 5))
        self.assertEqual(arm.word(STEP+16), PAGE6)

    def test_tab1_extension_init_failure_restores_stock_page(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm)
        arm.put(AEL_VT+0xf8, (SCRATCH+0x1008)|1)
        spot_option = arm.word(arm.word(SPOT+4))
        before = arm.u.mem_read(spot_option, 40)
        self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
        self.assertEqual((arm.word(owner+4), arm.word(owner+8)), (TAB1, 11))
        self.assertEqual((arm.word(PAGE6+4), arm.word(PAGE6+8)), (P6ROWS, 5))
        self.assertEqual(struct.unpack("<5I", arm.u.mem_read(P6ROWS, 20)),
                         (EV, ISO, METER, FACE, STEP))
        self.assertEqual(arm.word(STEP+16), PAGE6)
        self.assertEqual(arm.u.mem_read(spot_option, 40), before)
        log = arm.paths["/tmp/zvm_mod.log"]
        self.assertIn(b"page 7/12 init failed; tab1 restored", log)
        self.assertEqual(arm.word(VIEW+0x5BCBF8), 0xf8e2f679)
        self.assertEqual(arm.word(MINSS_NODE+12), MINSS_PROPS)

    def test_minss_property_gate_reports_reason_without_blocking_expansion(self):
        cases = (
            ("object mincore", MINSS_PROPS & ~4095, None, None, 0xfffffff4, 0),
            ("entries offset", None, MINSS_PROPS, MINSS_PROPERTY_LIST+12, 0x00e09658, 0x00e0964c),
            ("search bound", None, MINSS_PROPS+4, 7, 7, 8),
            ("table mincore", MINSS_PROPERTY_LIST & ~4095, None, None, 0xfffffff4, 0),
            ("key range", None, MINSS_PROPERTY_LIST+84, 41, 41, 40),
            ("key order", None, MINSS_PROPERTY_LIST+84, 20, 20, 21),
        )
        for stage, page, address, value, actual, expected in cases:
            with self.subTest(stage=stage):
                arm = Replay(config=b"exposure=1\n")
                arm.call(arm.init)
                owner = prepare_exposure_tree(arm)
                arm.fail_mincore = page
                if address is not None:
                    arm.put(address, value)
                self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
                self.assertEqual(arm.word(owner+8), 12)
                self.assertEqual(arm.word(MINSS_NODE+12), MINSS_PROPS)
                message = f"My Menu Min SS gate {stage} actual=0x{actual:08x} expected=0x{expected:08x}"
                self.assertIn(message.encode(), arm.paths["/tmp/zvm_mod.log"])

    def test_tab1_twelve_page_late_after_stock_page_lookup(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        hook = arm.symbols["children_hook"]
        self.assertEqual(arm.call(hook, PAGE6, out, count), 1)
        self.assertEqual((arm.word(out), arm.word(count)), (P6ROWS, 5))
        self.assertEqual(arm.call(hook, owner, out, count), 1)
        self.assertEqual(arm.word(count), 12)
        self.assertEqual(arm.word(out), arm.symbols["tab1_pages"])
        self.check_assembled_pages(arm, owner, depth=3)
        pages = arm.u.mem_read(arm.symbols["tab1_pages"], 48)
        self.assertEqual(arm.call(hook, owner, out, count), 1)
        self.assertEqual(arm.u.mem_read(arm.symbols["tab1_pages"], 48), pages)
        self.assertEqual(arm.paths["/tmp/zvm_mod.log"], b"")

    def test_tab1_gate_failure_keeps_stock_page(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm)
        arm.put(PAGE6+12, 0)  # The original page no longer carries a title.
        self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
        self.assertEqual(arm.word(owner+4), TAB1)
        self.assertEqual(arm.word(owner+8), 11)
        self.assertEqual((arm.word(PAGE6+4), arm.word(PAGE6+8)), (P6ROWS, 5))
        self.assertEqual(struct.unpack("<5I", arm.u.mem_read(P6ROWS, 20)),
                         (EV, ISO, METER, FACE, STEP))
        log = arm.paths["/tmp/zvm_mod.log"]
        self.assertIn(b"tab1 gate failed; stock exposure retained", log)

    def test_tab1_late_not_ready_page_leaves_no_half_state(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        arm.put(PAGE6+20, 0)  # page depth not published yet
        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        self.assertEqual(arm.call(arm.symbols["children_hook"], owner, out, count), 1)
        self.assertEqual(arm.word(out), TAB1)
        self.assertEqual(arm.word(count), 11)
        self.assertEqual(arm.word(PAGE6+4), P6ROWS)
        self.assertEqual(arm.word(PAGE6+8), 5)
        self.assertEqual(struct.unpack("<5I", arm.u.mem_read(P6ROWS, 20)),
                         (EV, ISO, METER, FACE, STEP))
        self.assertEqual((arm.word(METER+28), arm.word(METER+32)), (3, 3))
        self.assertEqual(arm.word(STEP+16), PAGE6)
        self.assertEqual(arm.word(MINSS_NODE+16), 0)
        self.assertEqual(arm.word(SPOT+16), 0)
        log = arm.paths["/tmp/zvm_mod.log"]
        self.assertEqual(log, b"")

    def test_tab1_late_page7_init_failure_rolls_back_page6(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        arm.put(CAUTION+0xFB2C28+0xf8, (SCRATCH+0x1008)|1)  # AEL init returns 0
        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        self.assertEqual(arm.call(arm.symbols["children_hook"], owner, out, count), 1)
        self.assertEqual(arm.word(count), 11)
        self.assertEqual(arm.word(PAGE6+4), P6ROWS)
        self.assertEqual(arm.word(PAGE6+8), 5)
        self.assertEqual(struct.unpack("<5I", arm.u.mem_read(P6ROWS, 20)),
                         (EV, ISO, METER, FACE, STEP))
        self.assertEqual(arm.word(STEP+16), PAGE6)
        self.assertEqual((arm.word(METER+28), arm.word(METER+32)), (3, 3))
        self.assertEqual(arm.word(MINSS_NODE+16), 0)
        self.assertEqual(arm.word(SPOT+16), 0)
        self.assertEqual(arm.word(arm.symbols["page2"]+16), 0)
        log = arm.paths["/tmp/zvm_mod.log"]
        self.assertIn(b"page 7/12 init failed; tab1 restored", log)

    def test_tab1_late_failure_restores_nested_option_nodes(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        # Fail inside Exposure Standard after its first calibration row and the
        # other exposure subtrees have been initialized.
        page1 = arm.word(arm.word(STD+4))
        good, failing, options = (SCRATCH+n for n in (0x3900, 0x3940, 0x3980))
        vtable = SCRATCH+0x1600
        arm.u.mem_write(vtable, bytes(arm.u.mem_read(BASE_VT, 0x100)))
        arm.put(vtable+0xf8, (SCRATCH+0x1008)|1)
        arm.put(good, BASE_VT, 0, 0, 0x3900, 0, 0, 0, 0, 0, 0)
        arm.put(failing, vtable, 0, 0, 0x3940, 0, 0, 0, 0, 0, 0)
        arm.put(options, good, failing)
        arm.put(page1+4, options, 2)
        nodes = (PAGE6, STEP, MINSS_NODE, SPOT, AEL, STD, page1, good, failing,
                 arm.word(arm.word(MINSS_NODE+4)), arm.word(arm.word(SPOT+4)),
                 arm.word(arm.word(AEL+4)))
        before = [arm.u.mem_read(node, 40) for node in nodes]

        def fail_after_native_write(u, address, size, _):
            if u.reg_read(UC_ARM_REG_R0) == failing:
                arm.put(options, failing)
                arm.put(PAGE6+24, 99)

        arm.u.hook_add(UC_HOOK_CODE, fail_after_native_write,
                       begin=SCRATCH+0x1008, end=SCRATCH+0x1008)
        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        self.assertEqual(arm.call(arm.symbols["children_hook"], owner, out, count), 1)
        self.assertEqual((arm.word(out), arm.word(count)), (TAB1, 11))
        self.assertEqual([arm.u.mem_read(node, 40) for node in nodes], before)
        self.assertEqual((arm.word(options), arm.word(options+4)), (good, failing))
        log = arm.paths["/tmp/zvm_mod.log"]
        self.assertIn(b"page 7/12 init failed; tab1 restored", log)

    def test_tab1_late_keeps_unselectable_stock_rows_and_pages(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        # The native initializer uses -1 for an item without a selection
        # ordinal even when its state field remains set.
        arm.put(METER+28, 0xffffffff, 3, 1)
        arm.put(FACE+28, 3)
        arm.put(STEP+28, 0xffffffff, 5, 0)
        arm.put(FLASH+28, 0xffffffff, 7, 0)
        arm.put(owner+24, 8)
        arm.put(PAGE6+24, 4)
        for i, offset in enumerate(TAB1_NODES[7:], start=7):
            arm.put(VIEW+offset+28, i)
        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        self.assertEqual(arm.call(arm.symbols["children_hook"], owner, out, count), 1)
        self.assertEqual(arm.word(count), 12)
        self.assertEqual((arm.word(owner+24), arm.word(PAGE6+24)), (9, 5))
        rows = (METER, FACE, SPOT, STEP, AEL, STD, FLASH, VIEW+TAB1_NODES[7])
        expected = ((0xffffffff, 4, 1), (4, 5, 1), (5, 6, 1), (0xffffffff, 1, 0),
                    (1, 2, 1), (2, 3, 1), (0xffffffff, 8, 0), (8, 9, 1))
        for address, state in zip(rows, expected):
            with self.subTest(address=hex(address)):
                self.assertEqual(struct.unpack("<3I", arm.u.mem_read(address+28, 12)), state)


    def test_tab1_gate_never_writes_the_stock_page(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        arm.put(PAGE6+8, 4)         # unpublished count; five rows behind it
        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        arm.call(arm.symbols["children_hook"], owner, out, count)
        self.assertEqual(arm.word(count), 11)
        self.assertEqual(arm.word(PAGE6+8), 4)
        self.assertIn(b"gate page6 rows", arm.paths["/tmp/zvm_mod.log"])

    def test_tab1_requires_ready_ael_and_standard_options(self):
        for node, gate in ((AEL, b"gate ael options"), (STD, b"gate std options")):
            arm = Replay(config=b"exposure=1\n")
            arm.call(arm.init)
            owner = prepare_exposure_tree(arm, late=True)
            arm.put(node+4, 0, 0)
            out, count = SCRATCH+0x3800, SCRATCH+0x3808
            arm.call(arm.symbols["children_hook"], owner, out, count)
            self.assertEqual(arm.word(count), 11)
            self.assertEqual(arm.word(PAGE6+8), 5)
            self.assertIn(gate, arm.paths["/tmp/zvm_mod.log"])

    def test_view_mapping_published_before_first_tab1_access(self):
        for late in (False, True):
            with self.subTest(late=late):
                arm = Replay(config=b"exposure=1\n")
                full = arm.paths["/proc/self/maps"]
                arm.paths["/proc/self/maps"] = b"\n".join(
                    line for line in full.split(b"\n") if b"viewUnified2.so" not in line)
                arm.call(arm.init)
                self.assertEqual(arm.word(arm.symbols["view_base"]), 0)
                arm.paths["/proc/self/maps"] = full
                owner = prepare_exposure_tree(arm, late=late)
                if late:
                    out, count = SCRATCH+0x3800, SCRATCH+0x3808
                    arm.call(arm.symbols["children_hook"], owner, out, count)
                    self.assertEqual(arm.word(count), 12)
                else:
                    self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
                    self.assertEqual(arm.word(owner+8), 12)
                self.assertEqual(arm.paths["/tmp/zvm_mod.log"], b"")

    def test_four_exposure_node_gates(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm)
        for address, vtable, properties in (
                (MINSS_NODE, MINSS_VT, MINSS_PROPS),
                (SPOT, BASE_VT, SPOT_PROPS),
                (AEL, AEL_VT, AEL_PROPS),
                (STD, BASE_VT, STD_PROPS)):
            self.assertEqual(arm.word(address), vtable)
            self.assertEqual(arm.word(address+12), properties)
        arm.put(SPOT, 0x1234)
        self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
        self.assertEqual(arm.word(owner+8), 11)
        self.assertIn(b"gate spot vtable", arm.paths["/tmp/zvm_mod.log"])

    def test_awb_lock_early_late_and_coexist_with_exposure(self):
        for cfg in (b"awb_lock=1\n", b"exposure=1\nawb_lock=1\n"):
            for late in (False, True):
                with self.subTest(cfg=cfg, late=late):
                    arm = Replay(config=cfg)
                    arm.call(arm.init)
                    # AWB_LOCK_SUPPORT() getter at viewUnified2+0x1c1804 returns 1.
                    self.assertEqual(arm.call((VIEW+AWB_LOCK_SUPPORT_VA)|1), 1)
                    owner = prepare_exposure_tree(arm, late=late)
                    # Populate Soft Skin page (9/11) and AwbLockShutter node with 3 options.
                    awb_opts = [SCRATCH+0x3A00+40*i for i in range(3)]
                    for i, opt in enumerate(awb_opts):
                        arm.put(opt, BASE_VT, 0, 0, 0x6200+i)
                    arm.put(SCRATCH+0x3B00, *awb_opts)
                    arm.put(SOFTSKIN, BASE_VT, 0, 0, CAUTION+0x110F9C8)
                    arm.put(AWB_LOCK, BASE_VT, SCRATCH+0x3B00, 3, AWB_LOCK_PROPS)
                    arm.put(SOFTSKIN_ROWS, SOFTSKIN)
                    arm.put(SOFTSKIN_PAGE, BASE_VT, SOFTSKIN_ROWS, 1, 0x2009)
                    if late:
                        arm.put(SOFTSKIN_PAGE+16, owner, 2, 1, 9, 9, 1)
                        arm.put(SOFTSKIN+16, SOFTSKIN_PAGE, 3, 0xffffffff, 1, 1, 1)
                        out, count = SCRATCH+0x3C00, SCRATCH+0x3C08
                        if b"exposure=1" in cfg:
                            arm.call(arm.symbols["children_hook"], owner, out, count)
                            self.assertEqual(arm.word(count), 12)
                        arm.call(arm.symbols["children_hook"], SOFTSKIN_PAGE, out, count)
                        self.assertEqual(arm.word(count), 2)
                        rows_ptr = arm.word(out)
                    else:
                        if b"exposure=1" in cfg:
                            self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
                            self.assertEqual(arm.word(owner+8), 12)
                            self.assertEqual(arm.word(arm.word(owner+4)+9*4), SOFTSKIN_PAGE)
                        else:
                            arm.put(SOFTSKIN_PAGE+16, owner, 2, 0xffffffff, 9, 9, 1)
                            self.assertEqual(arm.call((CAUTION+INIT)|1, SOFTSKIN_PAGE, SOFTSKIN_ROWS, 1, 2), 1)
                        self.assertEqual(arm.word(SOFTSKIN_PAGE+8), 2)
                        rows_ptr = arm.word(SOFTSKIN_PAGE+4)
                    self.assertEqual(arm.word(rows_ptr), SOFTSKIN)
                    self.assertEqual(arm.word(rows_ptr+4), AWB_LOCK)
                    self.assertEqual(arm.word(AWB_LOCK+16), SOFTSKIN_PAGE)
                    self.assertEqual(arm.word(AWB_LOCK+32), 2)  # serial = 2
                    self.assertEqual(arm.word(AWB_LOCK+28), 2)  # order = 2
                    self.assertEqual(arm.paths["/tmp/zvm_mod.log"], b"")

    def test_custom_key_and_fn_model_id_unlock(self):
        GOT_SLOT = CAUTION + 0x1035A54
        PLT_STUB = CAUTION + 0xB75494

        def read_model_via_plt(arm, lr_off):
            out = SCRATCH + 0x3D00
            arm.u.mem_write(out, b"\x00")
            arm.u.reg_write(UC_ARM_REG_R0, 0x01070316)
            arm.u.reg_write(UC_ARM_REG_R1, out)
            arm.u.reg_write(UC_ARM_REG_SP, STACK + 0x7000)
            target_lr = CAUTION + lr_off
            arm.u.reg_write(UC_ARM_REG_LR, target_lr)
            arm.u.emu_start(PLT_STUB, target_lr & ~1, count=5000)
            return arm.u.reg_read(UC_ARM_REG_R0), arm.u.mem_read(out, 1)[0]

        # 1. awb_lock=1: unrelocated 0x00b6ede0 and lazy PLT0 both stay untouched until resolved.
        arm = Replay(config=b"awb_lock=1\n")
        arm.stock_value = 0x58
        arm.stock_status = 0
        arm.put(GOT_SLOT, 0x00B6EDE0)  # on-disk unrelocated PLT0 offset
        arm.call(arm.init)
        self.assertEqual(arm.word(GOT_SLOT), 0x00B6EDE0)
        arm.put(GOT_SLOT, CAUTION + 0xB6EDE0)  # relocated lazy PLT0 inside CautionConfig.so
        arm.call(arm.symbols["prepare_caution_bkup_got"])
        self.assertEqual(arm.word(GOT_SLOT), CAUTION + 0xB6EDE0)
        # Simulate glibc resolving GOT slot to BackupManager::Bkup_Read (using stock Backup_read).
        arm.put(GOT_SLOT, (BACKUP + 0x1204) | 1)
        arm.call(arm.symbols["prepare_caution_bkup_got"])
        self.assertEqual(arm.word(GOT_SLOT), arm.symbols["caution_bkup_read_hook"])
        for lr_off, expected in (
            (0xd4efa1, 0x43), (0xd4f0cd, 0x43),  # C1 Wb1/Wb2
            (0xd18f61, 0x43), (0xd1908d, 0x43),  # Trash Wb1/Wb2
            (0xd71421, 0x43), (0xd71545, 0x43),  # Focus Hold Wb1/Wb2
            (0xcf2f8d, 0x45), (0xcf30d1, 0x45),  # Center Wb1/Wb2
            (0xd1f019, 0x45), (0xd1f15d, 0x45),  # Left Wb1/Wb2
            (0xd219cd, 0x4d), (0xd21b11, 0x4d),  # Right Wb1/Wb2
            (0xd4d8c5, 0x58),  # C1 Exp1 untouched when exposure=0
            (0xc1a6b1, 0x58),  # FnStill1 untouched when exposure=0
            (0xd21ef9, 0x58),  # Page1 selector always untouched
        ):
            rc, val = read_model_via_plt(arm, lr_off)
            self.assertEqual((rc, val), (0, expected), hex(lr_off))

        # 2. exposure=1 unlocks Still Custom Key Exposure1/2 + Fn 1..12 only.
        arm2 = Replay(config=b"exposure=1\n")
        arm2.stock_value = 0x58
        arm2.stock_status = 0
        arm2.put(GOT_SLOT, (BACKUP + 0x1204) | 1)
        arm2.call(arm2.init)
        self.assertEqual(arm2.word(GOT_SLOT), arm2.symbols["caution_bkup_read_hook"])
        for lr_off, expected in (
            (0xd4d8c5, 0x4c), (0xd4d9f1, 0x4c),  # C1 Exp1/Exp2
            (0xd17a09, 0x4c), (0xd17b3d, 0x4c),  # Trash Exp1/Exp2
            (0xcf1a95, 0x4c), (0xcf1c01, 0x4c),  # Center Exp1/Exp2
            (0xd6ff25, 0x4c), (0xd70051, 0x4c),  # Focus Hold Exp1/Exp2
            (0xc1a6b1, 0x4c), (0xc46591, 0x4c),  # FnStill1 & FnStill12
            (0xd4efa1, 0x58),  # C1 Wb1 untouched when awb_lock=0
            (0xd21ef9, 0x58),  # Page1 selector always untouched
        ):
            rc, val = read_model_via_plt(arm2, lr_off)
            self.assertEqual((rc, val), (0, expected), hex(lr_off))




def find_view6(*dirs):
    for directory in dirs:
        path = directory/"viewUnified6.so"
        if path.is_file():
            return path
    for path in (
        ROOT/"build/fixtures-203/viewUnified6.so",
        ROOT/"build/fixtures/viewUnified6.so",
        ROOT.parent.parent/"evidence/offline-analysis/zve10-mfnr-isoauto-20261214/viewUnified6-203.so",
        ROOT.parent.parent/"environment/runtime/zve10-202-minss-re-20261206/viewUnified6.so",
    ):
        if path.is_file():
            return path
    raise FileNotFoundError("viewUnified6.so fixture not found")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--minss-fixtures", type=Path, required=True)
    parser.add_argument("--view-fixtures", type=Path, required=True)
    parser.add_argument("--wlan-fixtures", type=Path, default=ROOT/"build/fixtures")
    parser.add_argument("--firmware", default="2.02", choices=("2.02", "2.03"))
    args = parser.parse_args()
    MINSS, VIEWS, FIXTURES = args.minss_fixtures,args.view_fixtures,args.wlan_fixtures
    VIEW6_FILE = find_view6(MINSS, VIEWS, FIXTURES, ROOT/"build/fixtures-203")
    if args.firmware == "2.03":
        FIXTURE_VERSION = b"30110_06.2026060501\n"
    unittest.main(argv=[sys.argv[0]], testRunner=unittest.TextTestRunner(stream=sys.stdout, verbosity=2))
