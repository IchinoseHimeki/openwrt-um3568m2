# 刷写与恢复

首次安装和无法启动时的恢复，都使用[编译固件](Build.md)生成的整盘镜像 `.img`。已运行本板固件、准备在系统内升级时，请看[专用 sysupgrade](Sysupgrade.md)。`*-EXPERIMENTAL-sysupgrade.tar` 只交给板上的专用升级器。

**整盘写入会覆盖 eMMC 上的分区表、启动文件和根文件系统。** 先把配置与业务数据备份到电脑，准备好已知可启动的整盘镜像。刷写期间保持供电稳定。

## 1. 核对镜像

在 Linux 电脑上安装 [Rockchip rkdeveloptool](https://github.com/rockchip-linux/rkdeveloptool)。进入本次构建的输出目录，核对镜像校验和。若打包时指定了其他文件名，将下文的镜像名一并替换。

```sh
sha256sum -c openwrt-25.12.5-umi-um3568m2.img.sha256
```

确认结果为 `OK` 后再继续。需要检查分区、启动文件和根文件系统时，可在项目根目录运行 `./tools/verify-image.sh /path/to/firmware.img`。保留同目录的 `.img.json` 还可核对各组件哈希。

## 2. 连接板卡

将板卡置于 Loader 或 Maskrom 模式，通过 USB 连接电脑，检查识别结果。

```sh
sudo rkdeveloptool ld
```

只连接要刷写的这一块板卡。已处于 Loader 模式时直接进入下一步。若显示 Maskrom，先加载与本板匹配的 Loader，再确认设备已进入 Loader 模式。

```sh
sudo rkdeveloptool db /path/to/loader.bin
sudo rkdeveloptool ld
```

## 3. 写入 eMMC

确认目标设备和镜像无误后，在镜像所在目录执行以下命令。从第 0 扇区开始写入，成功后重启板卡。

```sh
sudo rkdeveloptool wl 0x0 openwrt-25.12.5-umi-um3568m2.img && sudo rkdeveloptool rd
```

## 4. 检查启动和网口

将电脑接入 `ETH0`、`ETH1` 或 `ETH2`，`ETH3` 默认用作 WAN。登录 OpenWrt 后，在板卡上执行以下命令。

```sh
ubus call system board
ip link show
df -hT /
```

核对板型标识 `umi,um3568m2`、四个网口和 ext4 根文件系统。默认配置的根分区为 2 GiB。已安装扩容工具时，运行 `umi-expand-emmc status` 查看状态，再按 [eMMC 扩容](Expansion.md)使用剩余空间。

## 写入失败或无法启动

若专用升级器报告写入失败并停止自动重启，先尽可能将 `/tmp/umi-upgrade-log.*` 保存到电脑。无法启动时，可通过 [UART2 串口](HARDWARE.md)采集启动日志。

重新进入 Loader 或 Maskrom 模式，换用已知可启动的整盘镜像，从校验镜像开始重复上述步骤。确认系统和网络恢复后，再还原备份的配置与业务数据。

[首页](Home.md) · [硬件与网口](HARDWARE.md) · [测试与验收](Testing.md)
