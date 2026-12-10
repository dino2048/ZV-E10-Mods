# ZV-E10 2.02 实机首测清单

下列项目用于机主安排首测。记录系统版本、启动方式、配置、日志、菜单照片及原始 JPEG。

1. **基线与恢复。** 核对系统版本 `30110_05.2025031501`、原始备份、`detect` 输出和当前 preload 文本。保留 Custom LUT 原有行。对已检测到的旧版 5 GHz 改动，按机主决定处理迁移。保留正常开启服务和移除单独 ZVM 行的恢复路径。先以两项关闭启动一次，检查相机和 Custom LUT 可正常使用。
2. **两页曝光布局。** 仅设 `exposure=1`，关闭服务会话并冷启动，进入第一大类。先核对 Tab 1 是否显示 **12 页**，原 7/11 闪光灯页是否变为 **8/12**。核对日志中的 `tab1 owner`、`tab1 expanded to 12 pages`、`page 6/12 assembled rows=6`、`page 7/12 assembled rows=3` 和 `init entered`。若仍为原厂 11 页，记录 `tab1 gate failed; stock exposure retained` 和它前面的具体失败行。
3. **曝光页与「添加项目」。** 核对 6/12 的六行和 7/12 的三行，逐项进入、切换、保存并重新打开。然后反复进入「我的菜单 → 添加项目」，在两张曝光页之间切换，退出并再次打开，确认两页都可选。日志中的 `my_menu restore bounds checked` 表示有效光标会恢复，`my_menu restore uses first-item fallback` 表示每次打开停在第一项。
4. **A 档自动曝光。** A 档、ISO AUTO、固定光圈和同一光线，留出 ISO 上限余量。比较固定 Min SS `1/60` 和 `1/250` 的多张原始 JPEG，再切回 `1/60`。对照 EXIF 的曝光时间和 ISO，确定随设定变化且可复现。另记极暗场景下 ISO 达上限的行为。
5. **新增测光项。** 将点测光点切到 `LinkToFocusPoint` 并移动对焦点，观察点测区域/曝光是否跟随；切换带快门的 AEL 的 `Auto/On/Off` 并核对 AEL 行为；在曝光标准调整的 Multi/Center/Spot/Average/Highlight 间切换，记录测光偏差。重复冷启动确认保存。
6. **5 GHz 菜单与热点。** 单独启用 `wifi_5g=1` 并选择适用地区的 B/C，冷启动后观察 2.4/5 GHz 频带项。切到 5 GHz 直连热点，用客户端核对实际频率或信道，并验证连接和传输。再切回 2.4 GHz；如需核对 C，以支持的无线访问点连接另测 STA。按路径检查日志记录和驱动所用 NVRAM 编号；核对持久 Backup 三项及 CautionConfig 哈希与本轮基线一致。
7. **共存与回退。** 两项分别通过后再一起启用，保留两条 preload 行。逐项验证 Custom LUT 菜单、预览和原始 JPEG，同时复测曝光两页与 5 GHz 热点。分别记录冷启动与 WBI 暖恢复；依据 `WARMBOOT` 标志区分。最后用 `uninstall` 验证只移除 ZVM 行，冷启后复查 Custom LUT 和该轮基线。
