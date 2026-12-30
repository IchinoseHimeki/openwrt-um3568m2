#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Inspect ext4 rootfs metadata with read-only debugfs, without sudo/loop mounts."""
import re
import sys
from pathlib import Path
from build_artifacts import root_cat, root_executable, run, verify_network_mapping


def verify_rootfs(root):
    ppp = run('debugfs', '-R', 'stat /lib/netifd/ppp-up', root).decode()
    if not re.search(r'User:\s+0\s+Group:\s+0\b', ppp):
        raise ValueError('ppp-up missing or not root:root')
    root_cat(root, '/lib/netifd/ppp-up')
    init = root_executable(root, '/sbin/init')
    if init not in ('/sbin/init', '/sbin/procd'):
        raise ValueError('unexpected init target')
    verify_network_mapping(root_cat(root, '/etc/board.d/02_network'))


if __name__ == '__main__':
    try:
        verify_rootfs(Path(sys.argv[1]))
    except ValueError as error:
        raise SystemExit(f'FAIL: {error}') from None
    print('PASS: root.ext4 metadata and board mapping (no mounts)')
