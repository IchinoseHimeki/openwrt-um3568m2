#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
while IFS= read -r -d '' f; do bash -n "$f"; done < <(find "$PROJECT/tools" "$PROJECT/scripts" "$PROJECT/tests" "$PROJECT/board" "$PROJECT/openwrt-overlay" -type f -name '*.sh' -print0)
bash -n "$PROJECT/build.sh"
bash -n "$PROJECT/firmware.sh"
bash -n "$PROJECT/openwrt-overlay/package/umi-sysupgrade/files/umi-sysupgrade"
while IFS= read -r -d '' f; do python3 -m py_compile "$f"; done < <(find "$PROJECT/scripts" "$PROJECT/tests" -type f -name '*.py' -print0)
grep -Fq "eth2 'platform/3c0400000.pcie" "$PROJECT/board/fragments/02_network.fragment"
grep -Fq "eth3 'platform/3c0800000.pcie" "$PROJECT/board/fragments/02_network.fragment"
grep -Fq 'IMAGES :=' "$PROJECT/board/fragments/armv8.mk.fragment"
for executable in etc/init.d/umi-expand-emmc usr/sbin/umi-expand-emmc; do
    sh -n "$PROJECT/openwrt-overlay/package/umi-um3568m2-utils/files/$executable"
done
sh -n "$PROJECT/board/fragments/sysupgrade-dispatch.sh"
sh -n "$PROJECT/board/fragments/sysupgrade-bootstrap.sh"
echo "PASS: project static checks"
