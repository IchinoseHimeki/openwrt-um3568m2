#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Assemble a recovery image from a verified board image using regular files."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from build_artifacts import digest, root_cat, root_executable, run
from verify_image import verify_boot
from verify_rootfs import verify_rootfs
from image_layout import layout, range_hash, regular, transfer


def unchanged_ranges(base, output, partitions):
    if base.stat().st_size != output.stat().st_size:
        raise ValueError('whole image size changed')
    cursor = 0
    records = []
    for part in partitions + [{'start': base.stat().st_size // 512, 'size': 0}]:
        end = part['start'] * 512
        if end > cursor:
            old = range_hash(base, cursor, end - cursor)
            if range_hash(output, cursor, end - cursor) != old:
                raise ValueError('bytes outside p1/p2 changed')
            records.append({'start_bytes': cursor, 'length_bytes': end - cursor, 'sha256': old})
        cursor = (part['start'] + part['size']) * 512
    return records


def assemble(base, artifacts, output, expected_base):
    regular(base)
    base, output = base.resolve(), output.absolute()
    if any(path.exists() or path.is_symlink() for path in (
            output, output.with_name(output.name + '.manifest.json'), output.with_name(output.name + '.sha256'))):
        raise ValueError('refusing to overwrite an existing image')
    if digest(base) != expected_base:
        raise ValueError('base image SHA256 mismatch')
    partitions = layout(base)
    manifest = json.loads(artifacts.read_text())
    sources = {}
    for key in ('root_ext4', 'kernel_image', 'dtb'):
        item = manifest['artifacts'][key]
        path = Path(item['path'])
        regular(path)
        if digest(path) != item['sha256']:
            raise ValueError('verified build artifact changed: ' + key)
        sources[key] = path
    root, kernel, dtb = (sources[k] for k in ('root_ext4', 'kernel_image', 'dtb'))
    verify_boot(kernel, dtb)
    if root.stat().st_size > partitions[1]['size'] * 512:
        raise ValueError('rootfs exceeds the base image root partition')
    run('e2fsck', '-fn', root)
    verify_rootfs(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    logs = output.with_name(output.name + '.logs')
    logs.mkdir()
    def fsck(label, path, flags, accepted=(0,)):
        result = subprocess.run(['e2fsck', flags, str(path)], capture_output=True)
        (logs / (label + '.log')).write_bytes(result.stdout + result.stderr)
        if result.returncode not in accepted:
            raise ValueError(label + ' failed; inspect logs')
    with tempfile.TemporaryDirectory(prefix='.recovery-', dir=output.parent) as td:
        temp = Path(td)
        p1, p2, image = (temp / n for n in ('p1.ext4', 'p2.ext4', 'image.img'))
        subprocess.run(['cp', '--reflink=auto', '--sparse=always', '--', base, image], check=True)
        with base.open('rb') as src, p1.open('wb') as dst:
            src.seek(partitions[0]['start'] * 512)
            transfer(src, dst, partitions[0]['size'] * 512)
        fsck('p1-before', p1, '-fn')
        boot = root_cat(p1, '/boot.scr')
        old_dtb = root_cat(p1, '/rockchip.dtb')
        if old_dtb != dtb.read_bytes():
            raise ValueError('recovery DTB must match the base image DTB byte-for-byte')
        # No tar/repacking of rootfs files: preserve the built ext4 inode metadata.
        subprocess.run(['cp', '--reflink=auto', '--sparse=always', '--', root, p2], check=True)
        with p2.open('r+b') as stream:
            stream.truncate(partitions[1]['size'] * 512)
        result = subprocess.run(['resize2fs', str(p2), str(partitions[1]['size'] // 8)], capture_output=True)
        (logs / 'resize-p2.log').write_bytes(result.stdout + result.stderr)
        if result.returncode:
            raise ValueError('offline p2 expansion failed')
        fsck('p2-after-resize', p2, '-fp', (0, 1))
        fsck('p2-final', p2, '-fn')
        init = root_executable(root, '/sbin/init')
        if init != root_executable(p2, '/sbin/init'):
            raise ValueError('rootfs init changed during resize')
        required = [init, '/lib/netifd/ppp-up', '/lib/apk/db/installed', '/etc/board.d/02_network']
        if b'P:umi-sysupgrade' in root_cat(root, '/lib/apk/db/installed').splitlines():
            required.append('/usr/libexec/umi-sysupgrade')
        for name in required:
            if root_cat(root, name) != root_cat(p2, name):
                raise ValueError('rootfs file changed during resize: ' + name)
        # debugfs writes only the new kernel; DTB, boot.scr and every other p1 file remain.
        kernel_copy = temp / 'new-kernel.Image'
        shutil.copyfile(kernel, kernel_copy)
        for command in ('rm /kernel.img', f'write "{kernel_copy}" /kernel.img',
                        'set_inode_field /kernel.img mode 0100644',
                        'set_inode_field /kernel.img uid 0', 'set_inode_field /kernel.img gid 0'):
            run('debugfs', '-w', '-R', command, p1)
        if root_cat(p1, '/kernel.img') != kernel.read_bytes() or root_cat(p1, '/rockchip.dtb') != old_dtb or root_cat(p1, '/boot.scr') != boot:
            raise ValueError('boot partition content readback mismatch')
        fsck('p1-final', p1, '-fn')
        partition_records = []
        with image.open('r+b') as dst:
            for part, source in zip(partitions, (p1, p2)):
                dst.seek(part['start'] * 512)
                with source.open('rb') as src:
                    transfer(src, dst, part['size'] * 512)
                partition_records.append({**part, 'sha256': digest(source)})
            dst.flush()
            os.fsync(dst.fileno())
        for part in partition_records:
            if range_hash(image, part['start'] * 512, part['size'] * 512) != part['sha256']:
                raise ValueError('assembled partition readback mismatch')
        outside = unchanged_ranges(base, image, partitions)
        if layout(image) != partitions:
            raise ValueError('MBR layout changed')
        final = {'schema': 1, 'kind': 'full-recovery-image', 'hardware_validated': False,
                 'base_image': str(base), 'base_sha256': expected_base,
                 'output': str(output), 'output_bytes': image.stat().st_size, 'output_sha256': digest(image),
                 'kernel_abi': manifest['kernel_abi'], 'kernel_release': manifest['kernel_release'],
                 'kernel_sha256': digest(kernel), 'dtb_sha256': digest(dtb),
                 'boot_script_sha256': hashlib.sha256(boot).hexdigest(),
                 'partitions': partition_records, 'unchanged_outside_partitions': outside,
                 'rootfs_before_resize_sha256': digest(root),
                 'method': 'base image copy, debugfs kernel replacement, ext4 resize'}
        os.replace(image, output)
    output.with_name(output.name + '.manifest.json').write_text(json.dumps(final, indent=2) + '\n')
    output.with_name(output.name + '.sha256').write_text(final['output_sha256'] + '  ' + output.name + '\n')
    print('Recovery image:', output)
    return final


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base-image', type=Path, required=True)
    p.add_argument('--base-sha256', required=True)
    p.add_argument('--artifacts', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    try:
        assemble(a.base_image, a.artifacts, a.output, a.base_sha256)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit('ERROR: ' + str(error))
