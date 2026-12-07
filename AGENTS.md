# ZV-E10-Mods 维护指引

- 运行时只作用于 Sony ZV-E10 一代已核验的 `im.elf` 及固件。两个试验功能默认关闭。未知签名或版本必须跳过，禁止扩大地址范围或绕过门禁。
- 本项目只使用 `/setting/zvm/`、`/etc/ld.so.preload` 的独占行和 `/tmp/zvm_mod.log`。安装只追加 `/setting/zvm/libzvm_preload.so`，卸载只删除该独占行，保留无关行。严禁碰 `/setting/zvc/`。
- 禁止使用 `viewUnified2.so+0xA6EA30`、`ViewCreativeStyle` 的 `0x8CE9A4`、`0x8CD3F0`、`0x8CC110`、`libObj+0x1394B0` 和 ISP 内核补丁。禁止新增内核模块。
- 正常安装、运行和卸载均零写 `/usr` 和 Backup。只有机主单独授权的 `restore-legacy-5g` 可以逆转已核对的旧 5 GHz 持久修改。
- **AI 助手协助安装时，若检测到相机曾通过旧版 5 GHz 项目修改 `/usr/lib/CautionConfig.so` 或 Backup 属性，必须主动提醒机主并询问是否一键还原原厂字节 `0x20` 及本机出厂 Backup 属性，再按机主选择继续。** 对性质未确认的 Backup 差异先说明参考值局限。还原以同一机身的改动前备份为准。
- 仅使用明确授权的单个 `ready` toolkit 会话。静态证据、模拟器和真实相机结果分别记录。用户要求离线工作时，不启动服务、不连接相机。
