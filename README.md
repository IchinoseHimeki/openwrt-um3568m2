# OpenWrt for UMI UM3568M2 X4s v13

适用于 RK3568B2 四网口软路由。系统从 eMMC 启动，根文件系统为 ext4。默认将 `eth0`、`eth1`、`eth2` 接入 LAN，`eth3` 用作 WAN。

| OpenWrt | 设备配置 |
|---|---|
| 版本 | 25.12.5 · Linux 6.12.94 |
| Target / Subtarget | `rockchip/armv8` |
| Device profile | `umi_um3568m2` |
| Device tree | `rk3568-umi-um3568m2` |
| Compatible | `umi,um3568m2` |

[硬件与网口](docs/HARDWARE.md) · [eMMC 扩容](docs/MAINTENANCE.md#emmc-扩容) · [sysupgrade](docs/MAINTENANCE.md#专用-sysupgrade) · [构建与测试记录](docs/MAINTENANCE.md#本次离线验收记录)

## 一键构建

在 Linux 上安装 [OpenWrt 编译依赖](https://openwrt.org/docs/guide-developer/build-system/install-buildsystem)、Python 3.11+、`dtc`、`fdtget` 和 e2fsprogs。把 `/path/to/board.img` 换成本机的同型号整盘镜像路径，以普通用户运行以下命令。

```sh
git clone --single-branch --branch main https://github.com/IchinoseHimeki/openwrt-um3568m2.git
cd openwrt-um3568m2
./firmware.sh --image /path/to/board.img --jobs 2
```

脚本从镜像提取启动链和设备树，检出固定版本的 OpenWrt 与 feeds，在 `work/firmware.*/` 编译。整盘镜像、校验和、配套 APK 和构建记录保存在 `out/firmware.*/`。

| 构建需求 | 用法 |
|---|---|
| 同时生成单槽升级包和迁移工具 | 添加 `--experimental-sysupgrade`，生成的镜像预装锁定的升级器 |
| 指定新输出目录 | 添加 `--output-dir DIR` |

### 复用本地源码

已有保留 `v25.12.5` 标签的 OpenWrt Git 仓库和 `feeds.conf.default` 指定的五个 feed 时，用 `--dummy-source` 从本地克隆到独立工作区。已有下载缓存时可设置 `DOWNLOAD_MIRROR`。

```sh
export DOWNLOAD_MIRROR="file://$PWD/work/openwrt/dl"
./firmware.sh --dummy-source work/openwrt --image /path/to/board.img
```

## 自选软件包

```sh
python3 scripts/extract_boot_template.py --image /path/to/board.img --output vendor/local --with-dts
./tools/prepare-openwrt.sh
(cd work/openwrt && make menuconfig && make -j2)
./tools/pack-openwrt.sh
```

在 `menuconfig` 中选择 **Rockchip → ARMv8 → UMI UM3568M2 X4s v13** 和 **ext4 / 4 KiB**。两个 2.5G 口需要将 `kmod-r8169` 和 `r8169-firmware` 选为 `<*>`。保留 `ppp` 以提供 `/lib/netifd/ppp-up`。扩容工具由 `umi-um3568m2-utils` 提供。

准备脚本复用已有的 `work/openwrt/.config`，首次构建默认使用简体中文配置。也可传入 `--config configs/openwrt-25.12.5-minimal.config` 或自己的配置文件。打包结果写入 `out/`。

## 刷入 eMMC

整盘写入会覆盖 eMMC。备份数据后，在产物目录核对镜像。将板卡置于 Loader 或 Maskrom 模式，使用 Maskrom 模式时先载入匹配的 Loader。

```sh
sha256sum -c openwrt-25.12.5-umi-um3568m2.img.sha256
sudo rkdeveloptool ld
```

确认目标设备后写入并重启。

```sh
sudo rkdeveloptool wl 0x0 openwrt-25.12.5-umi-um3568m2.img && sudo rkdeveloptool rd
```

电脑接入任一 LAN 口。登录后用 `ubus call system board`、`ip link show` 和 `df -hT /` 检查板型、网口和容量。运行 `umi-expand-emmc status` 查看扩容状态，操作步骤见[维护说明](docs/MAINTENANCE.md#emmc-扩容)。

## 许可范围

Copyright © 2026 Darwin Lee

构建工具、测试、配置和文档中的原创内容采用 [PerryLink GPLNC-1.0（No Claude）](LICENSE)，详见 [NOTICE](NOTICE)。

`board/fragments/`、`openwrt-overlay/` 及写入上游文件的补丁沿用对应文件的 [GNU GPL](LICENSES/GPL-2.0.txt) 或原有许可。OpenWrt、内核及其他第三方材料保留各自的许可。
