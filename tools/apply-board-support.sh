#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OPENWRT_TREE=""
DTS="$PROJECT_DIR/vendor/local/rk3568-umi-um3568m2.dts"
WITH_EMMC=0

usage() {
    cat <<'EOF'
Usage:
  apply-board-support.sh --openwrt-tree PATH [--dts FILE] [--with-emmc-utils]
  Uses vendor/local/rk3568-umi-um3568m2.dts by default.
EOF
}

while (($#)); do
    case "$1" in
        --openwrt-tree) OPENWRT_TREE="$2"; shift 2 ;;
        --dts) DTS="$2"; shift 2 ;;
        --with-emmc-utils) WITH_EMMC=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "ERROR: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

[[ -n "$OPENWRT_TREE" && -f "$OPENWRT_TREE/Makefile" ]] || {
    echo "ERROR: --openwrt-tree must point to an OpenWrt source tree" >&2
    exit 1
}
[[ -n "$DTS" && -f "$DTS" ]] || {
    echo "Device tree missing: $DTS. Import a board image as described in README.md." >&2
    exit 1
}

TMP_DTS="$(mktemp --suffix=.dts)"
trap 'rm -f "$TMP_DTS"' EXIT

python3 "$PROJECT_DIR/scripts/normalize_dts.py" "$DTS" "$TMP_DTS"
ARGS=(--openwrt-tree "$OPENWRT_TREE" --normalized-dts "$TMP_DTS")
((WITH_EMMC)) && ARGS+=(--with-emmc-utils)
python3 "$PROJECT_DIR/scripts/apply_openwrt_tree.py" "${ARGS[@]}"

echo "Board support applied. Run make defconfig after copying a config seed."
