#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail

TREE="${1:-}"
[[ -f "$TREE/Makefile" && -x "$TREE/scripts/feeds" ]] || {
    echo "Usage: $0 /path/to/openwrt-tree" >&2
    exit 2
}

(
    cd "$TREE"
    if [[ "${2:-0}" == 1 ]]; then
        ./scripts/feeds update -a
    elif [[ ! -f feeds/packages.index || ! -f feeds/luci.index ]]; then
        echo 'ERROR: feed indexes missing. Initialize with --update-feeds (network access required).' >&2
        exit 1
    fi
    # Resolve all feed definitions for every profile. Only .config selects packages.
    ./scripts/feeds install -a
)
