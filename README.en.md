<h1 align="center">📸 ZV-E10 Mods</h1>

<p align="center"><a href="README.md">中文</a> · English</p>

<p align="center">
  <strong>Native feature unlocks for the first-generation Sony ZV-E10</strong><br>
  Two-page Exposure menu · AWB Lock · MFNR · 5 GHz Wi-Fi · Runs in memory
</p>

<p align="center">
  <img alt="Firmware 2.02 and 2.03" src="https://img.shields.io/badge/Firmware-2.02%20%7C%202.03-2563eb?style=flat-square">
  <a href="https://github.com/dino2048/ZV-E10-Mods/releases"><img alt="GitHub Releases" src="https://img.shields.io/github/v/release/dino2048/ZV-E10-Mods?style=flat-square"></a>
  <a href="LICENSE"><img alt="GPLv3" src="https://img.shields.io/badge/License-GPLv3-16a34a?style=flat-square"></a>
  <a href="https://github.com/dino2048/ZV-E10-Mods/stargazers"><img alt="GitHub Stars" src="https://img.shields.io/github/stars/dino2048/ZV-E10-Mods?style=flat-square"></a>
  <a href="https://github.com/dino2048/ZV-E10-Mods/issues"><img alt="GitHub Open Issues" src="https://img.shields.io/github/issues/dino2048/ZV-E10-Mods?style=flat-square"></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#recent-updates">Recent updates</a> ·
  <a href="#getting-started">Getting started</a> ·
  <a href="#supported-firmware">Supported firmware</a> ·
  <a href="docs/technical.zh-CN.md">Technical notes (Chinese)</a>
</p>

## Features

### 🎛️ Native two-page Exposure menu

Sony’s firmware already contains the native exposure nodes used by the A6400 / A6600 / A7C, simply hidden or left out of the ZV-E10’s eleven-page Tab 1 layout. Enabling `exposure=1` restores the vendor’s **twelve-page** layout and fills two Exposure pages:

- **6/12 Exposure (six rows)**: Exposure Compensation, ISO, **ISO AUTO Min. SS**, Metering Mode, Face Priority in Multi Metering, **Spot Metering Point**.
- **7/12 Exposure (three rows)**: **Exposure Step**, **AEL with Shutter**, **Exposure Standard**.
- The original Flash page moves from 7/11 to **8/12** automatically.

- **Why it matters**: In **A / P mode with ISO AUTO**, set a floor shutter speed (`1/60`, `1/250`, `Faster / Standard / Slower`) to avoid motion blur. Spot Metering Point links spot metering to the focus point; AEL with Shutter and Exposure Standard expose the camera’s stock metering calibration controls.
- **Native integration**: Uses Sony’s stock menu nodes, options, auto-exposure logic, settings persistence, and camera languages. No new UI resources are added.
- **My Menu** can add items from both Exposure pages and restore a valid saved highlight.
- **Custom Keys & Fn Menu**: Also restores Sony's native **ISO AUTO Min. SS** entry under the Exposure group in still Custom Keys (C1 / Delete / Center / Lens Focus Hold) and all 12 still Fn Menu slots.

### 🔒 Native AWB Lock

Sony left the complete native AWB Lock stack in the ZV-E10 firmware with only the model feature flag disabled. Enabling `awb_lock=1` restores the full native workflow in memory:

- **Main menu (Tab 1 Soft Skin page row 2, 10/12 or 9/11)**: Restores Sony's native **Shut. AWB Lock** (`Shut. Halfway Down / Cont. Shooting / Off`) with My Menu persistence.
- **Custom Keys (Still)**: Restores native **AWB Lock Hold** and **AWB Lock Toggle** on C1 / Delete / Center / Lens Focus Hold (and **AWB Lock Toggle** on Left / Right), displaying the native `AWB-L` indicator on screen.
- **Zoom Lever integration**: Pairs natively with [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) `v0.6.2+` (Zoom Lever Page 6, item 3: **AWB Lock Toggle**).

### Multi Frame NR (MFNR)

Set `mfnr=1` in `/setting/zvm/zvm.cfg` and cold-start the camera. Open ISO and select **Multi Frame NR** at the top. This option defaults to off and works independently of the Exposure and Wi-Fi switches. Set `mfnr=0` and cold-start again to disable it.

