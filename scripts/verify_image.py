#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Check the disk and optional assembly record without mounts."""
import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from build_artifacts import digest, root_cat, run
from image_layout import BOOT_LIMIT, layout, regular, transfer
from verify_rootfs import verify_rootfs


def verify_boot(kernel, dtb):
    if kernel.stat().st_size + dtb.stat().st_size > BOOT_LIMIT:
        raise ValueError('boot partition capacity exceeded')
    with kernel.open('rb') as stream:
        if stream.read(64)[56:60] != b'ARM\x64':
            raise ValueError('expected a raw ARM64 kernel')
    if run('fdtget', '-t', 's', dtb, '/', 'compatible').decode().split() != ['umi,um3568m2', 'rockchip,rk3568']:
        raise ValueError('unexpected board DTB')


def verify_image(image):
    entries = layout(image)
    if image.stat().st_size != (entries[1]['start'] + entries[1]['size']) * 512:
        raise ValueError('unexpected data beyond root partition')
    record = image.with_name(image.name + '.json')
    with tempfile.TemporaryDirectory(prefix='umi-verify-') as td:
        work = Path(td)
        boot, root = work / 'boot.ext4', work / 'root.ext4'
        with image.open('rb') as stream:
            for part, target in zip(entries, (boot, root)):
                stream.seek(part['start'] * 512)
                with target.open('xb') as dest:
                    transfer(stream, dest, part['size'] * 512)
                run('e2fsck', '-fn', target)
        script = root_cat(boot, '/boot.scr')
        kernel, dtb = work / 'kernel.img', work / 'rockchip.dtb'
        for file in (kernel, dtb):
            file.write_bytes(root_cat(boot, '/' + file.name))
        verify_boot(kernel, dtb)
        verify_rootfs(root)
        if record.exists() or record.is_symlink():
            regular(record)
            data = json.loads(record.read_text())
            if (data['image_sha256'] != digest(image) or
                    data['inputs'] != {p.name: digest(p) for p in (kernel, dtb, root)} or
                    data['boot_template']['files']['boot.scr'] != hashlib.sha256(script).hexdigest()):
                raise ValueError('assembly record mismatch')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    try:
        verify_image(parser.parse_args().image)
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit(f'FAIL: {error}') from None
    print('PASS: disk layout, boot files, ext4 filesystems and board mapping')
