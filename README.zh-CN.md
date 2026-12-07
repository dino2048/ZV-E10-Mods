# ZV-E10-Mods

[English](README.md) | **简体中文**

为第一代 Sony ZV-E10（固件 **2.02 / 2.03**）打造的**纯内存原厂功能解锁插件**。当前内置两个可独立开关的模块：解锁原厂 **ISO AUTO 最小快门速度**，以及纯内存版 **5 GHz Wi-Fi**。

普通安装、运行与卸载均**零修改 `/usr` 原厂系统文件**、**零写入 Sony Backup 属性**，仅在 `im.elf` 运行内存中生效，可与 [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) 无缝共存。

## 已解锁功能

### 1. ISO AUTO 最小快门速度（Min. SS）

索尼在 ZV-E10 固件中原本保留了完整的原厂「ISO AUTO 最小速度」控制逻辑与菜单节点，只是在界面中将其隐藏。开启 `min_ss=1` 后，该选项会直接出现在原厂主菜单 **第 1 标签 6/11「曝光」页**（紧跟在「ISO」下方）：

<img src="docs/images/min-ss-zh-CN.jpg" alt="Sony ZV-E10 6/11 曝光页解锁后的 ISO AUTO 最小速度菜单" width="640">

- **实用场景**：在 **A 档 / P 档 + ISO AUTO** 下可自由设定最低快门速度（如 `1/60`、`1/250` 或「更快 / 标准 / 更慢」），室内拍人像、街拍或抓拍动态主体时不再动辄掉到低速快门糊片。
- **原生体验**：直接使用索尼原厂菜单、选项和自动曝光逻辑，设置随机身正常保存，支持多语言界面。

### 2. 原生 5 GHz Wi-Fi（纯内存版）

ZV-E10 与一代 A7C 使用相同的无线硬件，固件内同样自带原生 2.4 / 5 GHz 频带菜单。开启 `wifi_5g=1` 后，插件仅在内存中启用原厂频带菜单和无线区域配置，无需修改 `/usr/lib/CautionConfig.so`，也无需写入三项 Backup 属性：

<img src="docs/images/wifi-band-zh-CN.jpg" alt="Sony ZV-E10 解锁后的原生 5 GHz Wi-Fi 频带菜单" width="640">

- **实用场景**：可在网络菜单自由切换 **2.4 GHz / 5 GHz**，手机直连传图或连接 5 GHz 路由器远程拍摄的速度明显提升。
- **按地区可配**：通过 `zvm.cfg` 中的 `wifi_b` / `wifi_c` 即可指定热点与路由器配置（默认 `2 / 22`，对应中国大陆实测配置），卸载插件即恢复原厂状态。

## 特性与安全

- **独立开关，默认关闭**：两个模块通过 `/setting/zvm/zvm.cfg` 分别控制（`min_ss=0/1`、`wifi_5g=0/1`），只开启你需要的功能。
- **零改原厂固件与 Backup**：日常安装只写入 `/setting/zvm/` 并在 `/etc/ld.so.preload` 追加一行；不重挂 `/usr` 为可写，不改原厂系统库和 Backup 属性。
- **多插件共存**：卸载时仅移除本项目在 `/etc/ld.so.preload` 中的独占行，与 [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) 完全互不干扰。

## 支持范围与验证状态

| 固件版本 | 系统标识 | 验证状态 | 安装会话后端 |
| --- | --- | --- | --- |
| **2.02** | `30110_05.2025031501` | 已实机全功能验证（Min SS 菜单与 A 档控快门、旧版 5G 还原、纯内存 5 GHz 热点传输、与 Custom LUT v0.3.3 共存） | `terminal` |
| **2.03** | `30110_06.2026060501` | 已实机全功能验证（Jiritsu 安装、旧版 5G 还原、Min SS 菜单、纯内存 5 GHz 热点、与 Custom LUT v0.3.3 共存） | `jiritsu` |

## 快速开始

> [!WARNING]
> 请仅在自己拥有或获授权的相机上安装。首次对相机做任何改动前，建议先用 [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) 完成双遍 eMMC 原始备份并做离线哈希校验。

1. **准备环境**：按 [CONTRIBUTING.md](CONTRIBUTING.md) 构建或准备预编译产物。macOS 用户如未安装开发工具，请先运行 `xcode-select --install`（提供 `git`）和 `brew install libusb`。
2. **连接并检测**：使用 [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) 建立 `ready` 服务会话，先执行检测并保留原始备份：
   ```sh
   python -B tools/install.py detect --session-dir SESSION --toolkit-client CLIENT
   ```
3. **选择功能并安装**：复制 `zvm.cfg.example`，按需将 `min_ss` 和/或 `wifi_5g` 设为 `1`，在机主授权的可写会话中执行安装：
   ```sh
   python -B tools/install.py install --session-dir SESSION --toolkit-client CLIENT --config zvm.cfg
   ```
4. **冷启动验收**：正常关闭服务会话，拔掉 USB 并**抠电池冷启动**（避免 WBI 暖启动跳过 preload）。可按[实机核对清单](docs/first-test.zh-CN.md)和 `/tmp/zvm_mod.log` 确认状态。
5. **卸载**：使用同样的会话参数执行 `uninstall`，即可移除本项目的 preload 行并恢复原厂。

> **AI 助手安装与升级提示**：不熟悉命令行的用户，可让 Codex、Claude Code 等 AI 助手读取 [AGENTS.md](AGENTS.md)，按「检查本机环境 → `detect` 核对 → 授权安装与读回 → 关闭会话再冷启动」的顺序操作。后续升级版本或修改 `zvm.cfg` 开关，建议直接回到当初安装的同一 AI 对话窗口继续。

## 从旧版 5 GHz 补丁迁移

如果你之前安装过直接修改 `/usr/lib/CautionConfig.so` 和 Backup 的[旧版 5 GHz 项目](https://github.com/dino2048/ZV-E10-5GHz-WiFi-Unlock)，运行 `detect` 时安装器会自动提示检测到旧版修改。

如需先彻底还原回原厂再切到纯内存版，可使用独立的 `restore-legacy-5g` 命令（需要明确确认 `--confirm-legacy-restore`、本机改动前的三项 Backup 原值，以及旧版项目的 `tools/restore.arm`；该迁移步骤会临时将 `/usr` 重挂为可写并在恢复原厂哈希后切回只读）。详细步骤见[运行机制与旧版迁移](docs/technical.zh-CN.md)。

## 参考与致谢

- [Shangjin-Xiao/zv1-minss-ftp-unlock-notes](https://github.com/Shangjin-Xiao/zv1-minss-ftp-unlock-notes)：Sony ZV-1 的 ISO AUTO 最小快门速度（Min. SS）解锁研究参考。

## 相关文档与许可

- [运行机制与旧版迁移](docs/technical.zh-CN.md) · [实机核对清单](docs/first-test.zh-CN.md) · [构建与测试](CONTRIBUTING.md)
- 配套项目：[zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) · [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) · [旧版 5 GHz 项目](https://github.com/dino2048/ZV-E10-5GHz-WiFi-Unlock)
- 采用 [GPL-3.0](LICENSE) 许可证。与 Sony 无关，也未获 Sony 认可。
