#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Create a hash-pinned first-migration installer without executing it."""
import hashlib
import sys
import tarfile
import io
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


def build(tree, out):
    platform = (tree / 'target/linux/rockchip/armv8/base-files/lib/upgrade/platform.sh').read_text()
    marker = '# BEGIN UMI SYSUPGRADE V1'
    if marker not in platform:
        raise ValueError('experimental dispatcher not installed in source tree')
    original = platform[:platform.index(marker)].rstrip().replace('rockchip_platform_', 'platform_') + '\n'
    engine = (PROJECT / 'openwrt-overlay/package/umi-sysupgrade/files/umi-sysupgrade').read_bytes()
    script = (PROJECT / 'board/fragments/sysupgrade-bootstrap.sh').read_text()
    for token, data in [('ORIGINAL', original.encode()), ('PATCHED', platform.encode()), ('ENGINE', engine)]:
        script = script.replace('@' + token + '@', hashlib.sha256(data).hexdigest())
    out.mkdir(parents=True, exist_ok=True)
    path = out / 'umi-sysupgrade-bootstrap-EXPERIMENTAL.tar.gz'
    with tarfile.open(path, 'w:gz') as tar:
        for name, data, mode in [('install.sh', script.encode(), 0o755),
                                 ('platform.sh', platform.encode(), 0o644),
                                 ('umi-sysupgrade', engine, 0o755)]:
            info = tarfile.TarInfo(name); info.size = len(data); info.mode = mode
            tar.addfile(info, io.BytesIO(data))
    path.with_suffix('.gz.sha256').write_text(hashlib.sha256(path.read_bytes()).hexdigest() + '  ' + path.name + '\n')
    print('Sysupgrade migration kit:', path)


if __name__ == '__main__':
    build(Path(sys.argv[1]), Path(sys.argv[2]))
