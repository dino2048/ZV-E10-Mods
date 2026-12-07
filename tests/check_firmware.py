"""Read-only 2.02 firmware and ELF site verification."""
import argparse
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from build import run, tool
from install import FACTORY, LEGACY, RUNTIME_FILES, sha


def verify(path, allowed):
    data = path.read_bytes()
    checksum = sha(data)
    if checksum not in allowed:
        raise ValueError(f"{path}: unexpected SHA-256 {checksum}")
    print(f"{path.name} {len(data)} bytes sha256={checksum}")
    return data


def check(fixtures, views, wlan):
    for name, directory, checksum in (
        ("viewUnified2.so", views, RUNTIME_FILES["/usr/lib/viewUnified2.so"]),
        ("viewUnified4.so", views, "ed8b50adec8192879611f300157cd03d57290e0e1ee636bcaea10fd4c560d41a"),
        ("viewUnified7.so", fixtures, "d5af76a6c0b5e2a75db53315fd0d414cf0701ab467a0bc0f7fd3e95f9d7e8d9f"),
        ("libObj.so", fixtures, RUNTIME_FILES["/usr/lib/libObj.so"]),
        ("libbackup.so", wlan, RUNTIME_FILES["/usr/lib/libbackup.so"]),
        ("libWlanResource.so", wlan, RUNTIME_FILES["/usr/lib/libWlanResource.so"]),
    ):
        verify(directory/name, {checksum})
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
        ("libObj.so", fixtures, "013d99b0", "Backup_read"),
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
    print("Min SS constructor, base virtual slots, menu init call and static five-row candidate verified.")
    print("Firmware SHA-256, patch sites and PLT links verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minss-fixtures", type=Path, required=True)
    parser.add_argument("--view-fixtures", type=Path, required=True)
    parser.add_argument("--wlan-fixtures", type=Path, default=ROOT/"build/fixtures")
    args = parser.parse_args()
    check(args.minss_fixtures, args.view_fixtures, args.wlan_fixtures)
