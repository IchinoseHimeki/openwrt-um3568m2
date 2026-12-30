#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$PROJECT/scripts/openwrt_source.sh"
TREE="$PROJECT/work/openwrt"
SEED=""
DTS="$PROJECT/vendor/local/rk3568-umi-um3568m2.dts"

while (($#)); do
    case "$1" in
        --tree|--config|--dts)
            [[ $# -ge 2 && -n "$2" ]] || { echo "Missing value for $1" >&2; exit 2; }
            case "$1" in
                --tree) TREE="$2" ;;
                --config) SEED="$2" ;;
                --dts) DTS="$2" ;;
            esac
            shift 2 ;;
        -h|--help)
            echo "Usage: $0 [--tree DIR] [--config FILE] [--dts FILE]"
            exit 0 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done

[[ $EUID -ne 0 ]] || { echo "Run OpenWrt builds as a regular user." >&2; exit 1; }
[[ -z "$SEED" || -f "$SEED" ]] || { echo "Configuration file missing: $SEED" >&2; exit 1; }
[[ -f "$DTS" ]] || { echo "Device tree missing: $DTS. Import a board image as described in README.md." >&2; exit 1; }
ensure_openwrt_checkout "$TREE"
TREE="$(realpath "$TREE")"
"$PROJECT/tools/prepare-feeds.sh" "$TREE" 1
"$PROJECT/tools/apply-board-support.sh" --openwrt-tree "$TREE" --dts "$DTS" --with-emmc-utils
if [[ -n "$SEED" ]]; then
    if [[ ! "$SEED" -ef "$TREE/.config" ]]; then
        cp "$SEED" "$TREE/.config"
    fi
elif [[ ! -s "$TREE/.config" ]]; then
    cp "$PROJECT/configs/openwrt-25.12.5-cn.config" "$TREE/.config"
fi
make -C "$TREE" defconfig
for selection in CONFIG_TARGET_rockchip_armv8_DEVICE_umi_um3568m2=y CONFIG_TARGET_ROOTFS_EXT4FS=y CONFIG_TARGET_EXT4_BLOCKSIZE_4K=y; do
    grep -Fxq "$selection" "$TREE/.config" || {
        echo "Select $selection in OpenWrt .config (or pass a seed with --config)." >&2
        exit 1
    }
done
printf 'cd %q\nmake menuconfig\nmake -j2\n' "$TREE"
