#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.

OPENWRT_REPOSITORY=https://git.openwrt.org/openwrt/openwrt.git
OPENWRT_TAG=v25.12.5
OPENWRT_COMMIT=f0a60eee2fe051741c643ea6118718aae1ef17fb

check_openwrt_revision() {
    local tree="$1" revision
    if [[ ! -e "$tree/.git" || ! -f "$tree/Makefile" ]] ||
       ! revision="$(git -C "$tree" rev-parse --verify HEAD)" ||
       [[ "$revision" != "$OPENWRT_COMMIT" ]]; then
        printf 'Expected an OpenWrt %s checkout at %s in %s.\n' \
            "$OPENWRT_TAG" "$OPENWRT_COMMIT" "$tree" >&2
        return 1
    fi
}

ensure_openwrt_checkout() {
    local tree="$1"
    if [[ ! -e "$tree" ]]; then
        mkdir -p "$(dirname "$tree")"
        git clone --depth 1 --branch "$OPENWRT_TAG" "$OPENWRT_REPOSITORY" "$tree"
    fi
    check_openwrt_revision "$tree"
}

# Use the same Git URLs and pins as a normal build. Only this subshell sees the mirror.
prepare_local_openwrt() (
    local mirror="$1" work="$2" tree="$2/openwrt" type name spec
    export GIT_ALLOW_PROTOCOL=file GIT_CONFIG_GLOBAL="$work/local.gitconfig"
    git config --file "$GIT_CONFIG_GLOBAL" "url.file://$mirror.insteadOf" "$OPENWRT_REPOSITORY"
    ensure_openwrt_checkout "$tree"
    while read -r type name spec; do
        [[ "$type" == src-git && "$spec" == *^* ]] || continue
        git config --file "$GIT_CONFIG_GLOBAL" "url.file://$mirror/feeds/$name.insteadOf" "${spec%^*}"
    done < "$tree/feeds.conf.default"
    "$(dirname "${BASH_SOURCE[0]}")/../tools/prepare-feeds.sh" "$tree" 1 1
)
