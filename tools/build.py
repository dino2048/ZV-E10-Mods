#!/usr/bin/env python3
"""Build the freestanding ARMv7 preload and verify its loader contract."""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
SOURCE = ROOT / "src"


def run(*cmd):
    return subprocess.check_output([str(a) for a in cmd], text=True)


def tool(name):
    path = os.environ.get("ZVC_ARM_TOOLCHAIN")
    suffix = ".exe" if os.name == "nt" else ""
    basename = "arm-none-eabi-" + name + suffix
    return Path(path) / basename if path else basename


def check_elf(path):
    data = path.read_bytes()
    if len(data) < 52:
        raise ValueError("Truncated ELF header")
    hdr = struct.unpack_from("<16sHHIIIIIHHHHHH", data)
    if hdr[0][:7] != b"\x7fELF\x01\x01\x01" or hdr[1:3] != (3, 40):
        raise ValueError("Expected ELF32 ARM ET_DYN")
    if hdr[9] != 32 or not hdr[10] or hdr[5]+hdr[9]*hdr[10] > len(data):
        raise ValueError("Invalid ELF program headers")
    segments = [struct.unpack_from("<8I", data, hdr[5]+i*hdr[9]) for i in range(hdr[10])]
    if any(p[1]+p[4] > len(data) for p in segments):
        raise ValueError("Truncated ELF segment")
    dynamic, = (p for p in segments if p[0] == 2)
    if dynamic[4] % 8:
        raise ValueError("Invalid ELF dynamic section size")
    entries = dict(struct.iter_unpack("<II", data[dynamic[1]:dynamic[1]+dynamic[4]]))
    if 1 in entries or not entries.get(12):
        raise ValueError("Preload needs DT_INIT and zero DT_NEEDED entries")
    if any(tag in entries for tag in (2, 7, 17, 22, 23)):
        raise ValueError("Unexpected dynamic relocation or DT_TEXTREL")
    if not any(p[0] == 1 and p[6] == 5 and p[2] <= entries[12] < p[2]+p[4] for p in segments):
        raise ValueError("DT_INIT outside executable file-backed segment")
    if any(p[0] in (1, 0x6474E551) and p[6] & 3 == 3 for p in segments):
        raise ValueError("Writable executable segment or stack")
    return data, entries[12]


def main():
    BUILD.mkdir(exist_ok=True)
    flags = ["-march=armv7-a", "-marm", "-Os", "-ffreestanding", "-fno-builtin",
             "-fPIC", "-fno-stack-protector", "-fvisibility=hidden", "-Wall", "-Wextra", "-Werror"]
    sources = ("sys.S", "zvm.c")
    for source in sources:
        run(tool("gcc"), *flags, "-c", SOURCE / source, "-o", BUILD / (source + ".o"))
    out = BUILD / "libzvm_preload.so"
    run(tool("ld"), "-shared", "-Bsymbolic", "-z", "noexecstack", "-z", "separate-code",
        "-init", "zvm_init", "-soname", out.name, "-o", out,
        *(BUILD / (source + ".o") for source in sources))
    if run(tool("nm"), "-u", out).strip():
        raise ValueError("Unresolved imports")
    data, init = check_elf(out)
    if "R_ARM_" in run(tool("readelf"), "-Wr", out):
        raise ValueError("Unexpected ARM relocation in preload")
    if len(data) >= 65536:
        raise ValueError("Preload exceeds the upload-file size limit")
    manifest = {"firmwares": ["30110_05.2025031501", "30110_06.2026060501"], "file": out.name,
                "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "dt_init": hex(init), "dt_needed": []}
    (BUILD / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
