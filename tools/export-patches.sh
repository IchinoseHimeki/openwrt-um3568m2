#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail
TREE="${1:-}"
OUT="${2:-}"
[[ -e "$TREE/.git" && -n "$OUT" ]] || { echo "Usage: $0 openwrt-git-tree output.patch" >&2; exit 2; }

PATHS=(
    target/linux/rockchip/image/armv8.mk
    target/linux/rockchip/armv8/base-files/etc/board.d/02_network
    target/linux/rockchip/armv8/config-6.12
    target/linux/rockchip/files/arch/arm64/boot/dts/rockchip/rk3568-umi-um3568m2.dts
    package/umi-um3568m2-utils
)

mkdir -p "$(dirname "$OUT")"
TEMP="$(mktemp -d "$(dirname "$OUT")/.board-patch.XXXXXX")"
trap 'rm -rf -- "$TEMP"' EXIT
TEMP="$(realpath "$TEMP")"

export GIT_INDEX_FILE="$TEMP/index"
git -C "$TREE" read-tree HEAD
git -C "$TREE" ls-files --cached --others --exclude-standard -z -- "${PATHS[@]}" > "$TEMP/paths"
[[ -s "$TEMP/paths" ]] || { echo "ERROR: no board files found" >&2; exit 1; }
git -C "$TREE" add -A --pathspec-from-file="$TEMP/paths" --pathspec-file-nul
git -C "$TREE" diff --cached --binary --no-ext-diff HEAD -- "${PATHS[@]}" > "$TEMP/board.patch"
[[ -s "$TEMP/board.patch" ]] || { echo "ERROR: generated patch is empty" >&2; exit 1; }
mv -T -- "$TEMP/board.patch" "$OUT"
echo "Patch exported: $OUT"
