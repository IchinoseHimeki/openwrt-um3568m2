# 编译固件

使用默认简体中文配置时，运行 `firmware.sh` 即可得到可刷写的整盘镜像。需要自己选择软件包时，按下文的手动流程编译和打包。两种方式任选其一。

## 准备环境

在 Linux 上安装 [OpenWrt 编译依赖](https://openwrt.org/docs/guide-developer/build-system/install-buildsystem)、Python 3.11+、`dtc`、`fdtget` 和 e2fsprogs。用普通用户克隆项目，后续命令均从项目根目录执行。

```sh
git clone --single-branch --branch main https://github.com/IchinoseHimeki/openwrt-um3568m2.git
cd openwrt-um3568m2
```

将 `/path/to/board.img` 换成本机 UMI UM3568M2 X4s v13 的整盘镜像文件路径。脚本从镜像提取启动模板和设备树，在临时副本上处理启动分区，保留 SPL、U-Boot、`boot.scr` 和分区起点。分区布局见[硬件与网口](HARDWARE.md)。

## 一键构建

```sh
./firmware.sh --image /path/to/board.img --jobs 2
```

每次运行都会新建 `work/firmware.*/` 工作区。终端显示的 `Output` 目录默认为 `out/firmware.*/`，其中有整盘镜像 `openwrt-25.12.5-umi-um3568m2.img`、校验和、组装记录、配套 APK 和构建日志。安装额外内核模块时使用同一次构建的 APK。

| 选项 | 用途 |
|---|---|
| `--jobs N` | 设置并行任务数，默认为 2 |
| `--output-dir DIR` | 指定尚不存在的输出目录 |
| `--prepare-only` | 应用板级支持并生成 `config-resolved.config`，在 `make download` 前停止 |
| `--experimental-sysupgrade` | 在镜像中预装默认锁定的升级器，同时生成[专用升级包与迁移工具](Sysupgrade.md) |

## 自选软件包

首次导入时，`vendor/local` 必须尚不存在。已从同一镜像导入过启动模板和 DTS 时，跳过第一条命令。

```sh
python3 scripts/extract_boot_template.py --image /path/to/board.img --output vendor/local --with-dts
./tools/prepare-openwrt.sh
(cd work/openwrt && make menuconfig)
```

准备脚本沿用 `work/openwrt/.config`，首次默认载入简体中文配置。要改用精简配置，在准备时加 `--config configs/openwrt-25.12.5-minimal.config`。也可以用 `--config FILE` 指定自己的配置，替换工作区中的 `.config`。

在 `menuconfig` 中核对以下选项，保存后退出。

| 项目 | 选择 |
|---|---|
| 设备 | Rockchip → ARMv8 → UMI UM3568M2 X4s v13 |
| 根文件系统 | ext4，块大小 4 KiB |
| 两个 2.5G 网口 | 将 `kmod-r8169` 和 `r8169-firmware` 选为 `<*>` |
| 网络脚本 | 保留 `ppp`，打包时会检查 `/lib/netifd/ppp-up` |
| [eMMC 扩容](Expansion.md) | 精简配置需要手动将 `umi-um3568m2-utils` 选为 `<*>` |

启动分区 p1 共 32 MiB，**内核与 DTB 合计最多 30 MiB**。新增驱动优先使用内核模块。

```sh
(cd work/openwrt && make -j2) && ./tools/pack-openwrt.sh
```

**手动编译后必须运行打包脚本。** `make` 生成内核、DTB 和根文件系统，`pack-openwrt.sh` 将它们组装为 `out/openwrt-25.12.5-umi-um3568m2.img`。再次打包可加 `--output out/custom.img` 指定新文件名。镜像及其同名的 `.sha256` 和 `.json` 文件都不能已存在。

换用其他源码目录时，准备和打包都传入相同的 `--tree DIR`，并在该目录执行 `make`。若模板导入到其他目录，准备时用 `--dts DIR/rk3568-umi-um3568m2.dts`，打包时用 `--assets DIR`。

## 复用本地源码和工作区

**从本地克隆到新工作区。** 本地 OpenWrt Git 仓库需保留 `v25.12.5` 标签，`feeds/` 下需有 `feeds.conf.default` 指定的五个 Git 仓库。若已有下载缓存，可设置 `DOWNLOAD_MIRROR`。

```sh
export DOWNLOAD_MIRROR="file:///path/to/openwrt/dl"
./firmware.sh --image /path/to/board.img --dummy-source /path/to/openwrt --prepare-only
```

`--dummy-source` 只改变 OpenWrt 和 feeds 的 Git 来源，仍校验固定提交。去掉 `--prepare-only` 可直接完成构建，缺少的编译依赖仍需下载。

**接着编译已准备的工作区。** 将下面的路径换成上一步输出的 `Workspace`。该流程重新应用默认配置，自选软件包请沿用上面的手动流程。

```sh
work=work/firmware.XXXXXXXX
./tools/build-public.sh --tree "$work/openwrt" --assets "$work/board" \
  --allow-dirty --skip-feeds --output-dir out/next
```

`--allow-dirty` 允许使用已应用板级修改的源码树。已有 feed 索引和软件包定义链接时才加 `--skip-feeds`。每次使用新的输出目录。已应用实验升级支持的工作区需继续传入 `--experimental-sysupgrade`，切回常规构建时另建干净工作区。

`tools/build-public.sh` 还支持 `--fetch-only` 仅检出源码、`--prepare-only` 仅准备配置、`--components-only` 仅构建组件。常规组件构建只需用 `--dts FILE` 提供设备树，选项详见 `./tools/build-public.sh --help`。

[首页](Home.md) · [刷写与恢复](Install.md) · [测试与验收](Testing.md)
