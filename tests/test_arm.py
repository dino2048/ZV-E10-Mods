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
VIEW, WLAN = 0x53000000, 0x55000000
STACK = 0x70010000
RETURN = 0x70000000
SCRATCH = 0x70020000
INIT, BACKUP_READ, WIFI = 0xB8E83C, 0x1204, 0xD778E4
BASE_VT, SUBNODE = CAUTION+0xFAB968, CAUTION+0xB8E7DD
ISO, EV, METER, MINSS_NODE = (CAUTION+n for n in (0x10E7D54,0x10EA7D8,0x10E818C,0x10E81B4))
MINSS_VT, MINSS_PROPS = BASE_VT, CAUTION+0x1110178
FACE, STEP, SPOT, AEL, STD = (CAUTION+n for n in
    (0x10EA328, 0x10EC0B0, 0x10E8E10, 0x10EB110, 0x10EA8C8))
AEL_VT = CAUTION+0xFB2C28
SPOT_PROPS, AEL_PROPS, STD_PROPS = (CAUTION+n for n in (0x10F069C, 0x110B574, 0x11275A4))
TAB1, PAGE6, FLASH, P6ROWS = VIEW+0xC2AD78, VIEW+0xDB1DF8, VIEW+0xDB036C, VIEW+0xC2B644
TAB1_NODES = (0xDB02A4, 0xDB02CC, 0xDB02F4, 0xDB1328, 0xDB0344, 0xDB1DF8,
              0xDB036C, 0xDB26B8, 0xDB0C0C, 0xDB5698, 0xDB3768)
