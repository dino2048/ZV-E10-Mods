# ZV-E10-Mods

**English** | [简体中文](README.zh-CN.md)

In-memory native feature unlocks for the first-generation Sony ZV-E10 (firmware **2.02 / 2.03**). Includes two independently toggleable modules: Sony’s native **two-page Exposure menu** (ISO AUTO Min. SS, Spot Metering Link, AEL with Shutter, Exposure Standard) and an in-memory **5 GHz Wi-Fi** unlock.

Normal installation, runtime, and removal make **zero writes to `/usr` system files** and **zero writes to Sony Backup properties**. Everything runs inside `im.elf` RAM and coexists cleanly with [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT).

## Features

### 1. Native two-page Exposure menu

Sony’s firmware already contains the native exposure nodes used by the A6400 / A6600 / A7C, simply hidden or left out of the ZV-E10’s eleven-page Tab 1 layout. Enabling `exposure=1` restores the vendor’s **twelve-page** layout and fills two Exposure pages:

- **6/12 Exposure (six rows)**: Exposure Compensation, ISO, **ISO AUTO Min. SS**, Metering Mode, Face Priority in Multi Metering, **Spot Metering Point**.
- **7/12 Exposure (three rows)**: **Exposure Step**, **AEL with Shutter**, **Exposure Standard**.
- The original Flash page moves from 7/11 to **8/12** automatically.

<img src="docs/images/min-ss-en.jpg" alt="Native Exposure page on Sony ZV-E10 (single-page Min SS layout shown by the earlier release)" width="640">

*The screenshot shows the earlier single-page Min SS release; the two-page layout is pending hardware verification.*

- **Why it matters**: In **A / P mode with ISO AUTO**, set a floor shutter speed (`1/60`, `1/250`, `Faster / Standard / Slower`) to avoid motion blur. Spot Metering Point links spot metering to the focus point; AEL with Shutter and Exposure Standard expose the camera’s stock metering calibration controls.
- **Native integration**: Uses Sony’s stock menu nodes, options, auto-exposure logic, settings persistence, and camera languages. No new UI resources are added.
- **Safe fallback**: If the runtime Tab 1 shape does not match the verified eleven-page structure, the plugin skips the page expansion and only inserts Min. SS into the existing 6/11 Exposure page (the previously verified behaviour).

### 2. Native 5 GHz Wi-Fi (In-Memory)

The ZV-E10 shares the same wireless hardware as the original A7C and includes Sony’s hidden 2.4 / 5 GHz band menu. Enabling `wifi_5g=1` activates the band menu and wireless region profile purely in memory—without patching `/usr/lib/CautionConfig.so` on disk or writing the three Backup properties:

<img src="docs/images/wifi-band-en.jpg" alt="Unlocked native 5 GHz Wi-Fi frequency band menu on Sony ZV-E10" width="640">

- **Why it matters**: Switch between **2.4 GHz and 5 GHz** in the native network menu for noticeably faster phone transfers and 5 GHz router remote shooting.
- **Configurable region profiles**: Set `wifi_b` (hotspot) and `wifi_c` (router) in `zvm.cfg` (defaults `2 / 22`, verified for mainland China). Uninstalling restores stock behavior immediately.

## Safety & Design

- **Opt-in modules**: Both features default to off and are toggled independently in `/setting/zvm/zvm.cfg` (`exposure=0/1`, `wifi_5g=0/1`).
- **Zero `/usr` or Backup writes**: Standard installation only writes under `/setting/zvm/` and appends one line to `/etc/ld.so.preload`—no `/usr` remounts, no system-library patching, and no Backup writes.
- **Clean coexistence**: Uninstalling removes only this plugin’s dedicated preload line and leaves [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) untouched.

## Supported Firmware & Verification

| Firmware | Version ID | Status | Session backend |
| --- | --- | --- | --- |
| **2.02** | `30110_05.2025031501` | **Full hardware-verified** (12-page two-page Exposure: Min. SS, Spot Metering Point, AEL w/ Shutter, Exposure Standard; in-memory 5 GHz; legacy 5 GHz restore; Custom LUT coexistence) | `terminal` |
| **2.03** | `30110_06.2026060501` | Hardware-verified for Min. SS, 5 GHz, legacy 5 GHz restore, and Custom LUT coexistence; 12-page Exposure is byte-level & ARM-verified (core libraries byte-identical to 2.02) | `jiritsu` |

> [!NOTE]
> The AEL with Shutter node and the Spot Metering Point / Exposure Standard nodes are complete native objects in both firmware builds, but their on-camera behaviour (page numbering, persistence, metering effect) still needs a first hardware pass. Check `/tmp/zvm_mod.log` for `tab1 owner`, `tab1 expanded to 12 pages`, `page 6/12 assembled` and `page 7/12 assembled`.

## Getting Started

> [!WARNING]
> Install only on a camera you own or are authorized to modify. Before any first-time change, use [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) to perform a two-pass raw eMMC backup and verify the hashes offline.

1. **Prepare host tools**: Build or verify the payload per [CONTRIBUTING.md](CONTRIBUTING.md). On macOS without developer tools, install `xcode-select --install` (provides `git`) and `brew install libusb` first.
2. **Connect & detect**: Start a `ready` service session with [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) and run preflight detection (keep your original backups):
   ```sh
   python -B tools/install.py detect --session-dir SESSION --toolkit-client CLIENT
   ```
3. **Configure & install**: Copy `zvm.cfg.example`, enable `exposure=1` and/or `wifi_5g=1`, and install using an owner-authorized writable session:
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
