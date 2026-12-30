# X4s 维护指南

| 当前情况 | 下一步 |
|---|---|
| 刷机后根分区偏小 | 在板上运行 `umi-expand-emmc status`，按[扩容步骤](Expansion.md)核对剩余空间和进度。 |
| 提示 `experimental support is locked` | 按 [sysupgrade 首次启用步骤](Sysupgrade.md)检查同批迁移工具，再解锁和预检。 |
| 升级器已启用 | 校验新包，按[升级方式](Sysupgrade.md)选择保留配置或恢复默认配置。 |
| 升级写入中断或系统无法启动 | 先从[串口](HARDWARE.md)留存日志，再用[整盘镜像恢复](Install.md)。 |

扩容和升级分开执行。开始前把配置与业务数据备份到电脑，准备好可恢复的整盘镜像。

[构建固件](Build.md) · [测试与验收](Testing.md) · [开发与维护](Development.md)
