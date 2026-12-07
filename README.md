# ZV-E10-Mods

**English** | [简体中文](README.zh-CN.md)

In-memory native feature unlocks for the first-generation Sony ZV-E10 (firmware **2.02 / 2.03**). Includes two independently toggleable modules: Sony’s native **ISO AUTO Min. SS** menu and an in-memory **5 GHz Wi-Fi** unlock.

Normal installation, runtime, and removal make **zero writes to `/usr` system files** and **zero writes to Sony Backup properties**. Everything runs inside `im.elf` RAM and coexists cleanly with [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT).

## Features

### 1. ISO AUTO Min. SS (Minimum Shutter Speed)

Sony’s ZV-E10 firmware already contains the full native ISO AUTO minimum shutter speed logic and menu node, simply hidden from the UI. Enabling `min_ss=1` exposes it directly inside **Tab 1, Page 6/11 (Exposure)** right below `ISO`:

<img src="docs/images/min-ss-en.jpg" alt="Unlocked native ISO AUTO Min. SS menu on Sony ZV-E10 Exposure 6/11 page" width="640">

- **Why it matters**: In **A / P mode with ISO AUTO**, you can set a floor shutter speed (such as `1/60`, `1/250`, or `Faster / Standard / Slower`) to prevent motion blur during portraits, street photography, or action shots.
- **Native integration**: Uses Sony’s stock menu, auto-exposure logic, settings persistence, and camera languages.

### 2. Native 5 GHz Wi-Fi (In-Memory)

The ZV-E10 shares the same wireless hardware as the original A7C and includes Sony’s hidden 2.4 / 5 GHz band menu. Enabling `wifi_5g=1` activates the band menu and wireless region profile purely in memory—without patching `/usr/lib/CautionConfig.so` on disk or writing the three Backup properties:

<img src="docs/images/wifi-band-en.jpg" alt="Unlocked native 5 GHz Wi-Fi frequency band menu on Sony ZV-E10" width="640">

- **Why it matters**: Switch between **2.4 GHz and 5 GHz** in the native network menu for noticeably faster phone transfers and 5 GHz router remote shooting.
- **Configurable region profiles**: Set `wifi_b` (hotspot) and `wifi_c` (router) in `zvm.cfg` (defaults `2 / 22`, verified for mainland China). Uninstalling restores stock behavior immediately.

## Safety & Design

- **Opt-in modules**: Both features default to off and are toggled independently in `/setting/zvm/zvm.cfg` (`min_ss=0/1`, `wifi_5g=0/1`).
- **Zero `/usr` or Backup writes**: Standard installation only writes under `/setting/zvm/` and appends one line to `/etc/ld.so.preload`—no `/usr` remounts, no system-library patching, and no Backup writes.
- **Clean coexistence**: Uninstalling removes only this plugin’s dedicated preload line and leaves [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) untouched.

## Supported Firmware & Verification

| Firmware | Version ID | Status | Session backend |
| --- | --- | --- | --- |
| **2.02** | `30110_05.2025031501` | Hardware-verified (Min. SS menu & A-mode shutter control, legacy 5 GHz restore, in-memory 5 GHz hotspot transfer, Custom LUT v0.3.3 coexistence) | `terminal` |
| **2.03** | `30110_06.2026060501` | Hardware-verified (Jiritsu install, legacy 5 GHz restore, Min. SS menu, in-memory 5 GHz hotspot, Custom LUT v0.3.3 coexistence) | `jiritsu` |

## Getting Started

> [!WARNING]
> Install only on a camera you own or are authorized to modify. Before any first-time change, use [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) to perform a two-pass raw eMMC backup and verify the hashes offline.

1. **Prepare host tools**: Build or verify the payload per [CONTRIBUTING.md](CONTRIBUTING.md). On macOS without developer tools, install `xcode-select --install` (provides `git`) and `brew install libusb` first.
2. **Connect & detect**: Start a `ready` service session with [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) and run preflight detection (keep your original backups):
   ```sh
   python -B tools/install.py detect --session-dir SESSION --toolkit-client CLIENT
   ```
3. **Configure & install**: Copy `zvm.cfg.example`, enable `min_ss=1` and/or `wifi_5g=1`, and install using an owner-authorized writable session:
   ```sh
   python -B tools/install.py install --session-dir SESSION --toolkit-client CLIENT --config zvm.cfg
   ```
4. **Cold boot & verify**: Close the service session cleanly, unplug USB, and **remove the battery to cold-boot** (so warm-boot WBI does not bypass preload). Check the [verification checklist](docs/first-test.zh-CN.md) and `/tmp/zvm_mod.log`.
5. **Uninstall**: Run `uninstall` with the same session arguments to remove this plugin’s preload line.

> **AI-assisted install & upgrades**: If you prefer guided setup, have Codex, Claude Code, or another AI assistant read [AGENTS.md](AGENTS.md) and follow the sequence: check host prerequisites → `detect` preflight → owner-authorized `install` with readback → close session and cold-boot. For future upgrades or toggling features, return to the original AI conversation window.

## Migrating from the Legacy 5 GHz Patch

If your camera was previously modified with the [legacy 5 GHz project](https://github.com/dino2048/ZV-E10-5GHz-WiFi-Unlock) (which patched `/usr/lib/CautionConfig.so` and Backup directly), `detect` will report the legacy state.

To revert cleanly to stock before switching to the in-memory plugin, run the separate `restore-legacy-5g` command with `--confirm-legacy-restore`, your camera’s three original factory Backup values, and `tools/restore.arm` from the legacy repository (this migration step temporarily remounts `/usr` writable, restores the factory library hash, and remounts read-only). See [architecture and migration notes](docs/technical.zh-CN.md) for details.

## References & Acknowledgements

- [Shangjin-Xiao/zv1-minss-ftp-unlock-notes](https://github.com/Shangjin-Xiao/zv1-minss-ftp-unlock-notes): reference research on unlocking Sony’s native ISO AUTO Min. SS menu on the ZV-1.

## Documentation & License

- [Architecture & migration (zh-CN)](docs/technical.zh-CN.md) · [Verification checklist (zh-CN)](docs/first-test.zh-CN.md) · [Build & test](CONTRIBUTING.md)
- Companion projects: [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) · [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) · [Legacy 5 GHz project](https://github.com/dino2048/ZV-E10-5GHz-WiFi-Unlock)
- Licensed under [GPL-3.0](LICENSE). Not affiliated with or endorsed by Sony.