On firmware 2.03, the owner verified the ISO values and a four-frame composite in single-shot JPEG at high ISO. Firmware 2.02 has offline coverage only for MFNR. Unrecognized ISO layouts are left unchanged.

> **Known trade-off**: Enabling `mfnr=1` switches the ISO list to Sony's native 30-item `Type24` layout (ISO 100–51200), which does not include the expanded low ISO 50 / 64 / 80 stops. Setting `mfnr=0` and cold-starting restores the stock list with ISO 50 / 64 / 80.

### 📶 Native 5 GHz Wi-Fi (In-Memory)

The ZV-E10 shares the same wireless hardware as the original A7C and includes Sony’s hidden 2.4 / 5 GHz band menu. Enabling `wifi_5g=1` activates the band menu and wireless region profile purely in memory—without patching `/usr/lib/CautionConfig.so` on disk or writing the three Backup properties:

- **Why it matters**: Switch between **2.4 GHz and 5 GHz** in the native network menu for noticeably faster phone transfers and 5 GHz router remote shooting.
- **Configurable region profiles**: Set `wifi_b` (hotspot) and `wifi_c` (router) in `zvm.cfg` (defaults `2 / 22`, verified for mainland China). Uninstalling restores stock behavior immediately.

## Recent updates

**v0.3.5**

- 🔒 Added native **AWB Lock (`awb_lock=1`)**: enables `AWB_LOCK_SUPPORT()`, appends Sony's native **Shut. AWB Lock** (`Shut. Halfway Down / Cont. Shooting / Off`, with My Menu support) to the Tab 1 Soft Skin page, and restores **AWB Lock Hold / Toggle** in still Custom Keys (C1 / Delete / Center / Lens Focus Hold / Left / Right). Works natively with `ZV-E10-Custom-LUT v0.6.2+` Zoom Lever shortcuts.
- 🎛️ Completed `exposure=1` shortcuts: restores Sony's native **ISO AUTO Min. SS** in still Custom Keys (C1 / Delete / Center / Lens Focus Hold) and all 12 still Fn Menu slots.

**v0.3.4**

- ⚡ Improved menu smoothness on the 6/12 Exposure page after cold boot when **Multi Frame NR (`mfnr=1`)** is enabled: replaced lazy `/proc/self/maps` lookup with zero-syscall return-address detection to eliminate paging stutter before the ISO menu is opened.

**v0.3.3**

- 🎛️ Restored Sony's native dual-column **Multi Frame NR (`mfnr=1`)** submenu (matching A6400): left column shows the 11 ISO stops (`Auto / 100–51200`), and pressing Right again selects **NR Effect (`Standard / High`)** in the right column.
- 💾 Enabled NR Effect persistence and `51200` bidirectional mapping so `High` stays selected when reopening ISO, without affecting normal ISO 40000 / 51200 or ISO AUTO Min/Max (100–51200).

**v0.3.2**

- 🛠️ Fixed left/bottom ISO mismatch and out-of-order entries inside the **Multi Frame NR (`mfnr=1`)** submenu: switched MFNR children to the native 22-item ordered `Type14` table (`Auto / 100 / 200 / ... / 51200`) and kept the MFNR bottom-display anchor (`0x251e90`) separate from ISO AUTO range anchors so both **ISO AUTO (100–51200)** and **Multi Frame NR** stay fully aligned.

**v0.3.1**

- 🛠️ Fixed ISO AUTO Min/Max range showing up to 409600 and left/bottom ISO mismatch when **Multi Frame NR (`mfnr=1`)** is enabled: switched to the native 30-item `Type24` ISO list and redirected ISO AUTO range anchors to restore the stock **100–51200** range with smooth scrolling.

**v0.3.0**

- 🌙 Added native **Multi Frame NR (MFNR)** unlock (`mfnr=1`, default off), restoring Sony's native Multi Frame NR entry to the top of the ISO list (matching A6400 layout) with 4-frame high-ISO JPEG compositing.
- 🛡️ Preserves native Caution guards (automatically greyed out in RAW / RAW+JPEG) and works cleanly alongside two-page Exposure, 5 GHz Wi-Fi, and ZV-E10-Custom-LUT.

