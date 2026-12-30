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
OUTPUT="$PROJECT/out/openwrt-${OPENWRT_TAG#v}-umi-um3568m2.img"
ASSETS="$PROJECT/vendor/local"

while (($#)); do
    case "$1" in
        --tree|--output|--assets)
            [[ $# -ge 2 && -n "$2" ]] || { echo "Missing value for $1" >&2; exit 2; }
            case "$1" in
                --tree) TREE="$2" ;;
                --output) OUTPUT="$2" ;;
                --assets) ASSETS="$2" ;;
            esac
            shift 2 ;;
        -h|--help)
            echo "Usage: $0 [--tree DIR] [--output FILE] [--assets DIR]"
            exit 0 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done

exec python3 "$PROJECT/scripts/assemble_bundled_image.py" \
    --openwrt-tree "$TREE" --assets "$ASSETS" --output "$OUTPUT"
