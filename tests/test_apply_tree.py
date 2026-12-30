#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
from __future__ import annotations

import hashlib
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DTS = r'''/dts-v1/;
/ {
    model = "UMI UM3568M2";
    compatible = "umi,um3568m2-v13", "rockchip,rk3568";
    aliases {
        ethernet0 = "/ethernet@fe010000";
        ethernet1 = "/ethernet@fe2a0000";
    };
    interrupt-controller@fd400000 {
        compatible = "arm,gic-v3";
        interrupt-controller@fd440000 {
            compatible = "arm,gic-v3-its";
        };
    };
    pcie@fe270000 {
        pcie@0,0 {
            pcie-eth@10,0 {
                label = "eth3";
            };
        };
    };
    pcie@fe280000 {
        pcie@0,0 {
            pcie-eth@20,0 {
                label = "eth2";
            };
        };
    };
    gpio-leds {
        led-0 {
            label = "green:status";
            gpios = <1 2 0>;
            linux,default-trigger = "timer";
        };
        led-1 {
            label = "red:status";
            gpios = <1 3 0>;
            default-state = "on";
        };
    };
};
'''


def digest(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for path in sorted(paths):
        h.update(str(path).encode())
        if path.is_file():
            h.update(path.read_bytes())
    return h.hexdigest()


with tempfile.TemporaryDirectory() as td:
    base = Path(td)
    tree = base / "openwrt"
    dts = base / "vendor.dts"
    dts.write_text(DTS)

    (tree / "target/linux/rockchip/image").mkdir(parents=True)
    (tree / "target/linux/rockchip/image/armv8.mk").write_text("# synthetic\n")

    net = tree / "target/linux/rockchip/armv8/base-files/etc/board.d/02_network"
    net.parent.mkdir(parents=True)
    net.write_text(
        "#!/bin/sh\n"
        ". /lib/functions/uci-defaults.sh\n"
        "board_config_update\n"
        "case \"$(board_name)\" in\n"
        "\t# BEGIN UMI UM3568M2 FINAL\n"
        "\tumi,um3568m2)\n"
        "\t\tucidef_set_interfaces_lan_wan 'eth0 eth1 eth3' 'eth2'\n"
        "\t\t;;\n"
        "\t# END UMI UM3568M2 FINAL\n"
        "\t# BEGIN UMI UM3568M2\n"
        "\tumi,um3568m2)\n"
        "\t\tucidef_set_interface_lan 'eth0'\n"
        "\t\t;;\n"
        "\t# END UMI UM3568M2\n"
        "\t*)\n"
        "\t\tucidef_set_interface_lan 'eth0'\n"
        "\t\t;;\n"
        "esac\n"
        "board_config_flush\n"
    )

    cfg = tree / "target/linux/rockchip/armv8/config-6.12"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text("# CONFIG_MMC is not set\n")
    (tree / "Makefile").write_text("# synthetic\n")

    old_expand = tree / "package/umi-um3568m2-defaults/files/usr/sbin/umi-expand-emmc"
    old_expand.parent.mkdir(parents=True)
    old_expand.write_text("#!/bin/sh\nawk '$2 == \"/\" { print $1; exit }' /proc/mounts\n")
    old_init = tree / "package/umi-um3568m2-defaults/files/etc/init.d/umi-expand-emmc"
    old_init.parent.mkdir(parents=True)
    old_init.write_text("#!/bin/sh\n# old helper\n")

    local_file = tree / "package/umi-um3568m2-utils/local-note"
    local_file.parent.mkdir(parents=True)
    local_file.write_text("not part of the overlay")
    cmd = [
        str(ROOT / "tools/apply-board-support.sh"),
        "--openwrt-tree", str(tree),
        "--dts", str(dts),
        "--with-emmc-utils",
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    targets = [
        tree / "target/linux/rockchip/image/armv8.mk",
        net,
        cfg,
        tree / "target/linux/rockchip/files/arch/arm64/boot/dts/rockchip/rk3568-umi-um3568m2.dts",
    ] + list((tree / "package/umi-um3568m2-utils").rglob("*"))
    targets += [old_expand, old_init]
    first = digest(targets)
    source_times = {path: path.stat().st_mtime_ns for path in targets[:4]}

    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    targets = [
        tree / "target/linux/rockchip/image/armv8.mk",
        net,
        cfg,
        tree / "target/linux/rockchip/files/arch/arm64/boot/dts/rockchip/rk3568-umi-um3568m2.dts",
    ] + list((tree / "package/umi-um3568m2-utils").rglob("*"))
    targets += [old_expand, old_init]
    second = digest(targets)

    assert local_file.read_text() == "not part of the overlay"
    # Exercise the generated, locally constructed shell case with recording stubs.
    simulated = """
board_name() { echo umi,um3568m2; }
board_config_update() { :; }
board_config_flush() { :; }
ucidef_set_interfaces_lan_wan() { printf 'LAN=%s WAN=%s\\n' "$1" "$2"; }
ucidef_set_network_device_path() { printf '%s=%s\\n' "$1" "$2"; }
""" + net.read_text().replace(". /lib/functions/uci-defaults.sh", "")
    assert subprocess.check_output(["sh", "-ec", simulated], text=True).splitlines() == [
        "eth2=platform/3c0400000.pcie/pci0001:10/0001:10:00.0/0001:11:00.0",
        "eth3=platform/3c0800000.pcie/pci0002:20/0002:20:00.0/0002:21:00.0",
        "LAN=eth0 eth1 eth2 WAN=eth3",
    ]
    assert first == second, "board support application must be idempotent"
    assert source_times == {path: path.stat().st_mtime_ns for path in targets[:4]}, "unchanged board sources must preserve mtimes for kernel build caching"
    assert "ucidef_set_interfaces_lan_wan 'eth0 eth1 eth2' 'eth3'" in net.read_text()
    assert net.read_text().count("umi,um3568m2)") == 1
    assert 'UM3568M2 FINAL' not in net.read_text(), "legacy case must be replaced, not shadow new mapping"
    assert (tree / "target/linux/rockchip/image/armv8.mk").read_text().count(
        "define Device/umi_um3568m2"
    ) == 1
    assert "/proc/self/mountinfo" in old_expand.read_text()
    assert "/proc/mounts" not in old_expand.read_text()
    assert old_expand.read_bytes() == (
        ROOT / "openwrt-overlay/package/umi-um3568m2-utils/files/usr/sbin/umi-expand-emmc"
    ).read_bytes()

print("PASS: OpenWrt tree application is idempotent")
