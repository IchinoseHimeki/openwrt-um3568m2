# UMI UM3568M2 X4s v13 硬件规格

UMI UM3568M2 X4s v13 是一款基于 Rockchip RK3568B2 的四网口 ARM64 软路由，配有 4 GiB 内存、32 GB SanDisk eMMC、M.2 NVMe 扩展接口、两个千兆网口和两个 2.5G 网口。机身提供 USB Type-A、HDMI、Type-C 供电接口和 RST 按键孔。设备从 eMMC 启动，已运行 OpenWrt 25.12.5 和 Linux 6.12.94。

芯片型号和外部接口来自板卡照片。内存容量、网口驱动、串口和启动布局来自实机记录和设备树。

## 基本规格

| 项目 | 参数 |
|---|---|
| 板卡型号 | UMI UM3568M2 X4s v13 |
| SoC / CPU | Rockchip RK3568B2，四核 Cortex-A55 |
| 架构 | ARMv8-A / AArch64（Linux `arm64`） |
| 内存 | 4 GiB |
| 板载存储 | 32 GB eMMC，SanDisk `SDINADF4-32G` |
| 扩展存储 | M.2 NVMe 插槽 |
| 网络接口 | 2 × 1GbE + 2 × 2.5GbE |
| 千兆网口 | RK3568 双 GMAC + Realtek RTL8211F PHY |
| 2.5G 网口 | 两颗 Realtek RTL8125B，通过 PCIe 连接 |
| 调试串口 | UART2，`ttyS2`，1500000 baud，8N1，无流控 |
| USB | 1 × 外部 Type-A，蓝色接口 |
| 显示 | 1 × 标准 HDMI |
| 供电 | USB Type-C 接口 |
| 按键 | 机壳 `RST` 小孔 |
| 指示灯 | 机壳标注 `PWR`、`RUN`，设备树定义红、绿 GPIO LED |
| 设备标识 | `umi,um3568m2`、`rockchip,rk3568` |
| OpenWrt 目标 | `rockchip/armv8`，软件包架构 `aarch64_generic` |

扩容后的根分区约为 29.03 GiB，分区信息见下表。

## 网口连接与驱动

面对网口一侧，机壳丝印从左到右为 `ETH0`、`ETH1`、`ETH2`、`ETH3`。

| 位置 | 接口 | 速率 | 硬件连接 | Linux 驱动 | 默认用途 |
|---|---|---|---|---|---|
| 左一 | `eth0` | 1GbE | GMAC `fe010000` → RTL8211F | `st_gmac` | LAN |
| 左二 | `eth1` | 1GbE | GMAC `fe2a0000` → RTL8211F | `st_gmac` | LAN |
| 左三 | `eth2` | 2.5GbE | PCIe `fe270000` → RTL8125B | `r8169` | LAN |
| 最右 | `eth3` | 2.5GbE | PCIe `fe280000` → RTL8125B | `r8169` | WAN |

两路 GMAC 使用 `rgmii-id`。两个 PCIe 网口在实机记录中均协商到 2.5 Gbps 全双工，固件版本为 `rtl8125b-2_0.0.2 07/13/20`。

| 接口 | 控制器寄存器地址 | Linux 平台路径 | PCI 地址 |
|---|---|---|---|
| `eth2` | `fe270000` | `3c0400000.pcie` | `0001:11:00.0` |
| `eth3` | `fe280000` | `3c0800000.pcie` | `0002:21:00.0` |

系统启动时按设备路径固定网口名称。适配时以启动完成后的名称为准。

```text
br-lan = eth0 eth1 eth2
wan    = eth3
```

## 外部接口与扩展存储

网口面从左到右为 PWR/RUN 指示灯、四个 RJ45 网口和一个蓝色 USB Type-A 接口。另一接口面提供标准 HDMI、标注 `TYPE-C` 的接口和 `RST` 小孔。

M.2 插槽用于 NVMe 扩展。

## eMMC 与启动布局

设备使用 MBR 分区表，启动链为 SPL、U-Boot 和 `boot.scr`。p1 保存内核与设备树，p2 保存 ext4 根文件系统。

扇区大小为 512 字节。

| 分区 | 起始扇区 | 扇区数 | 容量 | 内容 |
|---|---:|---:|---|---|
| p1 | 65536 | 65536 | 32 MiB | `kernel.img`、`rockchip.dtb`、`boot.scr` |
| 镜像 p2 | 196608 | 随构建配置确定 | 随 rootfs 大小确定 | OpenWrt 根文件系统 |
| 实机扩容后 p2 | 196608 | 60874752 | 约 29.03 GiB | 扩容后的根文件系统 |

实机记录中的 eMMC 设备为 `mmcblk1`，根分区为 `PARTUUID=5452574f-02`。扩容先核对 ext4 根挂载的主次设备号与启动 PARTUUID，升级在进入 RAM 前核实同一根分区。两者都会拒绝检测到的同签名克隆盘。设备名以本次启动为准。

组装时保留启动链，替换内核、DTB 和根文件系统。详见[构建镜像](Build.md)和[分区扩容](Expansion.md)。

## 串口与状态灯

UART2 控制器地址为 `fe660000`，设备树指定 `stdout-path = "serial2:1500000n8"`。

```sh
picocom -b 1500000 /dev/ttyUSB0
```

先确认针脚顺序和电平，再连接 GND 并交叉连接 TX 和 RX。

设备树中的 LED 定义如下。

| 状态灯 | GPIO | 有效电平 | OpenWrt 别名 |
|---|---|---|---|
| 绿色 | GPIO0_B7 | 高电平 | `led-boot`、`led-running`、`led-upgrade` |
| 红色 | GPIO2_D7 | 高电平 | `led-failsafe` |

`adc-keys/key-menu` 缺少有效键码，设备树转换器会禁用该子节点。

## 固件适配要点

- 保留两路 GMAC、Realtek PHY 和 `r8169` 支持。
- 保留 `CONFIG_ARM_GIC_V3_ITS=y`、`CONFIG_ROCKCHIP_ERRATUM_3568002=y` 和设备树中的 ITS `dma-noncoherent`。它们对应 RK3568 中断控制器的处理。
- GMAC 使用 `rgmii-id`，由 PHY 提供时钟延迟。
- 从 OpenWrt 生成的 `root.ext4` 组装镜像，保留文件权限、所有者和设备节点。
- p1 共 32 MiB，打包时内核与 DTB 的总大小上限为 30 MiB。新增功能优先使用模块包。

## 板级核对清单

- 记录 DDR 颗粒、频率、SPI NOR 型号、UART 针脚与电平。
- 核对 PWR/RUN 与 GPIO LED 的对应关系、RST 接线、USB 速率、HDMI 模式及 Type-C 供电规格。
- 核对 SATA 布线、M.2 插槽尺寸与 Key 类型，记录 NVMe 所用 PCIe 通道、枚举及启动结果。

[实机验收](Testing.md) · [返回手册](Home.md)
