# UMI UM3568M2 X4s v13 使用手册

这份手册适用于从 eMMC 启动、使用 ext4 根文件系统的 X4s v13。面向网口看，左起前三个接口接入 LAN，最右侧的 2.5G 口用作 WAN。

## 第一次使用

1. [确认板型和网口](HARDWARE.md)，核对设备标识、分区布局和串口参数。
2. [构建镜像](Build.md)，选择默认配置或在 `menuconfig` 中调整软件包。
3. [刷入 eMMC](Install.md)，先校验整盘镜像，再写入并检查启动和联网。
4. [查看和扩展根分区](Expansion.md)，根据分区表和 ext4 实际大小决定是否扩容。

## 已安装的设备

| 目的 | 操作 |
|---|---|
| 检查剩余容量或处理中断的扩容 | [eMMC 扩容](Expansion.md) |
| 保留配置升级或恢复默认配置 | [单槽 sysupgrade](Sysupgrade.md) |
| 设备无法启动，需要整盘恢复 | [刷写与恢复](Install.md) |
| 查找板端提示对应的命令 | [维护索引](MAINTENANCE.md) |

整盘镜像 `.img` 用于刷机和恢复，会覆盖 eMMC。实验性升级包 `*-EXPERIMENTAL-sysupgrade.tar` 由板端专用升级器处理，默认锁定，单槽写入没有自动回滚。

## 开发与验证

[项目结构与补丁](Development.md) · [测试、构建记录与实机验收](Testing.md)

| 项目 | 参数 |
|---|---|
| OpenWrt / Linux | 25.12.5 / 6.12.94 |
| 目标平台 | `rockchip/armv8` |
| 设备配置 | `umi_um3568m2` |
| 设备树 | `rk3568-umi-um3568m2` |
| 设备标识 | `umi,um3568m2` |
