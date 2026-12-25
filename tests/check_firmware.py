"""Read-only 2.02 firmware and ELF site verification."""
import argparse
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from build import run, tool
from install import (FACTORY, FIRMWARES, LEGACY, RUNTIME_FILES,
                     RUNTIME_FILES_BY_FIRMWARE, sha)


def sections(data):
    hdr = struct.unpack_from("<16sHHIIIIIHHHHHH", data)
    shoff, entsize, number, strndx = hdr[6], hdr[11], hdr[12], hdr[13]
    raw = [struct.unpack_from("<10I", data, shoff+i*entsize) for i in range(number)]
    names = data[raw[strndx][4]:raw[strndx][4]+raw[strndx][5]]
    def name(offset):
        return names[offset:names.index(b"\0", offset)].decode()
    return {name(s[0]): (s[3], s[4], s[5], s[9]) for s in raw}


def vma_offset(data, vma):
    hdr = struct.unpack_from("<16sHHIIIIIHHHHHH", data)
    for i in range(hdr[10]):
        kind, offset, address, _, size, _, _, _ = struct.unpack_from(
            "<8I", data, hdr[5]+i*hdr[9])
        if kind == 1 and address <= vma and vma-address < size:
            return offset + (vma-address)
    raise ValueError(f"VMA {vma:#x} is not file-backed")


def read_u32(data, vma):
    return struct.unpack_from("<I", data, vma_offset(data, vma))[0]