NATIVE_INIT = bytes.fromhex("2d e9 f0 4f 87 b0 00 af 99 46 00 23")
NATIVE_BACKUP = bytes.fromhex("80 b5 84 b0 02 af 07 f1 08 03 4f f0 ff 32")
B, C, MENU = 0x00A5000B, 0x00A5000C, 0x01071C54
ENABLED = b"exposure=1\nwifi_5g=1\nwifi_b=13\nwifi_c=24\n"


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
    def __init__(self, config=ENABLED, comm=b"im.elf\n", version=b"30110_05.2025031501\n",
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
        load(u, WLAN, (FIXTURES / "libWlanResource.so").read_bytes())
        self.maps = b"".join(f"{base:08x}-{(base+size+4095)&~4095:08x} r-xp 00000000 00:01 5 /usr/lib/{name}\n".encode()
                             for base, size, name in ((CAUTION,caution,"CautionConfig.so"),
                                 (BACKUP,backup,"libbackup.so"), (OBJ,obj,"libObj.so"),
                                 (VIEW,view,"viewUnified2.so")))
        self.maps += (f"{CAUTION+0xF97000:08x}-{CAUTION+0x10EA000:08x} rw-p 00f8f000 "
                      "00:01 5 /usr/lib/CautionConfig.so\n").encode()
        self.paths = {"/proc/self/maps": self.maps, "/proc/self/comm": comm,
                      "/version.txt": version, "/tmp/zvm_mod.log": b""}
        if config is not None:
            self.paths["/setting/zvm/zvm.cfg"] = config
        u.mem_map(RETURN, 0x30000)
        u.mem_write(CAUTION+WIFI, bytes([0x1b if old_wifi else 0x20]))
        u.hook_add(UC_HOOK_INTR, self.syscall)
        u.hook_add(UC_HOOK_CODE, self.stock_backup, begin=BACKUP+0xDA8, end=BACKUP+0xDA8)
        # Supply the three JUMP_SLOT relocations and the wrapper's flag
        # pointer. The actual ARM PLT and C++ status translation execute.
        self.put(OBJ+0x13D99B0, (BACKUP+BACKUP_READ)|1)
        self.put(OBJ+0x13DEB28, SCRATCH+0x200)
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
            result = a or 0x60000000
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
            result = 0 if any(lo <= a and a+b-1 <= hi for lo,hi,_ in u.mem_regions()) else -12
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


class Prototype(unittest.TestCase):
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

    def test_real_native_init_exposure_matching_and_idempotence(self):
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
        self.assertEqual(arm.word(parent+8),4)
        self.assertEqual(struct.unpack("<4I",arm.u.mem_read(current,16)),(ev,iso,minss,misc))
        self.assertEqual(struct.unpack("<6I",arm.u.mem_read(minss+0x10,24)),
                         (parent,0,0xffffffff,3,3,1))
        self.assertEqual(arm.call(init,parent,children,3,3),1)
        self.assertEqual(arm.word(parent+4),current)
        self.assertEqual(arm.word(parent+8),4)
        # Native non-exposure nodes retain their original children.
        other = SCRATCH+0x600
        arm.put(other,vt,children+0x40,2,0,0,0,0,0,0,0)
        first, second = SCRATCH+0xA00, SCRATCH+0xA40
        arm.put(first,vt,0,0,0x100,0,0,0,0,0,0)
        arm.put(second,vt,0,0,0x500,0,0,0,0,0,0)
        arm.put(children+0x40,first,second)
        arm.call(init,other,children+0x40,2,3)
        self.assertEqual(arm.word(other+4),children+0x40)
        self.assertEqual(arm.word(other+8),2)
        full = SCRATCH+0x700
        arm.put(full,vt,children+0x80,7,0,0,0,0,0,0,0)
        copies = [SCRATCH+0xB00+i*40 for i in range(7)]
        for i, address in enumerate(copies):
            arm.put(address,vt,0,0,(0x100,0x200,0x500,0x600,0x700,0x800,0x900)[i],0,0,0,0,0,0)
        arm.put(children+0x80,*copies)
        arm.call(init,full,children+0x80,7,3)
        self.assertEqual(arm.word(full+8),7)
        log = arm.paths["/tmp/zvm_mod.log"]
        self.assertIn(b"rows=07 applied=0 init skip=count",log)
        self.assertIn(b"skip=has_ev=0",log)
        self.assertEqual(log.count(b"init entered"),1)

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
        log = arm.paths["/tmp/zvm_mod.log"]
        self.assertEqual(log.count(b"tab1 owner"), 1)
        self.assertEqual(log.count(b"tab1 expanded to 12 pages"), 1)
        self.assertIn(b"page 6/12 assembled rows=6", log)
        self.assertIn(b"page 7/12 assembled rows=3", log)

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
        self.assertEqual(arm.paths["/tmp/zvm_mod.log"].count(b"tab1 expanded"), 1)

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
        self.assertNotIn(b"tab1 expanded", arm.paths["/tmp/zvm_mod.log"])

    def test_tab1_extension_init_failure_keeps_early_minss_fallback(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm)
        arm.put(AEL_VT+0xf8, (SCRATCH+0x1008)|1)
        spot_option = arm.word(arm.word(SPOT+4))
        before = arm.u.mem_read(spot_option, 40)
        self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
        self.assertEqual((arm.word(owner+4), arm.word(owner+8)), (TAB1, 11))
        self.assertEqual(arm.word(PAGE6+8), 6)
        self.assertEqual(struct.unpack("<6I", arm.u.mem_read(arm.word(PAGE6+4), 24)),
                         (EV, ISO, MINSS_NODE, METER, FACE, STEP))
        self.assertEqual(arm.word(STEP+16), PAGE6)
        self.assertEqual(arm.u.mem_read(spot_option, 40), before)
        log = arm.paths["/tmp/zvm_mod.log"]
        self.assertIn(b"page 7/12 init failed; tab1 restored", log)
        self.assertNotIn(b"tab1 expanded", log)

    def test_tab1_twelve_page_late_after_minss_fallback(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        hook = arm.symbols["children_hook"]
        # Late lookup on the stock 6/11 page first uses the verified Min SS
        # fallback; Tab 1 expansion must then still rebuild both pages.
        self.assertEqual(arm.call(hook, PAGE6, out, count), 1)
        self.assertEqual(arm.word(count), 6)
        self.assertEqual(struct.unpack("<6I", arm.u.mem_read(arm.word(out), 24)),
                         (EV, ISO, METER, FACE, STEP, MINSS_NODE))
        self.assertEqual(arm.call(hook, owner, out, count), 1)
        self.assertEqual(arm.word(count), 12)
        self.assertEqual(arm.word(out), arm.symbols["tab1_pages"])
        self.check_assembled_pages(arm, owner, depth=3)
        pages = arm.u.mem_read(arm.symbols["tab1_pages"], 48)
        self.assertEqual(arm.call(hook, owner, out, count), 1)
        self.assertEqual(arm.u.mem_read(arm.symbols["tab1_pages"], 48), pages)
        self.assertEqual(arm.paths["/tmp/zvm_mod.log"].count(b"tab1 expanded"), 1)

    def test_tab1_gate_failure_falls_back_to_minss_only(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm)
        arm.put(PAGE6+12, 0)  # The original page no longer carries a title.
        self.assertEqual(arm.call((CAUTION+INIT)|1, owner, TAB1, 11, 1), 1)
        self.assertEqual(arm.word(owner+4), TAB1)
        self.assertEqual(arm.word(owner+8), 11)
        self.assertEqual(arm.word(PAGE6+8), 6)
        self.assertEqual(struct.unpack("<6I", arm.u.mem_read(arm.word(PAGE6+4), 24)),
                         (EV, ISO, MINSS_NODE, METER, FACE, STEP))
        log = arm.paths["/tmp/zvm_mod.log"]
        self.assertIn(b"tab1 gate failed; fallback=minss_only", log)
        self.assertIn(b"applied=1 init inserted", log)
        self.assertNotIn(b"tab1 expanded", log)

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
        self.assertIn(b"gate page6 depth", log)
        self.assertNotIn(b"tab1 gate failed; fallback=minss_only", log)
        self.assertNotIn(b"tab1 expanded", log)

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
        self.assertNotIn(b"tab1 expanded", log)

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
        self.assertNotIn(b"tab1 expanded", log)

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

    def test_tab1_late_rollback_preserves_minss_fallback(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        hook = arm.symbols["children_hook"]
        self.assertEqual(arm.call(hook, PAGE6, out, count), 1)
        fallback = arm.word(out)
        self.assertEqual(arm.word(count), 6)
        self.assertEqual(struct.unpack("<6I", arm.u.mem_read(fallback, 24)),
                         (EV, ISO, METER, FACE, STEP, MINSS_NODE))
        arm.put(CAUTION+0xFB2C28+0xf8, (SCRATCH+0x1008)|1)  # AEL init returns 0
        self.assertEqual(arm.call(hook, owner, out, count), 1)
        self.assertEqual(arm.word(count), 11)
        self.assertEqual(arm.word(PAGE6+4), fallback)
        self.assertEqual(arm.word(PAGE6+8), 6)
        self.assertEqual(struct.unpack("<6I", arm.u.mem_read(fallback, 24)),
                         (EV, ISO, METER, FACE, STEP, MINSS_NODE))
        self.assertEqual((arm.word(MINSS_NODE+16), arm.word(MINSS_NODE+28),
                          arm.word(MINSS_NODE+32)), (PAGE6, 6, 6))
        self.assertEqual(arm.word(STEP+16), PAGE6)
        self.assertNotIn(b"tab1 expanded", arm.paths["/tmp/zvm_mod.log"])

    def test_tab1_gate_never_writes_the_stock_page(self):
        arm = Replay(config=b"exposure=1\n")
        arm.call(arm.init)
        owner = prepare_exposure_tree(arm, late=True)
        arm.put(PAGE6+8, 4)         # unpublished count; five rows behind it
        arm.put(SPOT+12, 0)         # spot properties gate fails
        out, count = SCRATCH+0x3800, SCRATCH+0x3808
        arm.call(arm.symbols["children_hook"], owner, out, count)
        self.assertEqual(arm.word(count), 11)
        self.assertEqual(arm.word(PAGE6+8), 4)
        self.assertIn(b"gate spot properties", arm.paths["/tmp/zvm_mod.log"])
        self.assertNotIn(b"tab1 expanded", arm.paths["/tmp/zvm_mod.log"])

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
            self.assertNotIn(b"tab1 expanded", arm.paths["/tmp/zvm_mod.log"])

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
                self.assertIn(b"tab1 expanded to 12 pages",
                              arm.paths["/tmp/zvm_mod.log"])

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

    def test_native_root_init_before_preload_then_stock_count_lookup(self):
        arm = Replay(config=b"exposure=1\n")
        parent, children = VIEW+0xDBB600, VIEW+0xC2F11C
        face, ael = CAUTION+0x10EA328, CAUTION+0x10EB110
        members = (EV, ISO, METER, face, ael)
        leaf, options, stub = SCRATCH+0x300, SCRATCH+0x400, SCRATCH+0x1000
        arm.u.mem_write(stub, bytes.fromhex("01 20 70 47 00 20 70 47"))
        for table in (BASE_VT, MINSS_VT):
            for off in (0x28,0x8c,0xac,0x94,0xe8):
                enabled = off in (0x28,0x8c,0xe8) or (off == 0xac and table == MINSS_VT)
                arm.put(table+off,stub+(1 if enabled else 5))
            arm.put(table+0xf0,SUBNODE)
        for i, child in enumerate(members):
            arm.put(child,BASE_VT,0,0,0x100+i*0x10,0,0,0,0,0,0)
        arm.put(leaf,BASE_VT,0,0,0x200,0,0,0,0,0,0)
        arm.put(options,leaf)
        arm.put(MINSS_NODE,MINSS_VT,options,1,MINSS_PROPS,0,0,0,0,0,0)
        arm.put(parent,BASE_VT,children,5,0,0,0,0,0,0,0)
        arm.put(children,*members)

        # Exercise Sony's initSettingNode -> vtable +0xf8 before preload.
        self.assertEqual(arm.call(CAUTION+0xB8DFFB,parent,0,0),1)
        self.assertEqual(arm.word(parent+8),5)
        arm.call(arm.init)
        self.assertNotEqual(arm.word(BASE_VT+0xf0),SUBNODE)
        original_siblings = [arm.u.mem_read(node+0x10,24) for node in members]

        # Simulate constructors published incompletely at the first lookup.
        arm.put(MINSS_NODE,0)
        count_all = CAUTION+0xB8E031
        self.assertEqual(arm.call(count_all,parent,SCRATCH),1)
        self.assertEqual(arm.word(SCRATCH),5)
        arm.put(MINSS_NODE,MINSS_VT)
        arm.put(MINSS_NODE+12,0)
        for _ in range(2):
            self.assertEqual(arm.call(count_all,parent,SCRATCH),1)
            self.assertEqual(arm.word(SCRATCH),5)
        arm.put(MINSS_NODE+12,MINSS_PROPS)
        for _ in range(2):
            self.assertEqual(arm.call(count_all,parent,SCRATCH),1)
            self.assertEqual(arm.word(SCRATCH),6)
        current = arm.word(parent+4)
        self.assertEqual(struct.unpack("<6I",arm.u.mem_read(current,24)),members+(MINSS_NODE,))
        self.assertEqual([arm.u.mem_read(node+0x10,24) for node in members], original_siblings)
        self.assertEqual(arm.word(leaf+0x10),MINSS_NODE)
        self.assertEqual(struct.unpack("<4I",arm.u.mem_read(MINSS_NODE+0x18,16)),
                         (0xffffffff,6,6,1))
        log = arm.paths["/tmp/zvm_mod.log"]
        # init_late_minss invokes minss's BASE_VT init slot once; insertion itself is via lookup.
        self.assertEqual(log.count(b"init entered"),1)
        self.assertNotIn(b"applied=1 init inserted",log)
        self.assertEqual(log.count(b"lookup entered"),1)
        self.assertEqual(log.count(b"lookup matched=exposure_order"),1)
        self.assertEqual(log.count(b"skip=minss_vtable"),1)
        self.assertEqual(log.count(b"skip=minss_properties"),1)
        self.assertEqual(log.count(b"applied=1 lookup inserted"),1)
        self.assertIn(b"view_base=53000000",log)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--minss-fixtures", type=Path, required=True)
    parser.add_argument("--view-fixtures", type=Path, required=True)
    parser.add_argument("--wlan-fixtures", type=Path, default=ROOT/"build/fixtures")
    args = parser.parse_args()
    MINSS, VIEWS, FIXTURES = args.minss_fixtures,args.view_fixtures,args.wlan_fixtures
    unittest.main(argv=[sys.argv[0]], testRunner=unittest.TextTestRunner(stream=sys.stdout, verbosity=2))
