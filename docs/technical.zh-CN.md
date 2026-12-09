# 运行机制与旧版迁移

支持 Sony ZV-E10 一代 2.02（`30110_05.2025031501`）与 2.03（`30110_06.2026060501`）。2.02 与 2.03 的 `CautionConfig.so`、`libbackup.so`、`libWlanResource.so`、`viewUnified2.so` 逐字节完全一致，仅 `libObj.so` 不同（安装器按版本号分别校验其 SHA-256，插件运行时不修改 `libObj.so`）。既有 Min SS 与 5 GHz 功能已在 2.02（`terminal`）与 2.03（`jiritsu`）实机验证；本次两页曝光布局、Tab 1 扩页及三个新增项目前完成静态与 Unicorn 离线验证，**待首次实机核对**。

## 运行机制

动态加载器从 `/etc/ld.so.preload` 读取 `/setting/zvm/libzvm_preload.so`。ARM EABI `DT_INIT` 入口先检查精确进程名和版本，再读 `/setting/zvm/zvm.cfg`。空缺或无效配置关闭两项功能。启用后检查 `/proc/self/maps` 和目标原始字节，使用匿名内存中的跳板保留原函数入口。写入时恢复页面保护并同步指令缓存。所有运行时状态在进程内，诊断写入 `/tmp/zvm_mod.log`。

| 位置（ELF VMA） | 静态核对与用途 |
| --- | --- |
| `CautionConfig.so+0xb8e83c` | `CmnViewSettingNode::init`，门禁为 `2d e9 f0 4f 87 b0 00 af 99 46 00 23`。首条四字节指令由跳板执行。 |
| `CautionConfig.so+0xfaba58` | 基类虚表的读取槽 `+0xf0`。核对已重定位的 `getSubNode`（Thumb 指针 `+0xb8e7dd`）、相邻三槽和私有可写加载段，再原子替换这一槽。原厂 getter 的指令保持原样。 |
| `CautionConfig.so+0x10e81b4` | Min SS 菜单节点，vtable `+0xfab968`，properties `+0x1110178`。 |
| `CautionConfig.so+0x10e8e10` | 点测光点（Spot Metering Link），vtable `+0xfab968`，properties `+0x10f069c`，默认 `CentralFixed` / `LinkToFocusPoint` 两项。 |
| `CautionConfig.so+0x10eb110` | 带快门的 AEL，对象 vptr `+0xfb2c28`（`_ZTV29CmnViewSettingNodeAelWShutter+8`），properties `+0x110b574`，默认 `Auto` / `On` / `Off` 三项。 |
| `CautionConfig.so+0x10ea8c8` | 曝光标准调整，vtable `+0xfab968`，properties `+0x11275a4`，默认子页 `+0x11196e4`，含 5 项测光校准。 |
| `CautionConfig.so+0x10ea7d8` / `+0x10e7d54` / `+0x10e818c` / `+0x10ea328` / `+0x10ec0b0` | 曝光补偿、ISO、测光模式、人脸优先、曝光步级。 |
| `viewUnified2.so+0xc2ad78` | Tab 1 的 11 指针页表；index 5 = `0xdb1df8`（6/11 曝光），index 6 = `0xdb036c`（7/11 闪光灯）。第 12 槽 `+0xc2ada4` 属于紧邻的 `SetupUSBConnection` 数组，**禁止原地追加**。 |
| `viewUnified2.so+0xc2b644` | 6/11 曝光页的 5 行 children 数组：曝光补偿、ISO、测光模式、人脸优先、曝光步级；第 6 槽为动态 Min SS 预留。 |
| `CautionConfig.so+0xd778e4` | 首个 PT_LOAD 内的频带菜单选择字节，文件偏移同 VMA。核对 24 字节窗口，接受此处 `20` 或 `1b`，将 `20` 热改为 `1b`。 |
| `libbackup.so+0x1204` | `Backup_read`，门禁为 `80 b5 84 b0 02 af 07 f1 08 03 4f f0 ff 32`。跳板执行两条原始指令；透传调用使用完整原函数。 |
| `viewUnified2.so+0x764de0` | 频带属性判定经 PLT 调用 `_ZN13BackupManager9Bkup_ReadEiPv`。该函数位于 `libObj.so+0x168320`，再经 PLT 调用 `Backup_read`。 |
| `libWlanResource.so+0x68c0` | GO 和 STA 分支选择不同的属性 ID，汇入这条 `Backup_read@plt` 调用。 |

