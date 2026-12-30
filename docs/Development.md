# 板级开发

[首页](Home.md) · [构建固件](Build.md) · [硬件规格](HARDWARE.md) · [测试与验收](Testing.md)

在本仓库修改板级片段、配置和工具，再把改动应用到独立的 OpenWrt 工作树。工作树用于编译和验证，直接在其中修改的文件不会自动同步回本仓库。

## 代码放在哪里

| 路径 | 职责 |
|---|---|
| `firmware.sh`、`tools/build-public.sh` | 前者创建独立工作区，后者准备源码、调用编译入口、组装并检查整盘镜像 |
| `tools/prepare-openwrt.sh`、`tools/pack-openwrt.sh` | 手动选包流程的准备和打包入口，期间由开发者运行 `make menuconfig` 和 `make` |
| `build.sh`、`configs/` | 合并和核对配置，编译内核和根文件系统，核对产物来源、默认服务和 APK |
| `board/fragments/` | 写入 OpenWrt 的设备定义、网口配置、内核配置和实验升级相关脚本 |
| `openwrt-overlay/package/` | 在板上运行的 eMMC 扩容工具、启动服务和实验升级器 |
| `scripts/` | 在构建主机上处理设备树、修改 OpenWrt 工作树、记录来源、组装和校验镜像 |
| `tests/` | 用临时源码树、普通文件和 ext4 镜像做回归，并对本地编译的成品做回放 |

## 修改板级支持

OpenWrt 版本固定在 `scripts/openwrt_source.sh`，五个 feed 的提交由上游 `feeds.conf.default` 固定。按[构建说明](Build.md)使用 `--prepare-only`，无需编译即可检查工作树差异和 `config-resolved.config`。普通构建和实验升级构建分开准备，避免两种配置相互影响。

- **设备树与网口**　`scripts/normalize_dts.py` 校验板卡标识，调整网口别名和 LED，为 GIC 和 ITS 补齐 `dma-noncoherent`。修改数字 phandle 后核对所有引用。`scripts/apply_openwrt_tree.py` 将网口分支插在通配分支前。对照[硬件规格](HARDWARE.md)复核两个 PCIe 路径与 `eth2`、`eth3` 的对应关系。
- **扩容与升级**　修改[扩容工具](Expansion.md)时同时检查启动服务和中断恢复。实验构建通过 `scripts/install_sysupgrade.py` 接入平台升级和配置恢复逻辑。修改[升级器](Sysupgrade.md)时一并检查 RAM 阶段依赖、旧版迁移、配置保留和拒绝写入的条件。
- **镜像布局**　共用 `scripts/image_layout.py` 解析 MBR。`scripts/assemble_bundled_image.py` 保留 SPL、U-Boot、`boot.scr` 和分区起点，写入同批内核、DTB 和 ext4 根文件系统。`scripts/assemble_recovery.py` 另行核对基础镜像的 SHA-256 和 DTB，保留原分区长度。

## 导出并验证板级补丁

将 `TREE` 换成准备好的 OpenWrt 工作树，`CLEAN` 指向同一提交的干净副本。`firmware.sh` 会在启动时打印工作区路径，工作树是其下的 `openwrt/`。

```sh
TREE=work/openwrt
CLEAN=/path/to/clean-openwrt
git -C "$TREE" rev-parse HEAD
git -C "$CLEAN" rev-parse HEAD
./tools/export-patches.sh "$TREE" out/board-support.patch
git -C "$CLEAN" apply --check "$PWD/out/board-support.patch"
```

导出脚本使用临时 Git 索引，按工作树当前内容与 `HEAD` 比较，保留原暂存区。补丁只覆盖设备定义、`02_network`、`config-6.12`、板级 DTS 和 `package/umi-um3568m2-utils`，包含这些路径下未被忽略的新文件。构建配置、模块自动加载策略、实验升级集成和打包工具仍需使用本仓库的源码。

## 留存构建依据

完整构建时，`build.sh` 在编译前后核对源码、feed 和配置，并按根文件系统中的包身份及内核 ABI 筛选 APK。额外安装内核模块时使用同批 APK。

本地保存项目提交、`config-resolved.config`、`source-lock.json`、`artifacts.json`、`packages-manifest.json`、镜像 SHA-256 和[验收记录](Testing.md)。仓库只维护源码、配置、文档和测试，固件、升级包、APK 和私钥留在本地。
