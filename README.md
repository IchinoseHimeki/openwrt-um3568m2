# OpenWrt for UMI UM3568M2 X4s v13

RK3568B2 四网口软路由的 OpenWrt 25.12.5 板级适配，目标为 `rockchip/armv8`。从 eMMC 启动，默认 `eth0` 至 `eth2` 为 LAN，`eth3` 为 WAN。

[使用手册](docs/Home.md) · [硬件与网口](docs/HARDWARE.md) · [刷写](docs/Install.md) · [eMMC 扩容](docs/Expansion.md) · [sysupgrade](docs/Sysupgrade.md)

## 快速构建

在 Linux 上安装[构建依赖](docs/Build.md)，以普通用户运行。将 `/path/to/board.img` 换成同型号整盘镜像的路径。

```sh
git clone --single-branch --branch main https://github.com/IchinoseHimeki/openwrt-um3568m2.git
cd openwrt-um3568m2
./firmware.sh --image /path/to/board.img --jobs 2
```

整盘镜像和校验和保存在 `out/firmware.*/`。[自选软件包与构建选项](docs/Build.md)

© 2026 Darwin Lee · 原创构建工具、配置、测试和文档采用 [PerryLink GPLNC-1.0（No Claude）](LICENSE)，OpenWrt 集成代码沿用 [GNU GPL](LICENSES/GPL-2.0.txt) 或原许可。详见 [NOTICE](NOTICE)。