**两页曝光。** 开启 `exposure=1` 后，早期路径在原厂 `init` 进入时按 `children == viewUnified2+0xc2ad78`、`count == 11`、`children[5] == +0xdb1df8`、`children[6] == +0xdb036c` 识别 Tab 1 页表 owner。插件在自身静态内存构造新的 **12 指针页表**：保留原 0..5，在 index 6 插入新建的「曝光 2」页，原 index 6..10 顺延为 7..11（原 7/11 闪光灯变为 8/12）。新的 7/12 页复用原 6/11 页的 vtable、properties（标题）与基类初始化路径，children 为曝光步级 `0x10ec0b0`、带快门的 AEL `0x10eb110`、曝光标准调整 `0x10ea8c8`。

6/11 页改为 6 行：曝光补偿、ISO、Min SS、测光模式、人脸优先、点测光点；曝光步级移入新的 7/12 页。四个新增节点在插入前分别核对地址、虚表与 properties；不匹配即放弃扩页并回退到旧行为。

早期路径先让原厂 `init` 完成 11 页初始化，返回成功后才装配新布局。如果菜单已在 preload 生效前构建，基类 `getSubNode` 钩子会在读取 owner 时执行同一套装配。两条路径都在 6/12 与 7/12 就绪后才更新 owner 的 `children/count` 并记录扩页成功。插件保留原厂行和页面的禁选状态，按新位置更新 serial、可选顺序与选中项索引。若 `viewUnified2.so` 晚加载，两个钩子会在首次访问符合页数的节点时重新读取 `/proc/self/maps`。日志记录 Tab 1 识别、两页装配和门禁结果。

**安全回退。** 若原厂 `init` 返回失败，保留其返回值和 11 页布局。若两页扩展在结构核验或初始化时失败，插件保留 11 页和已有的 Min SS。初始化失败会恢复受影响的节点及递归选项字段和指针。预检遇到共享或已被其他菜单持有的选项时会跳过扩页，避免原厂初始化复制或接管这些节点。原 6/11 页满足 Min SS 门禁时，早期回退插在 ISO 后，晚期回退追加在页尾。

2.02 的 `viewUnified2.so+0x3019dc` 在设置菜单路径调用 `CmnViewSettingNode::initSettingNode`（`CautionConfig.so+0xb8dffa`）。它通过虚表 `+0xf8` 派发 `init`。`CautionConfig.so+0x10e81b4`（Min SS 菜单节点）由基类 `CmnViewSettingNode` 构造，其虚表即基类虚表 `CautionConfig.so+0xfab968`，`+0xf8` 槽解析到 `+0xb8e83d`。属性对象在 `+0x1110178`，选项数组由构造器后续的原厂子节点选择逻辑填入。插件只接入已构造且含选项的节点。

实机 2.02 诊断已确认 6/11「曝光」页运行时节点为 `viewUnified2.so+0xdb1df8`（`children = viewUnified2.so+0xc2b644`），原厂为 **5 行**（前三项依次为曝光补偿、ISO、测光模式）。Min SS 菜单插入、A 档 ISO AUTO 快门控制、旧版 5 GHz 还原、纯内存 5 GHz 频带菜单与热点传输，以及与 Custom LUT 的 preload 共存均已在 2.02 实机验证通过。

