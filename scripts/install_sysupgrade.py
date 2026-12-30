#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Install experimental board-specific dispatch into a source tree, idempotently."""
import argparse
import re
import shutil
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


def patch_platform(text):
    marker = '# BEGIN UMI SYSUPGRADE V1'
    if marker in text:
        text = text[:text.index(marker)].rstrip() + '\n'
        text = text.replace('rockchip_platform_', 'platform_')
    for name in ['check_image', 'do_upgrade', 'copy_config']:
        pattern = rf'(?m)^platform_{name}\(\)\s*\{{'
        if len(re.findall(pattern, text)) != 1:
            raise ValueError(f'Unexpected Rockchip platform script: {name}')
        text = re.sub(pattern, f'rockchip_platform_{name}() {{', text)
    text = re.sub(r'(?m)^platform_pre_upgrade\(\)\s*\{', 'rockchip_platform_pre_upgrade() {', text)
    return text.rstrip() + '\n\n' + (PROJECT / 'board/fragments/sysupgrade-dispatch.sh').read_text()


def install(tree):
    base = tree / 'target/linux/rockchip/armv8/base-files'
    platform = base / 'lib/upgrade/platform.sh'
    updated = patch_platform(platform.read_text())
    target = tree / 'package/umi-sysupgrade'
    shutil.copytree(PROJECT / 'openwrt-overlay/package/umi-sysupgrade', target, dirs_exist_ok=True)
    platform.write_text(updated)
    move = base / 'lib/preinit/79_move_config'
    move_text = move.read_text()
    guard = '''
    # UMI backup lives on p2, never import a stale backup from p1.
    [ "$(cat /tmp/sysinfo/board_name)" = "umi,um3568m2" ] && return 0
'''
    if '# UMI backup lives on p2' not in move_text:
        if move_text.count('move_config() {') != 1:
            raise ValueError('unexpected Rockchip move_config hook')
        move.write_text(move_text.replace('move_config() {', 'move_config() {' + guard))
    # A stock old system at compat 1.0 rejects our compat 2.0 tar before flashing.
    defaults = base / 'etc/uci-defaults/99-umi-sysupgrade'
    defaults.parent.mkdir(parents=True, exist_ok=True)
    defaults.write_text('''#!/bin/sh
[ "$(cat /tmp/sysinfo/board_name)" = "umi,um3568m2" ] || exit 0
uci set system.@system[0].compat_version='2.0'
uci commit system
exit 0
''')
    defaults.chmod(0o755)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('tree', type=Path)
    install(p.parse_args().tree)
