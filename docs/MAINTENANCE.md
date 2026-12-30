# 维护与验收

## 项目结构

| 入口或目录 | 职责 | 修改后的重点验证 |
|---|---|---|
| `firmware.sh`、`tools/build-public.sh` | 创建工作区、选择板级输入和构建模式、生成整盘文件 | 常规构建与实验构建隔离、输出目录防覆盖 |
| `build.sh`、`configs/` | 解析配置、编译、核对源码和 APK、生成同批组件 | 固定上游及各 feed、内核 ABI、选中的包和启用服务 |
| `board/fragments/`、`openwrt-overlay/package/` | 注入板级片段和在目标机上运行的软件包 | 检查写盘前提、RAM 阶段运行依赖、旧版迁移和中断后的处理 |
| `scripts/` | 主机端设备树转换、来源记录、镜像组装及校验 | 统一使用 `image_layout.py` 解析 MBR，用普通文件模拟分区 |
| `tests/` | 临时源码树、分区和 ext4 文件、升级回放 | 同时验证有效输入与拒绝路径，另做编译成品核对 |

常规整盘组装和旧的 `tools/assemble-vendor-image.sh` 入口共用 `assemble_bundled_image.py`。`assemble_recovery.py` 用于保留原分区长度和设备树的恢复镜像，输入整盘文件须匹配指定的 SHA-256 和 DTB。主机端检查使用 `debugfs` 和 `e2fsck`，无需 sudo、loop 设备或挂载。保留与镜像同名的 `.img.json` 可额外核对整盘与组件的哈希。

## 源码与板级输入

