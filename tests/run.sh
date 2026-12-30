#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "${UMI_STRICT_TESTS:-0}" == 1 ]]; then
    for tool in fwtool debugfs e2fsck mke2fs resize2fs sfdisk dtc fdtget busybox; do
        command -v "$tool" >/dev/null || { echo "Missing test tool: $tool" >&2; exit 1; }
    done
fi
python3 -m unittest discover -s "$ROOT/tests" -p 'test_*.py'
"$ROOT/tools/check-project.sh"
