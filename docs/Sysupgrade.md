# 专用 sysupgrade

X4s 使用单槽升级。首次使用要在板上启用升级器，后续升级可直接校验新包并预检。升级覆盖 p2 的系统内容，保留分区大小和 `boot.scr`，没有自动回滚。

## 1. 准备同批升级文件

在电脑上从项目根目录[构建固件](Build.md)。加入 `--experimental-sysupgrade` 会同时生成整盘镜像、升级包和迁移工具，整盘镜像中预装的升级器默认锁定。

```sh
./firmware.sh --image /path/to/board.img --experimental-sysupgrade --jobs 2
```

先把配置、后装软件清单和业务数据备份到电脑，备好用于 [Loader/Maskrom 恢复](Install.md)的 `.img`。保持供电稳定，断开同签名克隆盘。若[扩容](Expansion.md)尚未完成，先完成扩容、重启并验收。

将下列文件及各自同名的 `.sha256` 文件按原名复制到板上的 `/tmp`。

| 文件 | 用途 |
|---|---|
| `openwrt-25.12.5-umi-um3568m2-EXPERIMENTAL-sysupgrade.tar` | 每次升级使用，保留 tar 原样 |
| `umi-sysupgrade-bootstrap-EXPERIMENTAL.tar.gz` | 首次安装或解锁时使用 |

在板上以 root 进入 `/tmp`，检查空间并核对升级包。下文的 `$image` 使用同一终端中设置的绝对路径。

```sh
cd /tmp
df -h /tmp
grep MemAvailable /proc/meminfo
image=/tmp/openwrt-25.12.5-umi-um3568m2-EXPERIMENTAL-sysupgrade.tar
sha256sum -c "$image.sha256"
```

校验失败时停止操作。已启用专用升级器的设备可跳到第 3 步。

## 2. 首次安装或解锁

在 `/tmp` 校验迁移工具，只将它解压到新目录。保持 `install.sh`、`platform.sh` 和 `umi-sysupgrade` 三个文件在一起。

```sh
kit=umi-sysupgrade-bootstrap-EXPERIMENTAL.tar.gz
sha256sum -c "$kit.sha256" &&
  dir=$(mktemp -d /tmp/umi-migration.XXXXXX) &&
  tar -xzf "$kit" -C "$dir" &&
  sh "$dir/install.sh" --check
```

检查会核对板型、平台脚本、升级器版本和依赖。支持匹配的 Rockchip 原版平台、当前预装版以及哈希匹配的锁定旧版。若提示缺少工具，先按当前系统版本补齐依赖再检查，包括 `bash`、GNU `tar`、`gzip`、`coreutils-dd`、`coreutils-od`、`coreutils-stat`、`debugfs`、`fdt-utils`、`resize2fs` 和 `e2fsprogs`。

检查通过并接受单槽写入后，执行以下命令启用升级器。此步会将兼容版本设为 `2.0`。

```sh
sh "$dir/install.sh" --acknowledge-no-rollback
```

将 `/root/umi-sysupgrade-migration/` 单独备份到电脑，保留板上原目录。**刷写前如需撤销本次安装或重新锁定**，在同一终端运行 `sh "$dir/install.sh" --rollback`。此操作只还原升级器及兼容设置。

## 3. 预检并选择配置方式

先确认 p1 未挂载，p2 足以容纳解压后的根文件系统。若 p2 偏小，先单独[扩容](Expansion.md)。重启后需重新上传并校验升级包。

保留配置时，先查看备份清单和开机服务状态。

```sh
sysupgrade -l
for service in boot done network dropbear; do
    /etc/init.d/"$service" enabled && echo "$service enabled" || echo "$service disabled or missing"
done
```

`boot` 和 `done` 负责恢复和清理配置，需保持启用。确认配置备份中没有迁移目录、扩容进度文件和旧的 `/etc/uci-defaults/99-umi-final`。

| 选择一种方式 | 先运行预检 | 通过后再执行写入 |
|---|---|---|
| 保留配置和已有服务的启用状态 | `sysupgrade -T "$image"` | `sysupgrade "$image"` |
| 使用新固件默认配置 | `sysupgrade -n -T "$image"` | `sysupgrade -n "$image"` |

**预检失败时停止，按报错修正后重试。** 升级器拒绝 `-F` 和已隔离的异常包。两种方式都会保留已经授予的升级权限。保留配置时，新系统从 p2 根目录的 `sysupgrade.tgz` 恢复配置，后装软件需另行安装。

## 4. 重启后验收

```sh
ubus call system board
ip link show
df -hT /
uci -q get 'system.@system[0].compat_version'
```

核对板型、版本、三个 LAN 口与 WAN、根分区容量和兼容版本 `2.0`。确认配置及服务状态符合所选方式，详见[测试与验收](Testing.md)。

## 预检限制与故障恢复

| 项目 | 要求 |
|---|---|
| 升级包 | 完整 tar 至多 548 MiB，须位于 `/tmp` 的 RAM 文件系统 |
| 启动分区 p1 | `boot.scr` 与升级包记录一致。内核和 DTB 合计至多 30 MiB，DTB 至多 2 MiB，替换后至少留 1 MiB |
| 根分区 p2 | 4 KiB ext4。压缩 rootfs 至多 512 MiB，解压后至多 4 GiB 且能装入现有 p2，新 rootfs 至少有 128 MiB 空闲 |
| 配置备份 | 压缩后至多 96 MiB。新 rootfs 空间须容纳解压内容、压缩备份及 16 MiB 余量 |
| 临时空间 | `/tmp` 须为 tmpfs，需容纳升级包、提取文件、稀疏 rootfs 和备份。稀疏展开每 16 MiB 检查一次，暂存上限 768 MiB，tmpfs 和可用内存均需保留 128 MiB 余量 |

预检和 RAM 写入阶段都会检查内核、设备树、根文件系统及磁盘布局。写入前再次确认目标分区已卸载、MBR 未变。升级器先写 p2，读回校验后把 ext4 扩到现有 p2 的大小，最后更新 p1 的内核和设备树。

若写入失败，升级器会停止自动重启。SSH 可能已经断开，使用[调试串口](HARDWARE.md)查看最后阶段。重启前尽量保存 `/tmp/umi-upgrade-log.*` 中的 `result.txt`、`phases.log` 和错误日志。若写入已中断，用[整盘镜像恢复](Install.md)。
