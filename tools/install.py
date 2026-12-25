#!/usr/bin/env python3
"""Maintain ZV-E10-Mods through the existing toolkit session protocol."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import gzip
import json
from pathlib import Path
import re
from secrets import token_hex
from shlex import quote
import subprocess
import sys
import tempfile

from build import check_elf

ROOT = Path(__file__).resolve().parents[1]
DIR = "/setting/zvm"
LIB = DIR + "/libzvm_preload.so"
CFG = DIR + "/zvm.cfg"
PRELOAD = "/etc/ld.so.preload"
TARGET = "/usr/lib/CautionConfig.so"
OFFSET = 0xD778E4
FACTORY = "5ad8746a229da259fe00b297e8f897d682f7ae9a13393025b3d1c95a808e68d7"
LEGACY = "14f42cc09ee1b9ddde5352482c13b68e5a5e97d9d79e8456087b5e0b7af6ff6a"
RESTORE_HELPER = "ae3ce7d823a4e19a162befd236db9af99f222bc3b48a44468288b62888a7f712"
KEYS = ("0x01071c54", "0x00a5000b", "0x00a5000c")
REFERENCE = ("00", "09", "09")
DEFAULT_CONFIG = b"exposure=1\nmfnr=0\nawb_lock=1\nwifi_5g=1\nwifi_b=2\nwifi_c=22\n"
FIRMWARE = "30110_05.2025031501"
FIRMWARES = ("30110_05.2025031501", "30110_06.2026060501")
RUNTIME_FILES = {
    "/usr/lib/viewUnified2.so": "bdf0690fbeef898bba1114c5804e88fdb437b5e31598eac32df05925504f6e1a",
    "/usr/lib/libObj.so": "bc0deb2f0e94218752e42ce6f5a3576d7456971eb63fbde705ffbd9b3a7fdeea",
    "/usr/lib/libbackup.so": "b6420f8f7cacade524e1ba7c5b0d8b06691c22ed793dca084fdf1c1d9ae092f3",
    "/usr/lib/libWlanResource.so": "41629f4785072359c34854101c37fe250acc824d5ffa3825b41dfcc82b96a4a7",
}
RUNTIME_FILES_BY_FIRMWARE = {
    "30110_05.2025031501": RUNTIME_FILES,
    "30110_06.2026060501": {
        **RUNTIME_FILES,
        "/usr/lib/libObj.so": "cfdc59b94fa56116e9d99154ca03a2c1aaf6039dd272679b78b0b76e21c722ac",
    },
}


class UnknownResult(RuntimeError):
    """The transport did not establish whether the request took effect."""


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Camera:
    def __init__(self, args):
        self.args = args
        self.write_mode = False
        self.remount_authorized = False
        self.fast_upload = False

    def request(self, **request):
        a = self.args
        try:
            proc = subprocess.run(
                [a.python, "-B", str(a.toolkit_client), "--session-dir", str(a.session_dir),
                 "--request-json", json.dumps(request), "--timeout", "60"],
                capture_output=True, text=True, encoding="utf-8", timeout=125,
            )
            reply = json.loads(proc.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            raise UnknownResult(f"No structured toolkit reply for {request['action']}") from exc
        if not isinstance(reply, dict):
            raise UnknownResult("Malformed toolkit reply")
        if "refused" in reply:
            raise RuntimeError(str(reply["refused"]))
        if "error" in reply or proc.returncode:
            raise UnknownResult(str(reply.get("error", "Toolkit returned an error")))
        return reply

    def shell(self, command):
        if not command.isascii() or len(command) > 200:
            raise ValueError("Toolkit commands must be at most 200 ASCII characters")
        result = self.request(action="shell", command=command)
        if type(result.get("exit_code")) is not int:
            raise UnknownResult("Missing exit status")
        if result["exit_code"]:
            raise RuntimeError(f"{command.split()[0]} failed: {result.get('output','').strip()}")
        return result.get("output", "").strip()

    def check(self, write):
        state = json.loads((self.args.session_dir / "state.json").read_text(encoding="utf-8"))
        expected = {("terminal", "2.02"): "30110_05.2025031501",
                    ("jiritsu", "2.02"): "30110_05.2025031501",
                    ("jiritsu", "2.03"): "30110_06.2026060501"}.get(
                        (state.get("backend"), state.get("firmware")))
        if state.get("state") != "ready" or not expected or (write and state.get("write_mode") is not True):
            raise ValueError("A ready toolkit session with appropriate permissions is required")
        self.write_mode = state.get("write_mode") is True
        self.remount_authorized = state.get("usr_remount_authorized") is True
        upload = state.get("upload")
        self.fast_upload = (
            self.write_mode
            and isinstance(upload, dict)
            and upload.get("action") == "upload-file"
            and isinstance(upload.get("max_bytes"), int)
            and upload["max_bytes"] >= 65536
            and upload.get("dest_scope") in ("/setting/zv*/", "/setting/zvm/")
        )
        if any(self.shell("cat /version.txt") != expected for _ in range(2)):
            raise ValueError("Camera version mismatch")
        return expected

    def digest(self, path):
        result = self.shell(f'p={quote(path)}; if [ -L "$p" ]; then echo invalid; '
                            'elif [ -f "$p" ]; then busybox sha256sum "$p"; '
                            'elif [ -e "$p" ]; then echo invalid; else echo absent; fi')
        if result == "absent":
            return None
        value = result.split()[0] if result else ""
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise RuntimeError(f"Cannot verify regular file {path}")
        return value

    def read(self, path):
        checksum = self.digest(path)
        if checksum is None:
            return None
        data = base64.b64decode("".join(self.shell(f"busybox base64 {quote(path)}").split()), validate=True)
        if sha(data) != checksum:
            raise RuntimeError(f"Readback differs for {path}")
        return data

    def stage(self, path, data):
        if self.fast_upload and path.startswith(DIR + "/") and 0 < len(data) <= 65536:
            a = self.args
            with tempfile.NamedTemporaryFile(prefix="zvm-upload-", suffix=".bin", delete=False) as tf:
                tf.write(data)
                local = Path(tf.name)
            try:
                proc = subprocess.run(
                    [a.python, "-B", str(a.toolkit_client), "--session-dir", str(a.session_dir),
                     "--upload-file", str(local), "--upload-dest", path,
                     "--upload-mode", "600", "--timeout", "90"],
                    capture_output=True, text=True, encoding="utf-8", timeout=125,
                )
                reply = json.loads(proc.stdout)
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                raise UnknownResult(f"No structured toolkit reply for upload-file {path}") from exc
            finally:
                local.unlink(missing_ok=True)
            if not isinstance(reply, dict) or "error" in reply or proc.returncode or reply.get("readback") is not True:
                raise UnknownResult(str(reply.get("error", "Fast upload was not confirmed on the camera"))
                                    if isinstance(reply, dict) else "Malformed toolkit upload reply")
            if reply.get("sha256") != sha(data):
                raise RuntimeError(f"Staging verification failed: {path}")
            return
        encoded = base64.b64encode(gzip.compress(data, mtime=0)).decode("ascii")
        temporary = path + ".b64"
        self.shell(f"(set -C; : > {quote(temporary)})")
        for start in range(0, len(encoded), 112):
            self.shell(f"printf %s {encoded[start:start+112]} >> {quote(temporary)}")
        self.shell(f"(set -C; busybox base64 -d {quote(temporary)} | busybox gzip -dc > {quote(path)})")
        if self.digest(path) != sha(data):
            raise RuntimeError(f"Staging verification failed: {path}")
        self.shell(f"busybox rm -f {quote(temporary)}")

    def backup_read(self, key):
        result = self.request(action="backup-read", id=key)
        value = result.get("value")
        if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{2}", value):
            raise RuntimeError(f"Unexpected Backup value for {key}")
        return value

    def backup_write(self, key, expected, value):
        reply = self.request(action="backup-write", id=key, expected=expected, value=value)
        if reply.get("match") is not True or reply.get("value") != value:
            raise UnknownResult(f"Backup readback not established for {key}")

    def inspect_legacy_file(self):
        # The readonly session permits sha256sum. Known complete hashes
        # identify the exact byte too, even where the session refuses hexdump.
        output = self.shell(f"busybox sha256sum {TARGET}")
        checksum = output.split()[0] if output else ""
        if not re.fullmatch(r"[0-9a-f]{64}", checksum):
            raise RuntimeError("Could not verify the CautionConfig file hash")
        known = {FACTORY: "20", LEGACY: "1b"}.get(checksum)
        if known or not self.write_mode:
            return known, checksum
        value = self.shell(f"busybox hexdump -v -s {OFFSET} -n 1 -e '1/1 \"%02x\"' {TARGET}")
        if not re.fullmatch("[0-9a-f]{2}", value):
            raise RuntimeError("Could not read the exact CautionConfig byte")
        return value, checksum

    def restore_legacy_file(self, helper, token):
        mounts = [row.split() for row in self.shell("busybox cat /proc/mounts").splitlines()]
        usr = [row for row in mounts if len(row) >= 4 and row[1] == "/usr"]
        if len(usr) != 1 or usr[0][:3] != ["/dev/nflasha15", "/usr", "ext2"] or "ro" not in usr[0][3].split(","):
            raise RuntimeError("Unexpected /usr mount; restore skipped")
        remote = f"{DIR}/restore-{token}"
        self.stage(remote, helper)
        self.shell(f"busybox chmod 700 {remote}")
        if self.digest(TARGET) != LEGACY:
            raise RuntimeError("Library changed after preflight")
        try:
            self.shell("mount -o remount,rw /usr")
            try:
                self.shell(remote)
            except RuntimeError as exc:
                raise UnknownResult("Legacy helper failed; inspect CautionConfig before retrying") from exc
            if self.inspect_legacy_file() != ("20", FACTORY):
                raise UnknownResult("Factory file verification failed")
        finally:
            try:
                self.shell("mount -o remount,ro /usr")
            except RuntimeError as exc:
                raise UnknownResult("Could not verify /usr was returned to read-only mode") from exc
        self.shell(f"busybox rm -f {remote}")


def preload_lines(data, enable):
    original = data or b""
    line = LIB.encode("ascii")
    parts = original.split(b"\n")
    lines = [part + b"\n" for part in parts[:-1]] + parts[-1:]

    def own(entry):
        return entry.strip(b" \t\r\n") == line
    if any(not own(entry) and line in re.split(rb"[ \t\r\n:]+", entry.split(b"#", 1)[0])
           for entry in lines):
        raise ValueError("The preload path is mixed with other entries; review the line manually")
    if enable:
        if any(map(own, lines)):
            return original
        return original + (b"\n" if original and not original.endswith(b"\n") else b"") + line + b"\n"
    return b"".join(entry for entry in lines if not own(entry))


def detect(camera, baseline=None):
    value, checksum = camera.inspect_legacy_file()
    properties = {key: camera.backup_read(key) for key in KEYS}
    reference = baseline or dict(zip(KEYS, REFERENCE))
    return {"menu_byte": value, "caution_sha256": checksum, "legacy_menu": value == "1b",
            "backup": properties, "backup_differs": properties != reference,
            "reference": "device backup" if baseline else "observed 00/09/09 reference, not universal"}


@contextmanager
def lock(camera):
    path = DIR + "/.maintenance-lock"
    camera.shell(f"test ! -L {DIR}")
    camera.shell(f"busybox mkdir -p {DIR}")
    camera.shell(f"busybox mkdir {path}")
    try:
        yield
    except UnknownResult:
        raise  # Preserve lock and staged snapshots for inspection.
    except Exception:
        camera.shell(f"busybox rmdir {path}")
        raise
    else:
        camera.shell(f"busybox rmdir {path}")


def publish(camera, path, data, expected, token):
    if data == expected:
        return
    tmp = f"/etc/.zvm-{token}" if path == PRELOAD else f"{DIR}/stage-{token}-{Path(path).name}"
    if expected is not None:
        camera.stage(f"{DIR}/backup-{token}-{Path(path).name}", expected)
    camera.stage(tmp, data)
    camera.shell(f"busybox chmod {'644' if path != CFG else '600'} {quote(tmp)}")
    if camera.digest(path) != (None if expected is None else sha(expected)):
        raise RuntimeError(f"File changed during maintenance: {path}")
    camera.shell(f"busybox mv {quote(tmp)} {quote(path)}")
    if camera.digest(path) != sha(data):
        raise UnknownResult(f"Could not verify promoted {path}; inspect retained backup")
    camera.shell("sync")


def configure(data):
    if data is None or len(data) >= 256:
        raise ValueError("Configuration must fit in 255 bytes")
    pairs = {}
    for line in data.decode("ascii").split("\n"):
        line = line.removesuffix("\r")
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        maximum = {"mfnr": 1, "awb_lock": 1, "exposure": 1, "wifi_5g": 1, "wifi_b": 26, "wifi_c": 26, "lcd_cal": 1}.get(key)
        if not sep or maximum is None or key in pairs or not re.fullmatch(r"[0-9]+", value):
            raise ValueError(f"Invalid zvm.cfg entry: {key}")
        if not (0 if maximum == 1 else 1) <= int(value) <= maximum:
            raise ValueError(f"Invalid zvm.cfg value: {key}")
        pairs[key] = int(value)
    return data


def install(camera, payload, config=None, baseline=None, version=FIRMWARE):
    if version not in RUNTIME_FILES_BY_FIRMWARE:
        raise ValueError(f"Unsupported firmware: {version}")
    if config is not None:
        configure(config)
    with lock(camera):
        status = detect(camera, baseline)
        print(json.dumps(status, ensure_ascii=False), flush=True)
        if status["legacy_menu"] or status["backup_differs"]:
            print("Legacy 5 GHz changes detected or suspected. Confirm whether to restore from this camera's original backup with restore-legacy-5g.", flush=True)
        if (status["menu_byte"], status["caution_sha256"]) not in (("20", FACTORY), ("1b", LEGACY)):
            raise RuntimeError("Unknown CautionConfig build")
        for path, checksum in RUNTIME_FILES_BY_FIRMWARE[version].items():
            if camera.digest(path) != checksum:
                raise RuntimeError(f"Unknown library build for {version}: {path}")
        token = token_hex(6)
        preload = camera.read(PRELOAD)
        new_preload = preload_lines(preload, True)
        previous = camera.read(CFG)
        if config is not None or previous is None:
            publish(camera, CFG, configure(config if config is not None else DEFAULT_CONFIG), previous, token)
        else:
            configure(previous)
        publish(camera, LIB, payload, camera.read(LIB), token)
        publish(camera, PRELOAD, new_preload, preload, token)


def uninstall(camera):
    with lock(camera):
        previous = camera.read(PRELOAD)
        if previous is not None:
            publish(camera, PRELOAD, preload_lines(previous, False), previous, token_hex(6))


def validate_baseline(baseline):
    if not isinstance(baseline, dict) or set(baseline) != set(KEYS):
        raise ValueError("Provide all three same-camera factory Backup values")
    for key, value in baseline.items():
        if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{2}", value):
            raise ValueError(f"Invalid original byte for {key}")
        if key == KEYS[0] and value != "00":
            raise ValueError("The factory menu-enable property must be 00")
        if key != KEYS[0] and not 1 <= int(value, 16) <= 26:
            raise ValueError("Original B/C value outside supported range")


def restore_legacy(camera, baseline, helper, confirmed):
    if not confirmed:
        raise ValueError("Explicit --confirm-legacy-restore is required")
    validate_baseline(baseline)
    with lock(camera):
        now = detect(camera, baseline)
        file_hash = now["caution_sha256"]
        if (now["menu_byte"], file_hash) not in (("20", FACTORY), ("1b", LEGACY)):
            raise RuntimeError("The file is neither the verified factory file nor the verified legacy variant")
        if now["legacy_menu"] and (helper is None or sha(helper) != RESTORE_HELPER):
            raise ValueError("Supply the SHA-256-verified restore.arm from the existing Wi-Fi project")
        if now["legacy_menu"]:
            if not camera.remount_authorized:
                raise ValueError("Legacy file restore requires the toolkit session's --allow-usr-remount")
            camera.restore_legacy_file(helper, token_hex(6))
        for key, stock in baseline.items():
            old = now["backup"][key]
            if old != stock:
                camera.backup_write(key, old, stock)
        result = detect(camera, baseline)
        if (result["menu_byte"], result["caution_sha256"]) != ("20", FACTORY) or result["backup_differs"]:
            raise UnknownResult("Legacy restoration readback did not match")
        return result


def read_payload(build):
    manifest = json.loads((build / "manifest.json").read_text(encoding="utf-8"))
    data, init = check_elf(build / "libzvm_preload.so")
    if (manifest.get("file"), manifest.get("bytes"), manifest.get("sha256"), manifest.get("firmwares")) != (
            "libzvm_preload.so", len(data), sha(data), list(FIRMWARES)):
        raise ValueError("Build payload hash, size or firmwares does not match")
    if manifest.get("dt_init") != hex(init):
        raise ValueError("Build payload DT_INIT differs from the manifest")
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("detect", "install", "uninstall", "restore-legacy-5g"))
    p.add_argument("--toolkit-client", required=True, type=Path)
    p.add_argument("--session-dir", required=True, type=Path)
    p.add_argument("--python", default=sys.executable)
    default_build = ROOT / "prebuilt" if (ROOT / "prebuilt" / "manifest.json").exists() else ROOT / "build"
    p.add_argument("--build", type=Path, default=default_build)
    p.add_argument("--config", type=Path)
    p.add_argument("--factory-backup", type=Path)
    p.add_argument("--legacy-helper", type=Path)
    p.add_argument("--confirm-legacy-restore", action="store_true")
    args = p.parse_args()
    cam = Camera(args)
    try:
        version = cam.check(args.action != "detect")
        baseline = json.loads(args.factory_backup.read_text(encoding="utf-8")) if args.factory_backup else None
        if baseline is not None:
            validate_baseline(baseline)
        if args.action == "detect":
            result = detect(cam, baseline)
            print(json.dumps(result, indent=2))
            if result["legacy_menu"] or result["backup_differs"]:
                print("Legacy changes detected or suspected; review the same-camera backup before considering restore-legacy-5g.")
        elif args.action == "install":
            if version not in FIRMWARES:
                raise ValueError("The runtime build supports 2.02 and 2.03 only")
            install(cam, read_payload(args.build), args.config.read_bytes() if args.config else None, baseline, version)
        elif args.action == "uninstall":
            uninstall(cam)
        else:
            helper = args.legacy_helper.read_bytes() if args.legacy_helper else None
            print(json.dumps(restore_legacy(cam, baseline, helper, args.confirm_legacy_restore), indent=2))
    except (OSError, ValueError, RuntimeError) as exc:
        p.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