**5 GHz。** 在 `DT_INIT` 阶段只安装已经映射的 `libbackup.so` 读取跳板，以免后台线程去覆盖由两个 16 位指令组成的入口。只有频带菜单字节更新成功后，跳板才伪造三个 ID 的一次单字节读取结果。 `0x01071c54` 得到 `01`，`0x00a5000b` 和 `0x00a5000c` 得到配置的 B/C。B/C 是 GO 和 STA 各自选择的原厂 NVRAM 编号。默认 2 和 22（十进制），对应先前在中国大陆验证的配置。其他 ID 及空输出指针继续走原厂代码。

若 CautionConfig 延迟加载，等待线程以 50 ms 间隔最多等待约 5 秒。它只处理 CautionConfig 门禁和挂钩。若读取或菜单初始化已在映射与探测之间发生，首轮可能沿用旧结果。ARM 仿真覆盖延迟发现和超时，但无法建立 Sony 启动时序或跨核心指令刷新保证。出现启动异常时先退出并回退本项目 preload 行。

**待实机验证。** Tab 1 owner 的实际 vtable/初始化时机、页码 “n/12” 是否完全由 owner 的 count/serial 驱动、新页标题资源是否随 properties 正确显示、点测联动/AEL/曝光标准调整的实际测光效果，以及冷启动后的持久化，均需首次实机确认。离线测试覆盖 6/12 六行、7/12 三行、8/12 原闪光灯页、早期 `init` 与晚期 `lookup` 两条路径及重复调用的幂等性；Unicorn 只能验证布局与节点字段，不能证明 Sony 页面管理器的显示行为。

## 安装和共存

安装前以完整 SHA-256 核对相关 2.02 库，核对版本和 Backup 属性。安装器通过 toolkit 的单会话请求队列推送小块，经目标文件哈希验证后提交。先落配置和库，再追加 preload 行。卸载只移除该独立行，保留 `/setting/zvm/` 下的配置、库和备份。Custom LUT 的文件、菜单和补丁地址不在本项目修改范围。安装或卸载期间暂停其他工具对 preload 的编辑。

从 WBI 暖恢复时原进程可跳过新的加载步骤。验收时使用已有经核验的冷启动流程，检查 `dmesg` 里的 `WARMBOOT` 来源。安装器不会改动 WBI。[WBI 指南](../../ZV-E10-5GHz-WiFi-Unlock/docs/wbi.zh-CN.md)

## 旧版 5 GHz 迁移

1. 用 `detect` 查看 `menu_byte`、完整哈希和三个 Backup 值。已知完整哈希直接定位 `20` 或 `1b`。未知哈希时，只读会话报告空值，可写会话使用 BusyBox `hexdump` 读一个字节。默认以观测到的 `00/09/09` 比较，诊断时可提供 `--factory-backup` 指定同机原值。
2. 先验证同机改动前的原始快照。将三个原值整理为 JSON 对象，例如已核实原机为该组时才使用 `{"0x01071c54":"00","0x00a5000b":"09","0x00a5000c":"09"}`。机主确认后，用授权会话执行下列命令。仅属性有变动时可省略 `--legacy-helper`。

   ```text
   python -B tools/install.py restore-legacy-5g --session-dir SESSION --toolkit-client CLIENT --factory-backup FACTORY.json --legacy-helper PATH/restore.arm --confirm-legacy-restore
   ```

3. 若磁盘字节为已知旧补丁版，使用旧项目的 `tools/restore.arm`，会话须带 `--allow-usr-remount`。安装器检查完整库和 helper 的哈希，只在独立迁移操作中暂时重挂 `/usr`，恢复 1 字节并重新验证完整原厂哈希，再恢复只读挂载。之后通过 toolkit 的原值比对、快照、保存和读回协议恢复三项属性。结尾再次核对全部值。
4. 若请求结果不明，保留会话生成的属性快照和维护锁。先只读核对当前字节、文件哈希、挂载模式与三个属性，确认具体完成到哪一步后再决定如何继续。
