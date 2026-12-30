#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Apply UM3568M2 board support to an OpenWrt v25.12.5 tree idempotently."""
from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


def write_if_changed(path: Path, text: str) -> None:
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def copy_if_changed(source: Path, target: Path) -> None:
    """Copy a packaged board file without invalidating build caches when unchanged."""
    if target.is_symlink() or any(p.is_symlink() for p in target.parents):
        raise ValueError(f"Refusing to install through symlink: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if (not target.exists() or target.read_bytes() != source.read_bytes()
            or target.stat().st_mode != source.stat().st_mode):
        shutil.copy2(source, target)


def replace_profile(path: Path) -> None:
    fragment = (PROJECT / "board/fragments/armv8.mk.fragment").read_text()
    text = path.read_text()
    text = re.sub(
        r"\ndefine Device/umi_um3568m2\n.*?\nTARGET_DEVICES \+= umi_um3568m2\n",
        "\n",
        text,
        flags=re.S,
    )
    write_if_changed(path, text.rstrip() + "\n\n" + fragment.rstrip() + "\n")


def replace_network(path: Path) -> None:
    fragment = (PROJECT / "board/fragments/02_network.fragment").read_text().rstrip() + "\n"
    text = path.read_text()
    text = re.sub(
        r"^[ \t]*# BEGIN UMI UM3568M2(?: FINAL)?\n.*?^[ \t]*# END UMI UM3568M2(?: FINAL)?(?:\n|$)",
        "\n",
        text,
        flags=re.S | re.M,
    )
    if re.search(r"(?m)^[ \t]*umi,um3568m2\)", text):
        raise SystemExit("Unrecognized existing UMI network case; refusing to append a shadowed case")
    wrapped = "\t# BEGIN UMI UM3568M2\n" + fragment + "\t# END UMI UM3568M2\n"
    wildcard = re.search(r"(?m)^[ \t]*\*\)[ \t]*\n[ \t]+ucidef_set_interface_lan", text)
    if not wildcard:
        raise SystemExit("Rockchip 02_network wildcard case was not found")
    prefix = text[:wildcard.start()].rstrip() + "\n"
    text = prefix + wrapped + text[wildcard.start():]
    if text.index("umi,um3568m2)") > text.index("*)"):
        raise SystemExit("UMI network case was inserted below wildcard")
    write_if_changed(path, text)


def merge_kernel_config(path: Path) -> None:
    fragment = (PROJECT / "board/fragments/config-6.12.fragment").read_text().splitlines()
    desired = dict(line.split("=", 1) for line in fragment if line and not line.startswith("#"))
    lines = path.read_text().splitlines()
    for symbol, value in desired.items():
        lines = [
            line for line in lines
            if not line.startswith(symbol + "=") and line != f"# {symbol} is not set"
        ]
        lines.append(f"{symbol}={value}")
    write_if_changed(path, "\n".join(lines).rstrip() + "\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--openwrt-tree", required=True, type=Path)
    parser.add_argument("--normalized-dts", required=True, type=Path)
    parser.add_argument("--with-emmc-utils", action="store_true")
    args = parser.parse_args()

    tree = args.openwrt_tree.resolve()
    required = {
        "armv8.mk": tree / "target/linux/rockchip/image/armv8.mk",
        "02_network": tree / "target/linux/rockchip/armv8/base-files/etc/board.d/02_network",
        "config-6.12": tree / "target/linux/rockchip/armv8/config-6.12",
    }
    for name, path in required.items():
        if not path.is_file():
            raise SystemExit(f"OpenWrt v25.12.5 layout mismatch: missing {name}: {path}")

    target_dts = tree / "target/linux/rockchip/files/arch/arm64/boot/dts/rockchip/rk3568-umi-um3568m2.dts"
    target_dts.parent.mkdir(parents=True, exist_ok=True)
    # OpenWrt's kernel preparation stamp includes file mtimes. Recopying an
    # identical DTS unnecessarily discards the entire compiled kernel directory.
    if not target_dts.exists() or target_dts.read_bytes() != args.normalized_dts.read_bytes():
        shutil.copy2(args.normalized_dts, target_dts)

    replace_profile(required["armv8.mk"])
    replace_network(required["02_network"])
    merge_kernel_config(required["config-6.12"])

    package_target = tree / "package/umi-um3568m2-utils"
    if args.with_emmc_utils:
        package = PROJECT / "openwrt-overlay/package/umi-um3568m2-utils"
        for source in package.rglob("*"):
            if source.is_file():
                copy_if_changed(source, package_target / source.relative_to(package))

        # Keep the expansion helpers in sync in trees with the defaults package.
        defaults = tree / "package/umi-um3568m2-defaults/files"
        if defaults.is_dir():
            copy_if_changed(
                PROJECT / "openwrt-overlay/package/umi-um3568m2-utils/files/usr/sbin/umi-expand-emmc",
                defaults / "usr/sbin/umi-expand-emmc",
            )
            copy_if_changed(
                PROJECT / "openwrt-overlay/package/umi-um3568m2-utils/files/etc/init.d/umi-expand-emmc",
                defaults / "etc/init.d/umi-expand-emmc",
            )

    print(f"Applied UM3568M2 board support to {tree}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
