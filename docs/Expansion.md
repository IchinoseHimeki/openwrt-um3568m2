# eMMC 扩容

刷入整盘镜像后，根分区 p2 的初始容量取决于构建配置。`umi-expand-emmc` 可把 p2 扩到 eMMC 末端，再让 ext4 使用整个分区。

## 1. 查看当前容量

在板上以 root 运行以下命令。

```sh
umi-expand-emmc status
df -hT /
/etc/init.d/umi-expand-emmc enabled && echo '扩容服务已启用'
```

如果找不到命令，检查固件是否包含 `umi-um3568m2-utils`。自选软件包时在 `Utilities` 下将它选为 `<*>`，见[构建固件](Build.md)。若服务已安装但未启用，执行 `/etc/init.d/umi-expand-emmc enable`，让它在重启后自动扩展 ext4。

| 输出 | 含义 |
|---|---|
| `root_device`、`disk` | 本次启动实际使用的根分区和 eMMC |
| `free_tail_mib` | p2 之后的空闲容量，单位为 MiB |
| `mbr_p2_sectors`、`p2_size_sectors` | 分区表和运行中内核各自记录的 p2 扇区数 |
| `ext4_blocks` | 文件系统块数，每块 4 KiB，相当于 8 个扇区 |
| `state` | 扩容进度。`none` 只表示没有待办记录 |

工具核对启动 PARTUUID 和实际挂载的可写 ext4 根分区。支持的[分区布局](HARDWARE.md)是 512 字节扇区的 eMMC，MBR 仅有 p1、p2，p2 起始扇区为 196608。

## 2. 开始扩容

**先备份配置和业务数据到电脑，备好[整盘恢复镜像](Install.md)。** 断开同签名克隆盘，保持供电稳定，等其他升级操作结束。

当 `state=none` 且两处 p2 扇区数一致时，根据剩余空间决定下一步。

- `free_tail_mib` 至少为 128 时，可运行下方命令扩展 p2。分区表写入并回读成功后，设备会自动重启，SSH 会断开。
- 尾部不足 128 MiB，但 `ext4_blocks × 8` 小于 `p2_size_sectors` 时，同一命令只扩展 ext4。
- 尾部不足 128 MiB 且文件系统已占满分区时，无需操作。

```sh
umi-expand-emmc apply
```

改表前，工具会将首扇区及分区表转储保存到 `/root/partition-table-*`，并在 `/etc/umi-expand-emmc.pending` 记录进度。它只修改 p2 条目，保留起始扇区。重启后，启动服务检测到进度文件才执行 `finish`，将 ext4 扩至 p2 容量。

## 3. 重新登录并验收

```sh
umi-expand-emmc status
df -hT /
logread -e umi-expand-emmc
```

确认 `state=none`，`mbr_p2_sectors` 与 `p2_size_sectors` 相同，且 `ext4_blocks × 8` 等于该扇区数。扩展分区后，尾部应只剩对齐余量。`df` 显示的可用空间还要扣除文件系统开销和已用空间。

## 中断后如何继续

先重新运行 `umi-expand-emmc status`。保留分区表备份和进度文件，按当前状态处理。

| 状态 | 处理 |
|---|---|
| `reboot` | 盘上分区表已更新，内核仍使用旧长度。断开同签名克隆盘后重启，再验收。 |
| `pending` | 对照改表前的记录。MBR 和内核都仍为旧长度时重新执行 `umi-expand-emmc apply`。两者都已达到目标长度时执行 `umi-expand-emmc finish`。 |
| `legacy` | 检测到旧版空进度文件，且尾部不足 2048 个扇区。核对 p2 已扩大、内核长度一致后执行 `umi-expand-emmc finish`。 |
| `none` | 若文件系统仍偏小，回到第 2 步按实际容量处理。 |

若检查报磁盘身份、进度或回读不匹配，停止写入，保存报错、日志和分区表备份。尤其是写后回读失败时，先核对备份再决定是否重启。不要删除进度文件强行重试。完成验收后再进行 [sysupgrade](Sysupgrade.md)。
