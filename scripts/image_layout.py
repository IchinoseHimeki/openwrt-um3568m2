#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Shared, file-only X4s disk geometry and range operations."""
import hashlib
import stat
import struct

MIB = 1024 * 1024
BOOT_LIMIT = 30 * MIB
P2_SIZE_OFFSET = 446 + 16 + 12


def regular(path):
    if not stat.S_ISREG(path.stat().st_mode) or path.is_symlink():
        raise ValueError('requires an ordinary, non-symlink file: ' + str(path))


def mbr_partitions(mbr):
    """Validate the partition slots shared by full images and boot-only templates."""
    if len(mbr) != 512 or mbr[510:512] != b'\x55\xaa':
        raise ValueError('base image has no MBR signature')
    if not any(mbr[440:444]):
        raise ValueError('empty MBR disk identifier')
    # Slot numbers determine PARTUUID suffixes. Never compact a sparse table.
    if any(mbr[478:510]):
        raise ValueError('expected empty MBR slots 3 and 4')
    entries = []
    for index in range(2):
        record = mbr[446 + index * 16:462 + index * 16]
        if record[4] != 0x83:
            raise ValueError('expected Linux partitions in MBR slots 1 and 2')
        start, size = struct.unpack_from('<II', record, 8)
        entries.append({'start': start, 'size': size, 'type': record[4]})
    p1, p2 = entries
    if (p1['start'], p1['size'], p2['start']) != (65536, 65536, 196608):
        raise ValueError('unknown vendor partition geometry')
    if not p2['size'] or p2['size'] % 8:
        raise ValueError('invalid root partition geometry')
    return entries


def layout(path):
    regular(path)
    with path.open('rb') as stream:
        entries = mbr_partitions(stream.read(512))
    p2 = entries[1]
    if (p2['start'] + p2['size']) * 512 > path.stat().st_size:
        raise ValueError('invalid root partition geometry')
    return entries


def transfer(src, dst, count):
    while count:
        data = src.read(min(count, 4 * 1024**2))
        if not data:
            raise ValueError('unexpected end of image')
        dst.write(data)
        count -= len(data)


def range_hash(path, start, count):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        stream.seek(start)
        while count:
            data = stream.read(min(count, 4 * 1024**2))
            if not data:
                raise ValueError('truncated image')
            result.update(data)
            count -= len(data)
    return result.hexdigest()
