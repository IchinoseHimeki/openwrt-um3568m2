#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Copy and narrowly normalize make_ext4fs bitmap padding; never touch the input."""
import json
import os
import re
import stat
import struct
import subprocess
from pathlib import Path
from build_artifacts import digest


def check_changes(source, target):
    """Allow only padding and e2fsck bookkeeping for the known 4K/32-byte layout."""
    if source.stat().st_size != target.stat().st_size:
        raise ValueError('normalization changed image size')
    with source.open('rb') as stream:
        stream.seek(1024)
        sb = stream.read(1024)
    u32 = lambda offset: struct.unpack_from('<I', sb, offset)[0]
    if struct.unpack_from('<H', sb, 56)[0] != 0xef53 or u32(24) != 2:
        raise ValueError('normalization requires a 4096-byte ext4 layout')
    # 64-bit descriptors and metadata_csum need different change accounting.
    if u32(96) & 0x80 or u32(100) & 0x400:
        raise ValueError('unsupported ext4 descriptor/checksum format')
    groups = (u32(4) + u32(32) - 1) // u32(32)
    inodes = u32(40)
    if not 0 < inodes < 32768 or inodes % 8 or groups > 128:
        raise ValueError('unsupported ext4 inode geometry')
    with source.open('rb') as stream:
        stream.seek(4096)
        gdt = stream.read(groups * 32)
    bitmaps = {struct.unpack_from('<I', gdt, i * 32 + 4)[0] for i in range(groups)}
    allowed = set(range(1024 + 48, 1024 + 52)) | set(range(1024 + 64, 1024 + 68))
    allowed.update(range(1024 + 376, 1024 + 384))  # s_kbytes_written
    # bg_itable_unused and descriptor checksum; all allocation counts stay fixed.
    for i in range(groups):
        allowed.update(range(4096 + i * 32 + 28, 4096 + i * 32 + 32))
    changed = []
    with source.open('rb') as a, target.open('rb') as b:
        for block in range(source.stat().st_size // 4096):
            old, new = a.read(4096), b.read(4096)
            if old == new:
                continue
            offsets = [i for i, (x, y) in enumerate(zip(old, new)) if x != y]
            for offset in offsets:
                padding = block in bitmaps and offset >= inodes // 8 and new[offset] == 255
                if not padding and block * 4096 + offset not in allowed:
                    raise ValueError(f'unexpected filesystem change at block {block}, offset {offset}')
            changed.append({'block': block, 'changed_byte_count': len(offsets)})
    return changed


def normalize(source, target):
    if not stat.S_ISREG(source.stat().st_mode) or target.exists():
        raise ValueError('normalization needs a regular input and a new output file')
    env = dict(os.environ, LC_ALL='C')
    logs = {}
    def fsck(label, path, flags):
        result = subprocess.run(['e2fsck', flags, str(path)], capture_output=True, text=True, env=env)
        detail = result.stdout + result.stderr
        target.with_name(target.name + '.' + label + '.log').write_text(detail)
        logs[label] = result.returncode
        return result.returncode, detail
    before = digest(source)
    code, detail = fsck('original-check', source, '-fn')
    if code != 0:
        # Refuse other diagnostics, including other repairs, even with exit code 4.
        lines = [line.strip() for line in detail.splitlines() if line.strip()]
        patterns = (r'Pass [1-5]: .*', r'e2fsck [0-9].*',
                    r'Padding at end of inode bitmap is not set\. Fix\? no',
                    r'.*: \*+ WARNING: Filesystem still has errors \*+',
                    r'.*: \d+/\d+ files .*\d+/\d+ blocks')
        if code != 4 or 'Padding at end of inode bitmap is not set. Fix? no' not in lines or any(
                not any(re.fullmatch(pattern, line) for pattern in patterns) for line in lines):
            raise ValueError('root.ext4 check failed:\n' + detail.strip())
    subprocess.run(['cp', '--reflink=auto', '--sparse=always', '--', str(source), str(target)], check=True)
    if code:
        fixed, detail = fsck('repair', target, '-fp')
        if fixed != 1:
            raise ValueError('root.ext4 padding repair failed:\n' + detail.strip())
    final, detail = fsck('final-check', target, '-fn')
    if final != 0:
        raise ValueError('normalized root.ext4 check failed:\n' + detail.strip())
    changed = check_changes(source, target) if code else []
    if not code and digest(target) != before:
        raise ValueError('clean filesystem copy differs from source')
    if digest(source) != before:
        raise ValueError('source rootfs changed during normalization')
    report = {'original_path': str(source), 'original_sha256': before,
              'normalized_path': str(target), 'normalized_sha256': digest(target),
              'original_unchanged': True, 'checks': logs, 'changed_blocks': changed,
              'scope': 'Only inode bitmap padding, superblock write/check times and write counter, group unused-inode hints and checksums may change; file data and inode tables unchanged.'}
    target.with_name(target.name + '.normalization.json').write_text(json.dumps(report, indent=2) + '\n')
    return report