**v0.2.2**

- 📌 My Menu keeps ISO AUTO Min. SS shortcuts after power cycles, including a cold boot after battery removal.
- 🎛️ Improved saved highlight restoration when reopening My Menu → Add Item.
- 🧾 Runtime logs report validation and patch failures.

**v0.2.1**

- 🛠️ Fixed a crash when opening My Menu → Add Item after expanding the Exposure menu. Valid saved selections are restored, and out-of-range selections return to a valid item.
- 📋 The two-page Exposure layout can initialize on a later menu lookup once the menu nodes are ready.

## Getting Started

Before modifying the camera for the first time, use [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) to make one full raw eMMC backup (user area and B0/B1) and verify the hashes. One backup per camera is enough—subsequent upgrades or other plugins can reuse it without backing up again.

1. **Prepare host tools**: Build or verify the payload per [CONTRIBUTING.md](CONTRIBUTING.md). On macOS without developer tools, install `xcode-select --install` (provides `git`) and `brew install libusb` first.
2. **Connect & detect**: Start a `ready` service session with [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) and run preflight detection (keep your original backups):
   ```sh
   python -B tools/install.py detect --session-dir SESSION --toolkit-client CLIENT
   ```
3. **Configure & install**: Copy `zvm.cfg.example`, choose `exposure=1`, `awb_lock=1`, `mfnr=1`, or `wifi_5g=1` independently, and install using an owner-authorized writable session:
   ```sh
   python -B tools/install.py install --session-dir SESSION --toolkit-client CLIENT --config zvm.cfg
   ```
4. **Cold boot & verify**: Close the service session cleanly, unplug USB, and **remove the battery to cold-boot** (so warm-boot WBI does not bypass preload). Check the [verification checklist](docs/first-test.zh-CN.md) and `/tmp/zvm_mod.log`.
5. **Uninstall**: Run `uninstall` with the same session arguments to remove this plugin’s preload line.

## Supported Firmware

| Firmware | Version ID | Session backend |
| --- | --- | --- |
| **2.02** | `30110_05.2025031501` | `terminal` |
| **2.03** | `30110_06.2026060501` | `jiritsu` |

## Safety & Design

- Without a custom configuration, a fresh install enables Exposure, AWB Lock, and Wi-Fi and leaves MFNR off. The example configuration disables all features.
- **Zero `/usr` or Backup writes**: Standard installation only writes under `/setting/zvm/` and appends one line to `/etc/ld.so.preload`—no `/usr` remounts, no system-library patching, and no Backup writes.
- **Clean coexistence**: Uninstalling removes only this plugin’s dedicated preload line and leaves [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) untouched.

## Migrating from the Legacy 5 GHz Patch

If your camera was previously modified with the [legacy 5 GHz project](https://github.com/dino2048/ZV-E10-5GHz-WiFi-Unlock) (which patched `/usr/lib/CautionConfig.so` and Backup directly), `detect` will report the legacy state.

To revert cleanly to stock before switching to the in-memory plugin, run the separate `restore-legacy-5g` command with `--confirm-legacy-restore`, your camera’s three original factory Backup values, and `tools/restore.arm` from the legacy repository (this migration step temporarily remounts `/usr` writable, restores the factory library hash, and remounts read-only). See [architecture and migration notes](docs/technical.zh-CN.md) for details.

## References & Acknowledgements

- [Shangjin-Xiao/zv1-minss-ftp-unlock-notes](https://github.com/Shangjin-Xiao/zv1-minss-ftp-unlock-notes): reference research on unlocking Sony’s native ISO AUTO Min. SS menu on the ZV-1.

## Documentation & License

- [Architecture & migration (zh-CN)](docs/technical.zh-CN.md) · [Verification checklist (zh-CN)](docs/first-test.zh-CN.md) · [Build & test](CONTRIBUTING.md)
- Companion projects: [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) · [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) · [Legacy 5 GHz project](https://github.com/dino2048/ZV-E10-5GHz-WiFi-Unlock)
- Licensed under [GPL-3.0](LICENSE).
