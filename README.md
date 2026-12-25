<h1 align="center">📸 ZV-E10 Mods</h1>

<p align="center">中文 · <a href="README.en.md">English</a></p>

<p align="center">
  <strong>第一代 Sony ZV-E10 原厂功能解锁插件</strong><br>
  两页曝光菜单 · 白平衡锁定 · MFNR · 5 GHz Wi-Fi · 仅在运行内存中生效
</p>

<p align="center">
  <img alt="支持固件 2.02 和 2.03" src="https://img.shields.io/badge/Firmware-2.02%20%7C%202.03-2563eb?style=flat-square">
  <a href="https://github.com/dino2048/ZV-E10-Mods/releases"><img alt="GitHub Releases" src="https://img.shields.io/github/v/release/dino2048/ZV-E10-Mods?style=flat-square"></a>
  <a href="LICENSE"><img alt="GPLv3" src="https://img.shields.io/badge/License-GPLv3-16a34a?style=flat-square"></a>
  <a href="https://github.com/dino2048/ZV-E10-Mods/stargazers"><img alt="GitHub 星标数" src="https://img.shields.io/github/stars/dino2048/ZV-E10-Mods?style=flat-square"></a>
  <a href="https://github.com/dino2048/ZV-E10-Mods/issues"><img alt="GitHub 开放议题数" src="https://img.shields.io/github/issues/dino2048/ZV-E10-Mods?style=flat-square"></a>
</p>

<p align="center">
  <a href="#核心功能">核心功能</a> ·
  <a href="#近期更新">近期更新</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#支持固件">支持固件</a> ·
  <a href="docs/technical.zh-CN.md">运行机制与旧版迁移</a>
</p>

## 核心功能

### 🎛️ 原厂两页「曝光」菜单

索尼固件中原本保留了 A6400 / A6600 / A7C 同款曝光节点，只是在 ZV-E10 的 11 页主菜单布局中被隐藏或省略。开启 `exposure=1` 后，插件还原原厂 **12 页**布局，并将曝光拆成两页：

- **6/12「曝光」（6 行）**：曝光补偿、ISO、**ISO AUTO 最小速度**、测光模式、多重测光时人脸优先、**点测光点**。
- **7/12「曝光」（3 行）**：**曝光步级**、**带快门的 AEL**、**曝光标准调整**。
- 原 7/11 闪光灯页自动后移为 **8/12**。

- **实用场景**：在 **A 档 / P 档 + ISO AUTO** 下可设定最低快门速度（如 `1/60`、`1/250` 或「更快 / 标准 / 更慢」），避免室内人像、街拍或抓拍动态主体时糊片；点测光点可让点测区域跟随对焦点；带快门的 AEL 与曝光标准调整直接复用原厂测光校准控件。
- **原生体验**：直接使用索尼原厂菜单节点、选项、自动曝光逻辑、设置保存和多语言界面，不新增 UI 资源。
- **我的菜单**支持从两页曝光中添加条目，并恢复有效的光标位置。
- **自定义键与 Fn 菜单**：同时在原厂照相自定义键（C1 / 删除键 / 中央键 / 镜头对焦保持键）与照相 Fn 菜单（12 格）的曝光分组中恢复原厂 **ISO AUTO 最小快门速度**。

### 🔒 原厂白平衡锁定（AWB Lock）

索尼在 ZV-E10 固件中完整保留了原厂白平衡锁定逻辑与界面，只是默认关闭了机型支持标志。开启 `awb_lock=1` 后，插件在内存中完整恢复原厂白平衡锁定功能：

- **主菜单（Tab 1 美肤页第 2 行，10/12 或 9/11）**：恢复原厂 **快门 AWB 锁定（Shut. AWB Lock）**，支持「快门半路向下 / 连拍 / 关」三项，并可添加到「我的菜单」。
- **自定义键（照相）**：在 C1 / 删除键 / 中央键 / 镜头对焦保持键的色彩/白平衡页恢复原厂 **AWB 锁定保持** 与 **AWB 锁定切换**，左键 / 右键恢复 **AWB 锁定切换**，触发时取景界面亮起原厂 `AWB-L` 图标。
- **变焦拨杆联动**：搭配 [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) `v0.6.2+` 时，可直接在变焦拨杆第 6 页第 3 项绑定原厂 **AWB 锁定切换**。

### 多帧降噪（MFNR）

在 `/setting/zvm/zvm.cfg` 中设置 `mfnr=1`，冷启动后打开 ISO 列表，选择首项「多帧降噪」。此功能默认关闭，可独立于曝光页和 Wi-Fi 启用。改回 `mfnr=0` 并冷启动即可关闭。