OpenWrt 固定为 `v25.12.5`（`f0a60eee2fe051741c643ea6118718aae1ef17fb`），feed 提交由上游 `feeds.conf.default` 固定。[一键构建](../README.md#一键构建) 通过 `--image` 读取同型号整盘镜像，在临时副本上修正启动分区的 ext4 inode 位图填充。

`normalize_dts.py` 调整板卡标识、网口别名和 LED，在 GIC 和 ITS 节点补齐 `dma-noncoherent`。修改数字 phandle 后核对节点引用。打包保留 SPL、U-Boot、`boot.scr` 和分区起点，写入内核、DTB 和 OpenWrt 生成的 ext4 根文件系统。分区位置见 [硬件规格](HARDWARE.md#emmc-与启动布局)。

### 本地模拟抓取

准备包含 `v25.12.5` 标签和 `feeds/` 下五个 Git 仓库的本地 OpenWrt 源码树。

```sh
./firmware.sh --image /path/to/board.img \
  --dummy-source /path/to/openwrt --prepare-only
```

`--dummy-source` 将 OpenWrt 和 feeds 的 Git 抓取限定为本地文件协议，保留上游提交校验。板级修改和 `make defconfig` 在新工作区执行。`--prepare-only` 在生成 `config-resolved.config` 后结束。去掉此选项会继续下载编译依赖、编译和打包。

### 复用工作区

`tools/build-public.sh --help` 列出构建选项。`--fetch-only` 检出源码，`--prepare-only` 安装板级支持并生成配置，`--components-only` 使用 DTS 构建内核、DTB 和 rootfs。也可用 `--assets DIR` 或 `--dts FILE` 选择板级输入。复用已经应用板级支持的源码树时加 `--allow-dirty`，为每次构建指定新的 `--output-dir`。

已应用实验升级片段的源码树仅用于实验构建。切回普通构建请使用干净源码树。已有 feed 索引和包定义链接时可用 `--skip-feeds`。自选软件包流程使用 `--tree DIR` 时，准备和打包传入同一目录。额外安装内核模块时使用同一构建生成的 APK。

## 导出板级补丁

```sh
./tools/export-patches.sh work/openwrt out/board-support.patch
```

补丁包含 OpenWrt 工作树相对 `HEAD` 的设备配置、网口配置、内核配置、DTS 和 eMMC 工具包。发布补丁时记录基线提交，在干净的对应版本源码树上运行 `git apply --check`。

## eMMC 扩容

先将配置和业务数据备份到其他设备，准备 Loader/Maskrom 恢复镜像，断开克隆盘并确保供电稳定。扩容和 sysupgrade 不能同时进行。用 `umi-expand-emmc status` 查看实际根分区、内核与 MBR 的 p2 长度、ext4 块数及 `state`。工具仅接受匹配本板启动参数、可写的 eMMC p2、512 字节扇区和 4 KiB ext4。

- `state=none` 时，确认布局和空间后才运行 `umi-expand-emmc apply`。尾部空闲至少 128 MiB 才改写第 2 个分区条目，起点固定为 196608 扇区。工具在 `/root/partition-table-*` 保存首扇区及 sfdisk 转储，写前持久化进度，回读通过后会自动重启。
- `state=reboot` 表示盘上分区已变，内核仍使用旧长度。排除外接同签名盘后重启。启动服务只在存在进度文件时执行 `finish`，不会从开机服务重写分区表。
- `state=pending` 时，先对照 MBR、内核和 ext4 的实际长度。分区仍为旧值时重新运行 `apply`，分区已扩大且内核已识别时运行 `umi-expand-emmc finish`。旧版空标记仅在尾部已基本用尽时被接受。分区已扩但文件系统偏小、进度文件缺失时，`apply` 可补做文件系统扩容。
- 完成后用 `umi-expand-emmc status`、`df -hT /` 和 `logread -e umi-expand-emmc` 核对。预期 `state=none`，MBR 和内核 p2 长度相同，ext4 块数乘 8 等于 p2 扇区数。若磁盘身份、进度或回读不符，保留日志和备份，先查明原因，勿删除进度文件强行重试。

## 测试与本地验收

```sh
./tests/run.sh
```

主机测试使用 Python 3.11+、Git、make、dtc、fdtget、unzip、GNU coreutils、GNU tar、gzip、BusyBox、sfdisk 和 e2fsprogs。升级集成测试使用 `fwtool`。以下命令在运行测试前检查依赖，并对编译产物执行镜像校验和升级回放。

```sh
export PATH="/path/to/openwrt/staging_dir/host/bin:$PATH"
UMI_STRICT_TESTS=1 UMI_TEST_BUSYBOX=1 ./tests/run.sh
./tools/verify-image.sh /path/to/openwrt-25.12.5-umi-um3568m2.img
# 以下命令仅用于同时构建了整盘和升级包的输出目录
./tests/replay_firmware.sh /path/to/experimental-output
```

成品回放需要普通用户和足够的临时空间，使用本地可信构建的同一批产物。按历史记录在支持稀疏文件的临时目录中模拟 60874752 扇区的 p2。用 sfdisk 扩大真实镜像的 MBR 副本，执行升级包解析、写前检查、p2 数据写入与读回、e2fsck 和 resize2fs。模拟挂载、设备号及授权标记，复查配置副本、启动文件和扩容后的块数。

### 本次离线验收记录

以 OpenWrt 25.12.5 的固定提交和五个 feed、同型号整盘镜像、简体中文配置及 `--experimental-sysupgrade` 完整编译。下表记录 2026-12-30 的构建结果。

| 范围 | 结果 |
|---|---|
| 构建准备 | 干净工作区保留普通配置 141 项、实验配置 156 项，导出补丁可应用于上游基线 |
| 离线回归 | 两轮各 76 项通过，第二轮使用 BusyBox ash 复测扩容路径。另用 `9e10843` 和 `da1bfc2` 的平台脚本与升级器验证锁定状态迁移与安装回退 |
| 成品与包 | 18,057,224 字节 ARM64 内核、60,578 字节 DTB、2 GiB ext4。核对 386 个 APK、249 个 kmod 包、396 个内核模块及签名索引 |
| 启动链 | 回读 MBR、SPL/U-Boot、分区间隙与 `boot.scr`。整盘和升级包中的三份组件一致，迁移包中的平台脚本、升级器与根文件系统一致 |
| 文件级回放 | 用真实升级包在普通文件上将 2 GiB 根文件系统扩至 7,609,344 个 4 KiB 块，读回一致，`e2fsck -fn` 通过。配置备份与服务恢复使用模拟挂载目录 |
| ARM64 用户态 | QEMU 运行 36 项检查，覆盖目标 shell、磁盘工具、稀疏写入参数、DTB 读取及只读文件系统检查 |

### 实机验收

1. 记录候选镜像的 SHA-256、板卡版本、系统和内核版本。
2. 完成冷启动和重启，检查三个 LAN 口、WAN 连通性和两个 2.5G 口的协商速率。
3. 核对根分区容量、扩容后的启动，以及同批 APK 的内核 ABI。
4. 验证 Loader/Maskrom 恢复流程，必要时通过 UART2 采集启动日志。[串口参数](HARDWARE.md#串口与状态灯)
5. 在备用设备上分别验证原始与扩容后的 p2、保留配置与 `-n`、异常包、空间不足、较大备份和断电恢复。

### 本地留档

仓库维护可构建的源码和测试。自编镜像、升级包、密钥及配套 APK 保留在本地。记录构建所用的 Git 提交、配置、OpenWrt 和 feed 版本、镜像 SHA-256、APK 索引及验收结果，便于复查。

## 专用 sysupgrade

专用升级采用单槽写入，默认锁定。Loader/Maskrom 使用整盘镜像 `.img`，专用升级器使用 `*-EXPERIMENTAL-sysupgrade.tar`。

升级器通过启动 PARTUUID 定位 `umi,um3568m2` 的 eMMC，核对 MBR 双分区布局、启动文件和包内容。升级包包含 `CONTROL`、`kernel`、`dtb`、`root.ext4.gz` 和 fwtool 元数据，兼容版本为 2.0。

| 项目 | 容量 |
|---|---|
| 压缩 rootfs | 至多 512 MiB |
| 解压 rootfs | 至多 4 GiB |
| rootfs 空闲空间 | 至少 128 MiB |
| 压缩配置备份 | 至多 96 MiB |
| 恢复配置空间 | 解压配置、压缩备份和 16 MiB 余量均计入 |
| 稀疏根文件系统 | 按 16 MiB 分块检查，暂存上限 768 MiB |
| 升级暂存空间 | tmpfs 需容纳升级包、提取内容、稀疏根文件系统和备份，保留至少 128 MiB 余量 |

### 构建与预检

```sh
./build.sh --openwrt-tree /path/to/openwrt \
  --boot-script vendor/local/boot.scr --sysupgrade-only \
  --output-dir out/sysupgrade
```

首次准备 feeds 时加 `--update-feeds`，复用已修改的源码树时加 `--allow-dirty`。产物包括专用升级包、校验和、首次迁移工具包及配套 APK。

先核对升级包和迁移工具的 SHA-256，再解压 `umi-sysupgrade-bootstrap-EXPERIMENTAL.tar.gz`。迁移工具按哈希识别原版 Rockchip 平台、当前预装版本和受支持的锁定旧版。旧系统需安装匹配版本的 GNU tar、coreutils-dd、coreutils-od、coreutils-stat、debugfs、fdt-utils、bash、gzip、resize2fs 和 e2fsprogs。

| 步骤 | 命令 | 作用 |
|---|---|---|
| 检查 | `sh install.sh --check` | 核对平台及依赖 |
| 启用 | `sh install.sh --acknowledge-no-rollback` | 安装或解锁升级器，将迁移备份写入 `/root/umi-sysupgrade-migration/` |
| 预检 | `sysupgrade -T /tmp/升级包.tar` | 核对升级包、分区、备份与空间 |
| 刷写前撤销 | `sh install.sh --rollback` | 恢复原升级器或锁定状态，保留当前固件 |

将迁移备份复制到电脑。保留配置时先检查 `boot`、`done`、`network`、`dropbear` 的启动状态。禁用 `boot` 或 `done` 会中断迁移或导致重复恢复，预检会拦截这两种状态。若备份包含会重置网络和服务的 `99-umi-final`，移除该脚本后重新生成备份。曾导致失联的旧包已隔离，升级器拒绝 `-F`。

### 写入与恢复

预检和 RAM 写入阶段都会核对 DTB、内核及根文件系统。升级器在 tmpfs 中稀疏展开根文件系统，校验解压后哈希、ext4、init 与升级器可执行性、平台分发逻辑及 p2 备份保护。RAM 阶段还需确认已卸载目标分区，并重新核对首扇区。升级器只将通过预检的根文件系统写入 p2，读回校验后扩容 ext4，再更新 p1 的内核和 DTB。配置保留模式通过根目录的 `sysupgrade.tgz` 恢复配置与服务状态。`-n` 使用新固件默认配置，仍会保留此前明确授予的实验升级授权。先单独备份后装软件和应用数据。

单槽写入没有自动回滚。写入失败后，升级器会停止自动重启。把 `/tmp/umi-upgrade-log.*` 复制到电脑，再按 [整盘刷写步骤](../README.md#刷入-emmc) 恢复。
