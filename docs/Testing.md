# 测试与验收

[首页](Home.md) · [板级开发](Development.md) · [构建固件](Build.md) · [硬件规格](HARDWARE.md)

本页记录固件编译、主机回归和成品回放。冷启动、网口连接、在线扩容和完整升级流程列在实机验收清单中。

## 主机回归

在 Linux 项目根目录运行 `./tests/run.sh`。脚本先执行 Python 测试，再调用 `tools/check-project.sh` 检查脚本语法和板级配置。普通模式在缺少部分集成工具时会跳过相应测试。

完整验收需要 Bash、Python 3.11+、Git、make、GNU coreutils、GNU tar、gzip、unzip，以及下列工具。

| 工具 | 用途 |
|---|---|
| `dtc`、`fdtget` | 编译设备树并读取 DTB 属性 |
| `sfdisk`、`mke2fs`、`debugfs`、`e2fsck`、`resize2fs` | 在普通文件上处理分区表和 ext4。Debian / Ubuntu 可安装 `fdisk` 和 `e2fsprogs` |
| `fwtool` | 写入和读取 OpenWrt 升级包元数据，可使用已构建工作树中的主机版本 |
| `busybox` | 使用 ash 和常用小工具复测扩容脚本 |

将示例路径替换为本机的 OpenWrt 工作树。严格验收分两轮运行，第二轮只切换扩容测试所用的 shell 和常用命令。

```sh
export PATH="/path/to/openwrt/staging_dir/host/bin:$PATH"
UMI_STRICT_TESTS=1 UMI_TEST_BUSYBOX=0 ./tests/run.sh
UMI_STRICT_TESTS=1 UMI_TEST_BUSYBOX=1 ./tests/run.sh
```

两轮均应看到单元测试通过、无跳过项，以及 `PASS: project static checks`。严格模式启动时会检查所需集成工具，缺失时直接退出。

## 校验整盘镜像与回放升级

按[构建说明](Build.md)使用 `./firmware.sh` 加 `--experimental-sysupgrade` 完整构建。将 `OUT` 指向同一次构建的输出目录，保留原文件名。

```sh
OUT=/path/to/experimental-output
./tools/verify-image.sh "$OUT/openwrt-25.12.5-umi-um3568m2.img"
./tests/replay_firmware.sh "$OUT"
```

普通构建也可单独运行第一条校验命令。它检查 MBR、两个 ext4 文件系统、内核、DTB 和板级配置。保留同目录下的 `.img.json` 时，还会核对整盘、三份组件和 `boot.scr` 的 SHA-256。

回放需要同批的 `.img`、`*-EXPERIMENTAL-sysupgrade.tar` 和 `firmware-components/` 中的 `kernel.img`、`rockchip.dtb`、`root.ext4`。`--components-only` 不生成整盘镜像。`build.sh --sysupgrade-only` 仍会编译，但不会导出整盘镜像和 `firmware-components/`，两种输出都无法单独回放。

只使用可信的本地构建结果，以普通用户运行。回放脚本在 `/tmp` 创建临时目录，需要文件系统支持稀疏文件，并留出写入完整根文件系统和解包的空间。脚本使用 GNU `dd`、GNU tar、gzip、`fdtget`、`sfdisk` 和前述 ext4 工具，无需挂载镜像或连接设备。

1. 从整盘文件读取 MBR 和启动分区，提取 `boot.scr`。在 MBR 副本上按[已记录的分区布局](HARDWARE.md)把 p2 扩至 60,874,752 个 512 字节扇区。
2. 调用仓库中的升级器解析真实升级包，校验并逐一比对三份组件。在普通文件上写入和读回根文件系统，执行 `e2fsck` 和 `resize2fs`。
3. 检查扩容后块数和 `e2fsck -fn` 结果。在模拟的挂载目录中核对启动文件、配置备份和服务链接。设备号、挂载和升级授权标记均由脚本模拟，未执行真实的 RAM 切换或重启。

## 2026-12-30 离线验收记录

该次完整构建使用 OpenWrt 25.12.5、上游固定的五个 feed、同型号整盘镜像、简体中文配置和 `--experimental-sysupgrade`。下表只记录这批成品的结果。

| 范围 | 结果 |
|---|---|
| 构建准备 | 在干净工作区检查普通配置 141 项、实验配置 156 项，导出的板级补丁可应用于对应的上游基线 |
| 主机回归 | 两轮各 76 项通过。另用旧版平台脚本和升级器验证锁定状态迁移及安装失败回退 |
| 编译产物 | ARM64 内核 18,057,224 字节，DTB 60,578 字节，ext4 根文件系统 2 GiB。核对 386 个 APK（含 249 个 kmod 包）、396 个内核模块和签名索引 |
| 启动链与升级包 | 回读 MBR、SPL、U-Boot、分区间隙和 `boot.scr`。整盘与升级包的内核、DTB 和根文件系统一致。迁移包中的平台脚本、升级器与目标根文件系统逐字节一致 |
| 文件回放 | 从 2 GiB 扩至 7,609,344 个 4 KiB 块，写入读回一致，`e2fsck -fn` 通过。配置备份和服务恢复在模拟挂载目录内核对 |
| ARM64 用户态 | 用 QEMU 完成 36 项检查，覆盖目标 shell、磁盘工具、稀疏写入参数、DTB 读取和只读文件系统检查。未启动板载内核 |

## 待做的实机验收

1. 记录镜像 SHA-256、板卡版本、系统和内核版本。先备份到其他设备，按[安装与恢复](Install.md)在备用机确认 Loader 或 Maskrom 恢复可用，必要时通过 [UART2](HARDWARE.md) 采集日志。
2. 完成冷启动和重启，逐口检查三个 LAN、WAN 连通性及两个 2.5G 口的协商速率。用同批 APK 核对内核模块 ABI。
3. 按 [eMMC 扩容](Expansion.md)检查扩容前后的 MBR、内核识别的 p2 长度和 ext4 块数，复核重启后的容量和进度状态。
4. 按[实验性升级](Sysupgrade.md)分别验证原始和已扩容的 p2，各测保留配置和 `-n` 两条路径。检查首启后的网络、配置和服务，再测试异常包、空间不足、较大备份及断电后的恢复。