机主在 2.03 上确认二级菜单 ISO 数值一致，JPEG 单张模式下高 ISO 拍摄会连拍 4 帧并合成一张照片。2.02 的 MFNR 仅通过离线验证。遇到未知 ISO 布局时插件保留原菜单。

> **已知取舍**：开启 `mfnr=1` 后，ISO 列表会切换为原厂带 MFNR 的 30 项 `Type24` 布局（ISO 100–51200），不再包含低扩展 ISO 50 / 64 / 80；改回 `mfnr=0` 冷启动即恢复原厂列表及扩展 ISO 50 / 64 / 80。

### 📶 原生 5 GHz Wi-Fi（纯内存版）

ZV-E10 与一代 A7C 使用相同的无线硬件，固件内同样自带原生 2.4 / 5 GHz 频带菜单。开启 `wifi_5g=1` 后，插件仅在内存中启用原厂频带菜单和无线区域配置，无需修改 `/usr/lib/CautionConfig.so`，也无需写入三项 Backup 属性：

- **实用场景**：可在网络菜单自由切换 **2.4 GHz / 5 GHz**，手机直连传图或连接 5 GHz 路由器远程拍摄的速度明显提升。
- **按地区可配**：通过 `zvm.cfg` 中的 `wifi_b` / `wifi_c` 即可指定热点与路由器配置（默认 `2 / 22`，对应中国大陆实测配置），卸载插件即恢复原厂状态。

## 近期更新

**v0.3.5**

- 🔒 新增原厂 **白平衡锁定（`awb_lock=1`）** 完整解锁：启用底层 `AWB_LOCK_SUPPORT()`、在 Tab 1 美肤页追加原厂 **快门 AWB 锁定**（支持「快门半路向下 / 连拍 / 关」及「我的菜单」保存），并在原厂照相自定义键（C1 / 删除键 / 中央键 / 镜头对焦保持键 / 左键 / 右键）中恢复 **AWB 锁定保持 / 切换**（可与 `ZV-E10-Custom-LUT v0.6.2+` 变焦拨杆原生联动）。
- 🎛️ 为 `exposure=1` 补齐原厂快捷键项：在照相自定义键（C1 / 删除键 / 中央键 / 镜头对焦保持键）与照相 Fn 菜单（12 格）的曝光分组中恢复 **ISO AUTO 最小快门速度**。

**v0.3.4**

- ⚡ 优化开启 **多帧降噪（`mfnr=1`）** 后冷启动首次翻阅 6/12 曝光页的流畅度：改为零系统调用识别 ISO 视图模块，消除首次打开 ISO 菜单前翻页的轻微卡顿。

**v0.3.3**

- 🎛️ 恢复 **多帧降噪（`mfnr=1`）** 原厂双栏二级界面（与 A6400 一致）：左栏精简为 11 项 ISO（`Auto / 100–51200`），再按右键可切至右栏选择降噪效果「标准 / 高（Standard / High）」。
- 💾 补齐降噪等级持久化与 `51200` 双向映射，选择「高（High）」退出回取景再重新进入 ISO 菜单后正常保持，同时不影响普通 ISO 40000 / 51200 与 ISO AUTO 上下限（100–51200）。

**v0.3.2**

- 🛠️ 修复 **多帧降噪（`mfnr=1`）** 二级菜单内左右与底部 ISO 数值错位及顺序异常：将 MFNR 子表同步切换为原厂 22 项有序 `Type14` 表（`Auto / 100 / 200 / ... / 51200`），并将多帧降噪底部显示调用点与 ISO AUTO 上下限入口彻底分离，实现 **ISO AUTO（100–51200）** 与 **多帧降噪** 双边完全对齐。

**v0.3.1**

- 🛠️ 修复开启 **多帧降噪（`mfnr=1`）** 后，ISO AUTO 右键上下限异常显示至 409600 及左右 ISO 数值错位的问题：改用原厂 30 项 `Type24` ISO 列表并精准重定向 ISO AUTO 上下限入口，恢复原厂 **100–51200** 范围与流畅滚动。

**v0.3.0**

- 🌙 新增原生 **多帧降噪（Multi Frame NR / MFNR）** 解锁（`mfnr=1`，默认关闭），将原厂多帧降噪恢复到 ISO 列表首项（与 A6400 一致），支持高 ISO JPEG 四帧连拍机内合成。
- 🛡️ 保留原厂 Caution 互斥保护（RAW / RAW+JPEG 自动灰显），与两页曝光菜单、5 GHz Wi-Fi 及自定义 LUT 插件互不干扰。

