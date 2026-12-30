#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail

SELLER_IMG=""; KERNEL=""; DTB=""; ROOT_EXT4=""; OUTPUT=""
usage() {
    cat <<'EOF'
Usage:
  assemble-vendor-image.sh --seller-image FILE --kernel Image --dtb FILE \
    --root-ext4 FILE --output FILE
EOF
}
while (($#)); do
    case "$1" in
        --seller-image) SELLER_IMG="$2"; shift 2 ;;
        --kernel) KERNEL="$2"; shift 2 ;;
        --dtb) DTB="$2"; shift 2 ;;
        --root-ext4) ROOT_EXT4="$2"; shift 2 ;;
        --output) OUTPUT="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "ERROR: unknown option: $1" >&2; exit 2 ;;
    esac
done
for pair in "$SELLER_IMG:seller image" "$KERNEL:kernel" "$DTB:DTB" "$ROOT_EXT4:root.ext4"; do
    path="${pair%%:*}"; label="${pair#*:}"
    [[ -f "$path" ]] || { echo "ERROR: missing $label: $path" >&2; exit 1; }
done
[[ -n "$OUTPUT" ]] || { echo "ERROR: --output is required" >&2; exit 1; }
[[ $EUID -ne 0 ]] || { echo "ERROR: run as normal user, not root" >&2; exit 1; }
# All public build paths use the same checks and exact root.ext4 length.
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
exec python3 "$PROJECT/scripts/assemble_bundled_image.py" --seller-image "$SELLER_IMG" \
    --kernel "$KERNEL" --dtb "$DTB" --root-ext4 "$ROOT_EXT4" --output "$OUTPUT"
