#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Extract the existing boot layout; remove only the replaceable kernel and DTB."""
import argparse
import gzip
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from image_layout import layout, transfer
from build_artifacts import digest, root_cat, run
from normalize_ext4 import normalize

MIB = 1024 * 1024
VENDOR_ZIP_SHA256 = '33a5e4ad1e01bf58f1a42534859ad4cf195878320198eeb428ee26b66027fa79'
VENDOR_MEMBER = ('RKDevTool_Release_v2.86/rom/'
                 'openwrt-rockchip-armv8-umi_um3568m2-ext4-sysupgrade.img(7)')


def extract_vendor_zip(archive, output):
    if digest(archive) != VENDOR_ZIP_SHA256:
        raise ValueError('RKDevTool v2.86 ZIP SHA256 mismatch')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as td:
        image = Path(td) / Path(VENDOR_MEMBER).name
        # The vendor uses Deflate64. Stream only the board image, preserving the ZIP.
        with image.open('xb') as dest:
            subprocess.run(['unzip', '-p', archive.resolve(), VENDOR_MEMBER],
                           stdout=dest, check=True)
        extract(image, output, with_dts=True)


def extract(source, output, *, with_dts=False):
    if output.exists():
        raise ValueError('output directory already exists')
    layout(source)
    with tempfile.TemporaryDirectory(prefix='umi-boot-extract-') as td:
        temp = Path(td)
        partition = temp / 'boot.ext4'
        raw = temp / 'boot.raw'
        with source.open('rb') as src, raw.open('wb') as dst:
            src.seek(32 * MIB)
            transfer(src, dst, 32 * MIB)
        normalize(raw, partition)
        boot_script = root_cat(partition, '/boot.scr')
        if with_dts:
            dtb = temp / 'rockchip.dtb'
            dtb.write_bytes(root_cat(partition, '/rockchip.dtb'))
            dts = run('dtc', '-qq', '-I', 'dtb', '-O', 'dts', dtb)
        with partition.open('rb') as stream:
            stream.seek(1024 + 24)
            block_size = 1024 << struct.unpack('<I', stream.read(4))[0]
        for name in ('kernel.img', 'rockchip.dtb'):
            result = run('debugfs', '-R', 'blocks /' + name, partition).decode()
            if not re.fullmatch(r'[0-9\s]+', result):
                raise ValueError('unexpected debugfs block list')
            blocks = [int(n) for n in result.split()]
            run('debugfs', '-w', '-R', 'rm /' + name, partition)
            # Erase freed payload blocks so the template does not retain an old kernel.
            with partition.open('r+b') as stream:
                for block in blocks:
                    if not 0 < block < 32 * MIB // block_size:
                        raise ValueError('invalid payload block')
                    stream.seek(block * block_size)
                    stream.write(bytes(block_size))
        run('e2fsck', '-fn', partition)
        if root_cat(partition, '/boot.scr') != boot_script:
            raise ValueError('boot script changed')
        template = temp / 'boot-template.bin'
        with source.open('rb') as src, template.open('wb') as dst:
            transfer(src, dst, 96 * MIB)
        with template.open('r+b') as dst, partition.open('rb') as src:
            dst.seek(32 * MIB)
            transfer(src, dst, 32 * MIB)
        output.mkdir(parents=True)
        packed = output / 'boot-template.bin.gz'
        with packed.open('xb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as dst:
            with template.open('rb') as src:
                transfer(src, dst, 96 * MIB)
        (output / 'boot.scr').write_bytes(boot_script)
        record = {'source_image': source.name, 'source_sha256': digest(source),
                  'description': 'Boot layout with kernel and DTB removed from p1',
                  'expanded_size': 96 * MIB, 'expanded_sha256': digest(template),
                  'files': {'boot-template.bin.gz': digest(packed),
                            'boot.scr': digest(output / 'boot.scr')}}
        if with_dts:
            dts_path = output / 'rk3568-umi-um3568m2.dts'
            dts_path.write_bytes(dts)
            record['source_dtb_sha256'] = digest(dtb)
            record['files'][dts_path.name] = digest(dts_path)
        (output / 'manifest.json').write_text(json.dumps(record, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--image', type=Path)
    source.add_argument('--vendor-zip', type=Path, help='Import the original RKDevTool v2.86 ZIP including DTS')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--with-dts', action='store_true', help='Also export the device tree as DTS')
    args = parser.parse_args()
    try:
        if args.vendor_zip:
            extract_vendor_zip(args.vendor_zip, args.output)
        else:
            extract(args.image, args.output, with_dts=args.with_dts)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f'ERROR: {error}') from None
    print(f'Board files: {args.output}')