**v0.2.2**

- 📌 ISO AUTO 最小快门可添加到「我的菜单」，关机或拔电池冷启动后仍可使用。
- 🎛️ 改善「添加项目」的光标恢复，重新进入时会回到有效的上次位置。
- 🧾 精简运行日志，只记录校验和补丁失败。

**v0.2.1**

- 🛠️ 修复曝光扩页后进入「我的菜单 → 添加项目」可能卡死重启的问题。有效的光标位置会恢复，越界时回到安全位置。
- 📋 曝光菜单节点初始化完成后，可在后续菜单查询时装配完整的两页布局。

## 快速开始

首次修改相机前，建议先用 [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) 备份一次完整 eMMC（用户区与 B0/B1）并核对哈希；同一台相机只需备份一次，后续升级或安装其他插件直接复用，无需重复备份。

1. **准备环境**：按 [CONTRIBUTING.md](CONTRIBUTING.md) 构建或准备预编译产物。macOS 用户如未安装开发工具，请先运行 `xcode-select --install`（提供 `git`）和 `brew install libusb`。
2. **连接并检测**：使用 [zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) 建立 `ready` 服务会话，先执行检测并保留原始备份：
   ```sh
   python -B tools/install.py detect --session-dir SESSION --toolkit-client CLIENT
   ```
3. **选择功能并安装**：复制 `zvm.cfg.example`，按需将 `exposure`、`awb_lock`、`mfnr`、`wifi_5g` 设为 `1`，在机主授权的可写会话中执行安装：
   ```sh
   python -B tools/install.py install --session-dir SESSION --toolkit-client CLIENT --config zvm.cfg
   ```
4. **冷启动验收**：正常关闭服务会话，拔掉 USB 并**抠电池冷启动**（避免 WBI 暖启动跳过 preload）。可按[实机核对清单](docs/first-test.zh-CN.md)和 `/tmp/zvm_mod.log` 确认状态。
5. **卸载**：使用同样的会话参数执行 `uninstall`，即可移除本项目的 preload 行并恢复原厂。

## 支持固件

| 固件版本 | 系统标识 | 安装会话后端 |
| --- | --- | --- |
| **2.02** | `30110_05.2025031501` | `terminal` |
| **2.03** | `30110_06.2026060501` | `jiritsu` |

## 特性与安全

- 全新安装若未提供自定义配置，曝光页、白平衡锁定和 Wi-Fi 默认开启，MFNR 默认关闭。示例配置的各项功能均关闭。
- **零改原厂固件与 Backup**：日常安装只写入 `/setting/zvm/` 并在 `/etc/ld.so.preload` 追加一行；不重挂 `/usr` 为可写，不改原厂系统库和 Backup 属性。
- **多插件共存**：卸载时仅移除本项目在 `/etc/ld.so.preload` 中的独占行，与 [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) 完全互不干扰。

## 从旧版 5 GHz 补丁迁移

如果你之前安装过直接修改 `/usr/lib/CautionConfig.so` 和 Backup 的[旧版 5 GHz 项目](https://github.com/dino2048/ZV-E10-5GHz-WiFi-Unlock)，运行 `detect` 时安装器会自动提示检测到旧版修改。

如需先彻底还原回原厂再切到纯内存版，可使用独立的 `restore-legacy-5g` 命令（需要明确确认 `--confirm-legacy-restore`、本机改动前的三项 Backup 原值，以及旧版项目的 `tools/restore.arm`；该迁移步骤会临时将 `/usr` 重挂为可写并在恢复原厂哈希后切回只读）。详细步骤见[运行机制与旧版迁移](docs/technical.zh-CN.md)。

## 参考与致谢

- [Shangjin-Xiao/zv1-minss-ftp-unlock-notes](https://github.com/Shangjin-Xiao/zv1-minss-ftp-unlock-notes)：Sony ZV-1 的 ISO AUTO 最小快门速度（Min. SS）解锁研究参考。

## 相关文档与许可

- [运行机制与旧版迁移](docs/technical.zh-CN.md) · [实机核对清单](docs/first-test.zh-CN.md) · [构建与测试](CONTRIBUTING.md)
- 配套项目：[zv-e10-toolkit](https://github.com/dino2048/zv-e10-toolkit) · [ZV-E10-Custom-LUT](https://github.com/dino2048/ZV-E10-Custom-LUT) · [旧版 5 GHz 项目](https://github.com/dino2048/ZV-E10-5GHz-WiFi-Unlock)
- 采用 [GPL-3.0](LICENSE) 许可证。
