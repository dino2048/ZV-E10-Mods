"""Offline session and installer regression tests."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import install as mod

LUT = b"/setting/zvc/libzvc_preload.so"
OTHERS = b"# shared preload\r\n" + LUT + b"\r\n\n /other/plugin.so \n"
LEGACY_VALUES = dict(zip(mod.KEYS, ("01", "02", "16")))
STOCK = dict(zip(mod.KEYS, mod.REFERENCE))
HELPER = b"offline helper placeholder"


class MemoryCamera:
    def __init__(self, legacy=False):
        self.files = {mod.PRELOAD: OTHERS, LUT.decode(): b"other project payload"}
        self.byte = "1b" if legacy else "20"
        self.checksum = mod.LEGACY if legacy else mod.FACTORY
        self.properties = (LEGACY_VALUES if legacy else STOCK).copy()
        self.remount_authorized = True
        self.calls = []
        self.race = None
        self.write_failure = False

    def shell(self, command):
        self.calls.append(command)
        if command.startswith("busybox mv "):
            _, _, src, dest = command.split()
            self.files[dest] = self.files.pop(src)

    def digest(self, path):
        if path == self.race:
            return "changed"
        if path in mod.RUNTIME_FILES:
            return mod.RUNTIME_FILES[path]
        if path == mod.TARGET:
            return self.checksum
        return mod.sha(self.files[path]) if path in self.files else None

    def read(self, path):
        return self.files.get(path)

    def stage(self, path, data):
        assert path not in self.files
        self.files[path] = data
        self.calls.append(("stage", path))

    def inspect_legacy_file(self):
        return self.byte, self.checksum

    def backup_read(self, key):
        return self.properties[key]

    def backup_write(self, key, expected, value):
        assert self.properties[key] == expected
        self.calls.append(("backup-write", key, expected, value))
        self.properties[key] = value
        if self.write_failure:
            raise mod.UnknownResult("mock lost reply after write")

    def restore_legacy_file(self, helper, token):
        assert helper == HELPER and len(token) == 12
        self.calls.append("restore legacy byte")
        self.byte, self.checksum = "20", mod.FACTORY


class InstallTests(unittest.TestCase):
    def test_line_preservation_and_exact_match(self):
        own = mod.LIB.encode()
        mixed = OTHERS + b"# " + own + b"\n" + own + b".old\n"
        appended = mod.preload_lines(mixed, True)
        self.assertEqual(appended, mixed + own + b"\n")
        self.assertEqual(mod.preload_lines(appended, True), appended)
        self.assertEqual(mod.preload_lines(appended+b" \t"+own+b"\r\n", False), mixed)
        self.assertEqual(mod.preload_lines(mixed, False), mixed)
        self.assertEqual(mod.preload_lines(b"# unterminated", True), b"# unterminated\n"+own+b"\n")
        with self.assertRaisesRegex(ValueError, "mixed"):
            mod.preload_lines(LUT+b" "+own+b"\n", False)

    def test_exposure_config_and_legacy_key_rejection(self):
        for value in (b"mfnr=0\n", b"mfnr=1\n", b"awb_lock=0\n", b"awb_lock=1\n",
                      b"exposure=0\n", b"exposure=1\n", b"lcd_cal=1\n",
                      b"exposure=0\r\nwifi_5g=1\r\nwifi_b=2\r\nwifi_c=22\r\n"):
            self.assertEqual(mod.configure(value), value)
        for value in (b"mfnr=2\n", b"mfnr=1\nmfnr=0\n", b"awb_lock=2\n", b"awb_lock=1\nawb_lock=0\n",
                      b"exposure=2\n", b"exposure=1\nexposure=0\n",
                      b"min_ss=1\n", b"exposure=\n", b"wifi_5g=2\n", b"lcd_cal=2\n",
                      b"lcd_cal=0\nlcd_cal=1\n"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                mod.configure(value)
        self.assertEqual(mod.DEFAULT_CONFIG,
                         b"exposure=1\nmfnr=0\nawb_lock=1\nwifi_5g=1\nwifi_b=2\nwifi_c=22\n")

    def test_install_upgrade_and_uninstall_coexist(self):
        cam = MemoryCamera()
        config = b"exposure=1\n"
        with redirect_stdout(io.StringIO()):
            mod.install(cam, b"preload A", config)
            self.assertEqual(cam.files[mod.PRELOAD], OTHERS+mod.LIB.encode()+b"\n")
            self.assertEqual(cam.files[mod.CFG], config)
            mod.install(cam, b"preload B")
        self.assertEqual(cam.files[mod.CFG], config)
        self.assertEqual(cam.files[mod.LIB], b"preload B")
        mod.uninstall(cam)
        mod.uninstall(cam)
        self.assertEqual(cam.files[mod.PRELOAD], OTHERS)
        self.assertEqual(cam.files[LUT.decode()], b"other project payload")
        self.assertFalse(any(isinstance(x, str) and "/setting/zvc/" in x for x in cam.calls))
        self.assertFalse(any(isinstance(x, tuple) and x[0] == "backup-write" for x in cam.calls))
        moves = [s for s in cam.calls if isinstance(s, str) and s.startswith("busybox mv ")]
        self.assertTrue(moves[0].endswith(mod.CFG))
        self.assertTrue(moves[1].endswith(mod.LIB))
        self.assertTrue(moves[2].endswith(mod.PRELOAD))

    def test_legacy_detection_warns_without_writing_legacy_state(self):
        cam = MemoryCamera(legacy=True)
        detected = mod.detect(cam)
        self.assertEqual(detected["menu_byte"], "1b")
        self.assertTrue(detected["legacy_menu"])
        self.assertTrue(detected["backup_differs"])
        self.assertEqual(cam.calls, [])
        with redirect_stdout(io.StringIO()) as log:
            mod.install(cam, b"payload")
        self.assertIn("Confirm whether to restore", log.getvalue())
        self.assertEqual(cam.properties, LEGACY_VALUES)
        self.assertEqual(cam.checksum, mod.LEGACY)
        self.assertEqual(cam.files[mod.CFG], mod.DEFAULT_CONFIG)
        cam.byte, cam.checksum = "20", mod.FACTORY
        self.assertTrue(mod.detect(cam)["backup_differs"])

    def test_unknown_hash_and_preload_change_stop_promotion(self):
        cam = MemoryCamera()
        cam.checksum = "f"*64
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError, "Unknown Caution"):
            mod.install(cam, b"payload")
        self.assertNotIn(mod.LIB, cam.files)
        cam = MemoryCamera()
        cam.race = mod.PRELOAD
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError, "changed"):
            mod.install(cam, b"payload")
        self.assertEqual(cam.files[mod.PRELOAD], OTHERS)
        self.assertFalse(any(command.endswith(mod.PRELOAD) for command in cam.calls
                             if isinstance(command, str) and command.startswith("busybox mv ")))

    def test_legacy_preflight_confirmation_and_originals(self):
        cam = MemoryCamera(legacy=True)
        with self.assertRaisesRegex(ValueError, "Explicit"):
            mod.restore_legacy(cam, STOCK, HELPER, False)
        with self.assertRaisesRegex(ValueError, "same-camera"):
            mod.restore_legacy(cam, None, HELPER, True)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            mod.restore_legacy(cam, STOCK, b"bad helper", True)
        self.assertEqual(cam.properties, LEGACY_VALUES)
        self.assertEqual(cam.checksum, mod.LEGACY)
        cam.remount_authorized = False
        with patch.object(mod, "RESTORE_HELPER", mod.sha(HELPER)):
            with self.assertRaisesRegex(ValueError, "allow-usr-remount"):
                mod.restore_legacy(cam, STOCK, HELPER, True)
            cam.remount_authorized = True
            result = mod.restore_legacy(cam, STOCK, HELPER, True)
        self.assertEqual(result["menu_byte"], "20")
        self.assertFalse(result["backup_differs"])
        self.assertEqual(cam.calls.count("restore legacy byte"), 1)
        self.assertEqual(cam.properties, STOCK)
        cam.calls.clear()
        mod.restore_legacy(cam, STOCK, None, True)
        self.assertFalse(any(isinstance(x, tuple) for x in cam.calls))

    def test_property_only_restore_and_unknown_result(self):
        cam = MemoryCamera()
        cam.properties.update(LEGACY_VALUES)
        cam.write_failure = True
        with self.assertRaisesRegex(mod.UnknownResult, "lost reply"):
            mod.restore_legacy(cam, STOCK, None, True)
        self.assertEqual(cam.properties, LEGACY_VALUES | {mod.KEYS[0]: "00"})
        self.assertFalse(any("rmdir" in s for s in cam.calls if isinstance(s, str)))
        cam.write_failure = False
        mod.restore_legacy(cam, STOCK, None, True)
        self.assertEqual(cam.properties, STOCK)

    def test_readonly_detection_uses_permitted_sha256sum(self):
        cam = mod.Camera(None)
        cam.shell = Mock(return_value=mod.LEGACY+"  "+mod.TARGET)
        self.assertEqual(cam.inspect_legacy_file(), ("1b", mod.LEGACY))
        cam.shell.assert_called_once_with("busybox sha256sum "+mod.TARGET)
        cam.shell.return_value = ("f"*64)+"  "+mod.TARGET
        self.assertEqual(cam.inspect_legacy_file(), (None, "f"*64))

    def test_writable_detection_uses_hash_first_then_hexdump(self):
        cam = mod.Camera(None)
        cam.write_mode = True
        sha_cmd = "busybox sha256sum " + mod.TARGET
        hex_cmd = f"busybox hexdump -v -s {mod.OFFSET} -n 1 -e '1/1 \"%02x\"' {mod.TARGET}"
        for checksum, value in ((mod.FACTORY, "20"), (mod.LEGACY, "1b")):
            with self.subTest(checksum=checksum):
                cam.shell = Mock(return_value=checksum + "  " + mod.TARGET)
                self.assertEqual(cam.inspect_legacy_file(), (value, checksum))
                cam.shell.assert_called_once_with(sha_cmd)
        cam.shell = Mock(side_effect=["f"*64 + "  " + mod.TARGET, "1b"])
        self.assertEqual(cam.inspect_legacy_file(), ("1b", "f"*64))
        self.assertEqual([call.args[0] for call in cam.shell.call_args_list], [sha_cmd, hex_cmd])
        cam.shell = Mock(side_effect=["f"*64 + "  " + mod.TARGET, ""])
        with self.assertRaisesRegex(RuntimeError, "exact CautionConfig byte"):
            cam.inspect_legacy_file()

    def test_toolkit_backup_request_and_uncertain_reply(self):
        cam = mod.Camera(SimpleNamespace(python="python", toolkit_client=Path("client.py"),
                                         session_dir=Path("session")))
        reply = SimpleNamespace(stdout='{"value":"09","match":true}', returncode=0)
        with patch.object(mod.subprocess, "run", return_value=reply) as run:
            self.assertEqual(cam.backup_read(mod.KEYS[1]), "09")
            cam.backup_write(mod.KEYS[1], "02", "09")
        requests = [json.loads(call.args[0][6]) for call in run.call_args_list]
        self.assertEqual(requests, [
            {"action": "backup-read", "id": mod.KEYS[1]},
            {"action": "backup-write", "id": mod.KEYS[1], "expected": "02", "value": "09"},
        ])
        reply.stdout = '{"value":"09","match":false}'
        with patch.object(mod.subprocess, "run", return_value=reply):
            with self.assertRaises(mod.UnknownResult):
                cam.backup_write(mod.KEYS[1], "02", "09")

    def test_remount_readback_and_failure_remounts_readonly(self):
        folder = Path(__file__).resolve().parents[2]/"ZV-E10-5GHz-WiFi-Unlock"/"tools"
        if (folder/"restore.arm").exists():
            self.assertEqual(mod.sha((folder/"restore.arm").read_bytes()), mod.RESTORE_HELPER)
        cam = mod.Camera(None)
        cam.shell = Mock(return_value="/dev/nflasha15 /usr ext2 ro,relatime 0 0")
        cam.stage = Mock()
        cam.digest = Mock(return_value=mod.LEGACY)
        cam.inspect_legacy_file = Mock(return_value=("1b", mod.LEGACY))
        with self.assertRaisesRegex(mod.UnknownResult, "verification"):
            cam.restore_legacy_file(HELPER, "deadbeef")
        self.assertEqual([c.args[0] for c in cam.shell.call_args_list][-3:],
                         ["mount -o remount,rw /usr", mod.DIR+"/restore-deadbeef", "mount -o remount,ro /usr"])

    def test_203_firmware_install_and_hash_check(self):
        v203 = "30110_06.2026060501"
        cam = MemoryCamera()
        # With 2.02 libObj.so hash, 2.03 install must reject.
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError, "Unknown library build"):
            mod.install(cam, b"preload 203", version=v203)
        orig_digest = cam.digest
        cam.digest = lambda path: mod.RUNTIME_FILES_BY_FIRMWARE[v203][path] if path in mod.RUNTIME_FILES_BY_FIRMWARE[v203] else orig_digest(path)
        with redirect_stdout(io.StringIO()):
            mod.install(cam, b"preload 203", version=v203)
        self.assertEqual(cam.files[mod.LIB], b"preload 203")
        self.assertIn(mod.LIB.encode(), cam.files[mod.PRELOAD])

    def test_fast_upload_used_when_advertised_for_zvm(self):
        cam = mod.Camera(SimpleNamespace(python="python", toolkit_client=Path("client.py"),
                                         session_dir=Path("session")))
        cam.fast_upload = True
        data = b"fast-upload-payload"
        reply = SimpleNamespace(
            stdout=json.dumps({"action": "upload-file", "readback": True, "sha256": mod.sha(data)}),
            returncode=0,
        )
        with patch.object(mod.subprocess, "run", return_value=reply) as run:
            cam.stage(mod.DIR + "/tmp.bin", data)
        argv = run.call_args.args[0]
        self.assertIn("--upload-file", argv)
        self.assertIn("--upload-dest", argv)
        self.assertIn(mod.DIR + "/tmp.bin", argv)


if __name__ == "__main__":
    unittest.main(testRunner=unittest.TextTestRunner(stream=sys.stdout, verbosity=2))