def symbols(data, section):
    table, strings = section[".dynsym"], section[".dynstr"]
    string_data = data[strings[1]:strings[1]+strings[2]]
    result = []
    for i in range(table[2]//table[3]):
        offset, value = struct.unpack_from("<II", data, table[1]+i*table[3])[:2]
        end = string_data.find(b"\0", offset)
        result.append((string_data[offset:end].decode("ascii", "replace"), value))
    return result


def relocations(data, section):
    table = section[".rel.dyn"]
    result = {}
    for offset in range(table[1], table[1]+table[2], 8):
        where, info = struct.unpack_from("<II", data, offset)
        result[where] = (info & 0xff, info >> 8)
    return result


def check_exposure_nodes(caution, view):
    cs, vs = sections(caution), sections(view)
    syms = symbols(caution, cs)
    vals = {}
    for name, value in syms:
        vals.setdefault(name, value)
    rel = relocations(caution, cs)

    expected = {
        "cmnViewSettingNodesISOSensitivityTypeRK": 0x10A280C,
        "cmnViewSettingNodesISOSensitivityType24": 0x109224C,
        "cmnViewSettingNodesNumOfISOSensitivityType24": 0x10A469C,
        "cmnViewSettingNodesISOAutoMinMaxType24": 0x10A3E18,
        "cmnViewSettingNodesNumOfISOAutoMinMaxType24": 0x109E940,
        "cmnViewSettingNodeISOSensitivityAUTO": 0x10FEC5C,
        "cmnViewSettingNodeISOSensitivityMultiFrameNoiseReduct": 0x10FEAB4,
        "cmnViewSettingNodesMultiFrameNoiseReductDefault": 0x109C3EC,
        "cmnViewSettingNodesMultiFrameNoiseReductType14": 0x10931BC,
        "cmnViewSettingNodesNumOfMultiFrameNoiseReductType14": 0x10949DC,
        "cmnViewSettingNodeMultiFrameNoiseReductMultiFrameNoiseReductAuto": 0x10FC2CC,
        "cmnViewSettingNodeMultiFrameNoiseReductMFNR_HIGH_51200EXP": 0x10EF71C,
        "_ZTV31CmnViewSettingNodeISOAutoMinMax": 0xFB2D30,
        "_ZTV39CmnViewSettingNodeMultiFrameNoiseReduct": 0xFACB78,
        "_ZTV32CmnViewSettingNodeISOSensitivity": 0xFB2790,
        "cmnViewSettingNodeRootExposureCompensation": 0x10EA7D8,
        "cmnViewSettingNodeRootISOSensitivity": 0x10E7D54,
        "cmnViewSettingNodeRootMeteringMode": 0x10E818C,
        "cmnViewSettingNodeRootFaceDetectionInMulti": 0x10EA328,
        "cmnViewSettingNodeRootCustomExposureStep": 0x10EC0B0,
        "cmnViewSettingNodeRootISO_Auto_Min_Shutter_Speed_Menu": 0x10E81B4,
        "cmnViewSettingNodeRootSpotMeteringLink": 0x10E8E10,
        "cmnViewSettingNodeRootAelWShutter": 0x10EB110,
        "cmnViewSettingNodeRootExposureStandard": 0x10EA8C8,
        "cmnViewSettingNodeRootSoftSkinEffect": 0x10EB8E0,
        "cmnViewSettingNodeRootAwbLockShutter": 0x10EA5D0,
        "cmnViewSettingPropertiesAwbLockShutterRoot": 0x10EF754,
        "cmnViewSettingNodesAwbLockShutterDefault": 0x1093298,
        "cmnViewSettingNodeExposureStandardPage1": 0x11196E4,
        "cmnViewSettingPropertiesISO_Auto_Min_Shutter_Speed_MenuRoot": 0x1110178,
        "cmnViewSettingPropertiesSpotMeteringLinkRoot": 0x10F069C,
        "cmnViewSettingPropertiesAelWShutterRoot": 0x110B574,
        "cmnViewSettingPropertiesExposureStandardRoot": 0x11275A4,
        "_ZTV18CmnViewSettingNode": 0xFAB960,
        "_ZTV29CmnViewSettingNodeAelWShutter": 0xFB2C20,
        "_ZTV36CmnViewSettingNodeCustomExposureStep": 0xFB9640,
        "cmnViewSettingNodeAelWShutterAuto": 0x10EE1E4,
        "cmnViewSettingNodeAelWShutterOn": 0x10F9E8C,
        "cmnViewSettingNodeAelWShutterOff": 0x10F435C,
        "cmnViewSettingNodeSpotMeteringLinkCentralFixed": 0x10F438C,
        "cmnViewSettingNodeSpotMeteringLinkLinkToFocusPoint": 0x10EF0D4,
        "cmnViewSettingNodeExposureStandardPage1Multi": 0x1117AB8,
        "cmnViewSettingNodeExposureStandardPage1Center": 0x11183B8,
        "cmnViewSettingNodeExposureStandardPage1Spot": 0x1127CCC,
        "cmnViewSettingNodeExposureStandardPage1Average": 0x111E3BC,
        "cmnViewSettingNodeExposureStandardPage1Highlight": 0x1117088,
    }
    for name, value in expected.items():
        if vals.get(name) != value:
            raise ValueError(f"CautionConfig {name}: expected {value:#x}, got {vals.get(name)}")

    counts = {
        "cmnViewSettingNodesNumOfISOSensitivityTypeRK": (0x1099B64, 34),
        "cmnViewSettingNodesNumOfISOSensitivityType24": (0x10A469C, 30),
        "cmnViewSettingNodesNumOfISOAutoMinMaxType24": (0x109E940, 28),
        "cmnViewSettingNodesNumOfMultiFrameNoiseReductDefault": (0x10A3F48, 40),
        "cmnViewSettingNodesNumOfMultiFrameNoiseReductType14": (0x10949DC, 22),
        "cmnViewSettingNodesNumOfSpotMeteringLinkDefault": (0x10A42D4, 2),
        "cmnViewSettingNodesNumOfAelWShutterDefault": (0x109838C, 3),
        "cmnViewSettingNodesNumOfAelWShutterType01": (0x10A0728, 3),
        "cmnViewSettingNodesNumOfExposureStandardDefault": (0x10AACE8, 1),
        "cmnViewSettingNodesNumOfExposureStandardPage1Default": (0x10ABE48, 5),
        "cmnViewSettingNodesNumOfAwbLockShutterDefault": (0x10A278C, 3),
    }
    for name, (address, value) in counts.items():
        if vals.get(name, -1) != address or read_u32(caution, address) != value:
            raise ValueError(f"CautionConfig {name}: expected {value} at {address:#x}")

    for table in (0xFB2798, 0xFACB80):
        init = rel.get(table + 0xF8)
        if not init or init[0] != 2 or syms[init[1]][0] != "_ZN18CmnViewSettingNode4initEPPS_ii":
            raise ValueError("ISO/MFNR native init slot changed")
    for index in range(30):
        entry = rel.get(0x109224C+4*index)
        if not entry or entry[0] != 2 or not syms[entry[1]][0].startswith(
                "cmnViewSettingNodeISOSensitivity"):
            raise ValueError(f"ISO Type24 entry {index} is not a verified node")
    for index, name in ((0, "cmnViewSettingNodeISOSensitivityMultiFrameNoiseReduct"),
                        (1, "cmnViewSettingNodeISOSensitivityAUTO"),
                        (29, "cmnViewSettingNodeISOSensitivity51200EXP")):
        entry = rel[0x109224C+4*index]
        if syms[entry[1]][0] != name:
            raise ValueError(f"ISO Type24 entry {index} != {name}")
    for index in range(28):
        entry = rel.get(0x10A3E18+4*index)
        if not entry or entry[0] != 2 or not syms[entry[1]][0].startswith(
                "cmnViewSettingNodeISOAutoMinMaxIsoAutoMin"):
            raise ValueError(f"ISO AutoMinMax Type24 entry {index} is not a verified node")
    for index, name in ((0, "cmnViewSettingNodeISOAutoMinMaxIsoAutoMin100"),
                        (27, "cmnViewSettingNodeISOAutoMinMaxIsoAutoMin51200")):
        entry = rel[0x10A3E18+4*index]
        if syms[entry[1]][0] != name:
            raise ValueError(f"ISO AutoMinMax Type24 entry {index} != {name}")
    for index in range(40):
        entry = rel.get(0x109C3EC+4*index)
        if not entry or entry[0] != 2 or not syms[entry[1]][0].startswith(
                "cmnViewSettingNodeMultiFrameNoiseReduct"):
            raise ValueError(f"MFNR default entry {index} is not a verified node")
    for index, name in (
        (0, "cmnViewSettingNodeMultiFrameNoiseReductMultiFrameNoiseReductAuto"),
        (13, "cmnViewSettingNodeMultiFrameNoiseReductMultiFrameNoiseReduct409600"),
        (39, "cmnViewSettingNodeMultiFrameNoiseReductMultiFrameNoiseReductNormal"),
    ):
        entry = rel[0x109C3EC+4*index]
        if syms[entry[1]][0] != name:
            raise ValueError(f"MFNR default entry {index} != {name}")
    for index in range(22):
        entry = rel.get(0x10931BC+4*index)
        if not entry or entry[0] != 2 or not syms[entry[1]][0].startswith(
                "cmnViewSettingNodeMultiFrameNoiseReduct"):
            raise ValueError(f"MFNR Type14 entry {index} is not a verified node")
    for index, name in (
        (0, "cmnViewSettingNodeMultiFrameNoiseReductMultiFrameNoiseReductAuto"),
        (21, "cmnViewSettingNodeMultiFrameNoiseReductMFNR_HIGH_51200EXP"),
    ):
        entry = rel[0x10931BC+4*index]
        if syms[entry[1]][0] != name:
            raise ValueError(f"MFNR Type14 entry {index} != {name}")
    for slot, name, value in (
        (0xFB27B8, "_ZN18CmnViewSettingNode17getSubItemByIndexEiPPS_", 0xB8E0CB),
        (0xFB27BC, "_ZN18CmnViewSettingNode17getSubItemBySRNumEiPPS_", 0xB8E0D7),
        (0xFB27C0, "_ZN18CmnViewSettingNode15getSelectedItemEPPS_", 0xB8E0E3),
        (0xFB2D5C, "_ZN18CmnViewSettingNode17getSubItemBySRNumEiPPS_", 0xB8E0D7),
    ):
        entry = rel.get(slot)
        if not entry or entry[0] != 2 or syms[entry[1]][0] != name or syms[entry[1]][1] != value:
            raise ValueError(f"ISO vtable slot {slot:#x} changed")
    for where, target, name in (
        (0x106DA94, 0x10A3E18, "cmnViewSettingNodesISOAutoMinMaxType24"),
        (0x108DF94, 0x109E940, "cmnViewSettingNodesNumOfISOAutoMinMaxType24"),
    ):
        entry = rel.get(where)
        if (not entry or entry[0] not in (2, 21) or syms[entry[1]][0] != name or
                syms[entry[1]][1] != target):
            raise ValueError(f"ISO AutoMinMax case 0x58 slot {where:#x} changed")
    print("ISO TypeRK (34)/Type24 (30), ISO AutoMinMax Type24 (28), MFNR (40),")
    print("vtables, case 0x58 slots and native init slots verified.")

    # The derived AEL vtable still dispatches init through the shared base init.
    slot = rel.get(0xFB2C20+0x100)
    if not slot or slot[0] != 2 or syms[slot[1]][0] != "_ZN18CmnViewSettingNode4initEPPS_ii":
        raise ValueError("AelWShutter vtable no longer inherits CmnViewSettingNode::init")

    def option_array(address, names):
        for index, name in enumerate(names):
            entry = rel.get(address+4*index)
            if not entry or entry[0] != 2 or syms[entry[1]][0] != name:
                raise ValueError(f"CautionConfig option {index} at {address+4*index:#x} != {name}")

    option_array(0x10A10A4, ("cmnViewSettingNodeAelWShutterAuto",
                             "cmnViewSettingNodeAelWShutterOn",
                             "cmnViewSettingNodeAelWShutterOff"))
    option_array(0x1098384, ("cmnViewSettingNodeSpotMeteringLinkCentralFixed",
                             "cmnViewSettingNodeSpotMeteringLinkLinkToFocusPoint"))
    option_array(0x10A81F8, ("cmnViewSettingNodeExposureStandardPage1",))
    option_array(0x10A6B34, ("cmnViewSettingNodeExposureStandardPage1Multi",
                             "cmnViewSettingNodeExposureStandardPage1Center",
                             "cmnViewSettingNodeExposureStandardPage1Spot",
                             "cmnViewSettingNodeExposureStandardPage1Average",
                             "cmnViewSettingNodeExposureStandardPage1Highlight"))

    vsyms = symbols(view, vs)
    vrel = relocations(view, vs)
    page_nodes = (0xDB02A4, 0xDB02CC, 0xDB02F4, 0xDB1328, 0xDB0344, 0xDB1DF8,
                  0xDB036C, 0xDB26B8, 0xDB0C0C, 0xDB5698, 0xDB3768)
    for index, node in enumerate(page_nodes):
        address = 0xC2AD78+4*index
        entry = vrel.get(address)
        if read_u32(view, address) != node or not entry or entry[0] != 23:
            raise ValueError(f"viewUnified2 Tab 1 page {index} is not the verified RELATIVE node")
    if page_nodes[5] != 0xDB1DF8 or page_nodes[6] != 0xDB036C:
        raise ValueError("Tab 1 exposure/flash page order changed")
    adjacent = vrel.get(0xC2ADA4)
    if not adjacent or adjacent[0] != 2 or vsyms[adjacent[1]][0] != "cmnViewSettingNodeRootSetupUSBConnection":
        raise ValueError("viewUnified2 Tab 1 array is no longer followed by SetupUSBConnection")
    children = ("cmnViewSettingNodeRootExposureCompensation",
                "cmnViewSettingNodeRootISOSensitivity",
                "cmnViewSettingNodeRootMeteringMode",
                "cmnViewSettingNodeRootFaceDetectionInMulti",
                "cmnViewSettingNodeRootCustomExposureStep")
    for index, name in enumerate(children):
        entry = vrel.get(0xC2B644+4*index)
        if not entry or entry[0] != 2 or vsyms[entry[1]][0] != name:
            raise ValueError(f"viewUnified2 6/11 row {index} != {name}")
    spare = vrel.get(0xC2B658)
    if not spare or spare[0] != 23:
        raise ValueError("viewUnified2 6/11 page lost its dynamic sixth slot")
    bss = vs[".bss"]
    for node in (page_nodes[5], page_nodes[6]):
        if not bss[0] <= node < bss[0]+bss[2]:
            raise ValueError(f"viewUnified2 page node {node:#x} moved out of .bss")
    if RUNTIME_FILES_BY_FIRMWARE[FIRMWARES[0]]["/usr/lib/viewUnified2.so"] != \
       RUNTIME_FILES_BY_FIRMWARE[FIRMWARES[1]]["/usr/lib/viewUnified2.so"]:
        raise ValueError("viewUnified2.so differs between 2.02 and 2.03")
    print("Four exposure nodes, derived AEL vtable/properties and default option arrays verified.")
    print("Tab 1 eleven-page table, index 5/6, adjacent array and 6/11 five-row children verified.")


def verify(path, allowed):
    data = path.read_bytes()
    checksum = sha(data)
    if checksum not in allowed:
        raise ValueError(f"{path}: unexpected SHA-256 {checksum}")
    print(f"{path.name} {len(data)} bytes sha256={checksum}")
    return data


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


def check(fixtures, views, wlan, firmware="2.02"):
    for name, directory, checksum in (
        ("viewUnified2.so", views, RUNTIME_FILES["/usr/lib/viewUnified2.so"]),
        ("viewUnified4.so", views, "ed8b50adec8192879611f300157cd03d57290e0e1ee636bcaea10fd4c560d41a"),
        ("viewUnified7.so", fixtures, "d5af76a6c0b5e2a75db53315fd0d414cf0701ab467a0bc0f7fd3e95f9d7e8d9f"),
        ("libObj.so", fixtures, RUNTIME_FILES["/usr/lib/libObj.so"] if firmware == "2.02" else
         "cfdc59b94fa56116e9d99154ca03a2c1aaf6039dd272679b78b0b76e21c722ac"),
        ("libbackup.so", wlan, RUNTIME_FILES["/usr/lib/libbackup.so"]),
        ("libWlanResource.so", wlan, RUNTIME_FILES["/usr/lib/libWlanResource.so"]),
    ):
        verify(directory/name, {checksum})
    view6 = verify(find_view6(fixtures, views, wlan, ROOT/"build/fixtures-203"),
                   {"e6459c22859d8978195baa1ef2e93ad6d5f4fcb3dd89c2c2f02c325b46616090"})
    assert len(view6) == 589336
    assert view6[0x19FA8:0x19FB0] == bytes.fromhex("01 21 c4 f8 88 51 07 f1")
    assert view6[0x1975C:0x1975E] == bytes.fromhex("01 21")
    assert view6[0x19FC2:0x19FD2] == bytes.fromhex(
        "98 47 38 69 00 28 59 d0 03 68 d3 f8 ac 30 98 47")
    view4 = (views/"viewUnified4.so").read_bytes()
    for offset, signature in (
        (0x250ece, "98 47 38 69 00 28 3c d0 03 68 07 f1 08 01 01 24"),
        (0x250f8a, "98 47 38 69 bc 60 00 28 37 d0 03 68 07 f1 08 01"),
        (0x251116, "98 47 38 69 bc 60 00 28 2a d0 03 68 07 f1 08 01"),
        (0x251db2, "98 47 38 69 3c 60 00 28 38 d0 03 68 07 f1 0c 01"),
        (0x251e90, "98 47 38 69 00 28 4e d0 03 68 07 f1 08 01 5b 69"),
        (0x252854, "98 47 3b 6b 00 2b 00 f0 d0 80 95 f8 9c 31 2b b1"),
        (0x2528ce, "98 47 38 6b 4f f0 ff 33 3b 62 0f 21 07 f1 20 02"),
    ):
        if view4[offset:offset+16] != bytes.fromhex(signature):
            raise ValueError(f"viewUnified4 ISO anchor {offset:#x} changed")
    if view4[0x24f794:0x24f794+18] != bytes.fromhex(
            "04 4b 05 4a 7b 44 80 b5 00 af 9b 58 93 f8 a7 00 80 bd"):
        raise ValueError("viewUnified4 MFNR dual-column mode getter 0x24f794 changed")
    if view4[0x25079c:0x25079c+16] != bytes.fromhex(
            "98 47 39 69 00 29 41 d0 d4 f8 c4 02 23 f6 56 ec"):
        raise ValueError("viewUnified4 MFNR lazy init site 0x25079c changed")
    view2 = (views/"viewUnified2.so").read_bytes()
    for offset, signature in (
        (0x6a3efa, "98 47 b8 68"),
        (0x870fa8, "98 47 fb 68"),
        (0x870a76, "98 47 78 68"),
    ):
        if view2[offset:offset+4] != bytes.fromhex(signature):
            raise ValueError(f"viewUnified2 ISO utility {offset:#x} changed")
    for offset, signature in (
        (0x705ddc, "31 f5 d6 fd 02 28 01 d0 03 28 04 d1 10 48 07 f1"),
        (0x59b184, "2d e9 f0 41 84 b0 00 af 4f f0 ff 33 04 46 0e 46"),
        (0x59b210, "f0 b5 83 b0 16 4c 00 af 06 46 0d 46 ff f7 26 fe"),
        (0x1c1804, "04 4b 05 4a 7b 44 80 b5 00 af 9b 58 93 f8 c4 01"),
    ):
        if view2[offset:offset+16] != bytes.fromhex(signature):
            raise ValueError(f"viewUnified2 patch site {offset:#x} changed")
    if view2[0x1c1804:0x1c1816] != bytes.fromhex(
            "04 4b 05 4a 7b 44 80 b5 00 af 9b 58 93 f8 c4 01 80 bd"):
        raise ValueError("viewUnified2 AWB_LOCK_SUPPORT getter 0x1c1804 changed")
    caution = verify(fixtures/"CautionConfig.so", {FACTORY, LEGACY})
    init = caution[0xB8E83C:0xB8E848]
    assert init == bytes.fromhex("2d e9 f0 4f 87 b0 00 af 99 46 00 23")
    site = 0xD778E4
    for byte, expected in ((b"\x20", FACTORY), (b"\x1b", LEGACY)):
        assert sha(caution[:site]+byte+caution[site+1:]) == expected
    wifi = caution[site-16:site+8]
    assert wifi[:16] == bytes.fromhex("df e8 03 f0 0c 07 25 25 11 25 25 25 16 25 1b 25")
    assert wifi[17:] == bytes.fromhex("00 16 4b e3 58 6b 60")
    backup = (wlan/"libbackup.so").read_bytes()[0x1204:0x1212]
    assert backup == bytes.fromhex("80 b5 84 b0 02 af 07 f1 08 03 4f f0 ff 32")
    print(f"CautionConfig+0xb8e83c {init.hex(' ')}")
    print(f"CautionConfig+0xd778d4 {wifi.hex(' ')} (20/1b only at +0xd778e4)")
    print(f"libbackup+0x1204 {backup.hex(' ')}")
    for name, directory, slot, symbol in (
        ("viewUnified2.so", views, "00c1af78", "_ZN13BackupManager9Bkup_ReadEiPv"),
        ("libObj.so", fixtures, "013d99b0" if firmware == "2.02" else "013d99f8", "Backup_read"),
        ("libWlanResource.so", wlan, "00008208", "Backup_read"),
    ):
        rel = run(tool("readelf"), "-Wr", directory/name)
        match = re.search(rf"^{slot}\s+[0-9a-f]+\s+R_ARM_JUMP_SLOT\s+0+\s+{symbol}\s*$",
                          rel, re.MULTILINE)
        if not match:
            raise ValueError(f"{name}: unexpected import for {symbol}")
        print(f"{name} R_ARM_JUMP_SLOT {slot} {symbol}")
    rel = run(tool("readelf"), "-Wr", fixtures/"CautionConfig.so")
    for slot, target, symbol in (
        ("00faba54", "00b8e803", "userAfterInit"),
        ("00faba58", "00b8e7dd", "getSubNode"),
        ("00faba5c", "00b8e80b", "setItemUnselected"),
        ("00faba60", "00b8e83d", "4init"),
        ("01082c30", "010e81b4", "NodeRootISO_Auto_Min_Shutter_Speed_Menu"),
        ("01066544", "01110178", "PropertiesISO_Auto_Min_Shutter_Speed_MenuRoot"),
    ):
        assert re.search(rf"^{slot}\s+\w+\s+R_ARM_\w+\s+{target}\s+\S*{symbol}\S*\s*$",
                         rel, re.MULTILINE), (slot, symbol)
    assert caution[0xBC68E2:0xBC68E6] == bytes.fromhex("b1 f7 2e ef")
    view = (views/"viewUnified2.so").read_bytes()
    assert view[0x3019DC:0x3019E0] == bytes.fromhex("8a f6 14 e9")
    assert view[0x314620:0x314622] == bytes.fromhex("05 22")
    assert view[0x314A34:0x314A36] == bytes.fromhex("0a 22")
    assert struct.unpack_from("<I", view, 0xC31D68-0x8000)[0] == 0xDBB600
    assert view[0x861EF8:0x861EFC] == bytes.fromhex("ff f7 9c fe")
    assert view[0x5BCBF8:0x5BCBFC] == bytes.fromhex("79 f6 e2 f8")
    assert tuple(read_u32(view, 0xBB0578+slot) for slot in (0x18, 0x1c, 0x2c)) == (
        0x5BCC59, 0x5BCC67, 0x5BCBE3)
    obj = (fixtures/"libObj.so").read_bytes()
    assert obj[0x140FB8:0x140FC0] == bytes.fromhex("80 b5 00 af ff f7 c0 ff")
    check_exposure_nodes(caution, view)
    print("Min SS constructor, base virtual slots, menu init call and static five-row candidate verified.")
    print("viewUnified4/viewUnified6 ISO anchors, Type24 ISO/AutoMinMax and MFNR Type14 tables verified.")
    print("Firmware SHA-256, patch sites and PLT links verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minss-fixtures", type=Path, required=True)
    parser.add_argument("--view-fixtures", type=Path, required=True)
    parser.add_argument("--wlan-fixtures", type=Path, default=ROOT/"build/fixtures")
    parser.add_argument("--firmware", default="2.02", choices=("2.02", "2.03"))
    args = parser.parse_args()
    check(args.minss_fixtures, args.view_fixtures, args.wlan_fixtures, args.firmware)
