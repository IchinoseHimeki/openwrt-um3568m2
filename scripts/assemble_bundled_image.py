#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Assemble a disk image using an imported boot layout and a new rootfs."""
import argparse
import gzip
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from image_layout import MIB, P2_SIZE_OFFSET, layout, mbr_partitions, regular, transfer, range_hash
from verify_rootfs import verify_rootfs
from verify_image import verify_boot
from build_artifacts import digest, root_cat, run, verify

PROJECT = Path(__file__).resolve().parents[1]


def verify_disk_layout(image, original_mbr, root_size):
    p2 = layout(image)[1]
    if p2['size'] * 512 != root_size or image.stat().st_size != p2['start'] * 512 + root_size:
        raise ValueError('assembled root partition size mismatch')
    expected = bytearray(original_mbr)
    struct.pack_into('<I', expected, P2_SIZE_OFFSET, root_size // 512)
    with image.open('rb') as stream:
        if stream.read(512) != expected:
            raise ValueError('unexpected change to vendor MBR')


def assemble(components, assets, output):
    components = components.resolve()
    sources = {name: components / name for name in ('kernel.img', 'rockchip.dtb', 'root.ext4')}
    manifest = components / 'SHA256SUMS'
    regular(manifest)
    records = manifest.read_text().splitlines()
    if len(records) != len(sources) or set(records) != {digest(path) + '  ' + name for name, path in sources.items()}:
        raise ValueError('component checksums differ from build output')
    assemble_files(sources, assets, output)


def assemble_files(sources, assets, output):
    assets, output = assets.resolve(), output.absolute()
    manifest_output = output.with_name(output.name + '.json')
    checksum_output = output.with_name(output.name + '.sha256')
    if any(path.exists() or path.is_symlink() for path in (output, manifest_output, checksum_output)):
        raise ValueError('refusing to overwrite an existing output')
    for path in sources.values():
        regular(path)
    manifest_path = assets / 'manifest.json'
    if not manifest_path.is_file():
        raise ValueError(f'boot template missing: {assets}; import a board image as described in README.md')
    manifest = json.loads(manifest_path.read_text())
    for name in ('boot-template.bin.gz', 'boot.scr'):
        if digest(assets / name) != manifest['files'][name]:
            raise ValueError('boot template checksum mismatch: ' + name)
    kernel, dtb, root = (sources[n] for n in ('kernel.img', 'rockchip.dtb', 'root.ext4'))
    verify_boot(kernel, dtb)
    size = root.stat().st_size
    if size == 0 or size % 4096 or size // 512 + 196608 > 0xffffffff:
        raise ValueError('invalid rootfs size')
    run('e2fsck', '-fn', root)
    verify_rootfs(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.bundled-image-', dir=output.parent) as td:
        temp = Path(td)
        image, p1 = temp / 'disk.img', temp / 'boot.ext4'
        with gzip.open(assets / 'boot-template.bin.gz', 'rb') as src, image.open('xb') as dst:
            transfer(src, dst, 96 * MIB)
            if src.read(1):
                raise ValueError('boot template larger than expected')
        if manifest['expanded_size'] != 96 * MIB or digest(image) != manifest['expanded_sha256']:
            raise ValueError('expanded boot template checksum mismatch')
        with image.open('rb') as src, p1.open('xb') as dst:
            original_mbr = src.read(512)
            mbr_partitions(original_mbr)
            src.seek(32 * MIB)
            transfer(src, dst, 32 * MIB)
        run('e2fsck', '-fn', p1)
        input_hashes = {}
        for name in ('kernel.img', 'rockchip.dtb'):
            local = temp / name
            shutil.copyfile(sources[name], local)
            for cmd in (f'write "{local}" /{name}', f'set_inode_field /{name} mode 0100644',
                        f'set_inode_field /{name} uid 0', f'set_inode_field /{name} gid 0'):
                run('debugfs', '-w', '-R', cmd, p1)
            if root_cat(p1, '/' + name) != local.read_bytes():
                raise ValueError('boot file writeback failed: ' + name)
            input_hashes[name] = digest(local)
        if root_cat(p1, '/boot.scr') != (assets / 'boot.scr').read_bytes():
            raise ValueError('boot script changed')
        run('e2fsck', '-fn', p1)
        # Only p2's size field changes; MBR identity, SPL, U-Boot and gaps stay intact.
        prefix_hash = range_hash(image, 512, 32 * MIB - 512)
        gap_hash = range_hash(image, 64 * MIB, 32 * MIB)
        with image.open('r+b') as dst:
            dst.seek(P2_SIZE_OFFSET)
            dst.write(struct.pack('<I', size // 512))
            for offset, path in ((32 * MIB, p1), (96 * MIB, root)):
                dst.seek(offset)
                with path.open('rb') as src:
                    transfer(src, dst, path.stat().st_size)
            dst.flush()
            os.fsync(dst.fileno())
        verify_disk_layout(image, original_mbr, size)
        if range_hash(image, 32 * MIB, 32 * MIB) != digest(p1):
            raise ValueError('boot partition readback mismatch')
        if range_hash(image, 512, 32 * MIB - 512) != prefix_hash or range_hash(image, 64 * MIB, 32 * MIB) != gap_hash:
            raise ValueError('vendor boot region changed')
        input_hashes['root.ext4'] = digest(root)
        if range_hash(image, 96 * MIB, size) != input_hashes['root.ext4']:
            raise ValueError('rootfs writeback mismatch')
        sha = digest(image)
        record = {'image_sha256': sha, 'boot_template': manifest,
                  'inputs': input_hashes,
                  'status': 'host-checked'}
        manifest_file, checksum_file = temp / 'manifest.json', temp / 'disk.sha256'
        manifest_file.write_text(json.dumps(record, indent=2) + '\n')
        checksum_file.write_text(sha + '  ' + output.name + '\n')
        published = []
        try:
            for source, target in ((image, output), (manifest_file, manifest_output),
                                   (checksum_file, checksum_output)):
                os.link(source, target)
                published.append(target)
        except OSError:
            for path in reversed(published):
                path.unlink()
            raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--components', type=Path)
    source.add_argument('--openwrt-tree', type=Path)
    source.add_argument('--seller-image', type=Path)
    parser.add_argument('--kernel', type=Path)
    parser.add_argument('--dtb', type=Path)
    parser.add_argument('--root-ext4', type=Path)
    parser.add_argument('--assets', type=Path, default=PROJECT / 'vendor/local')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.seller_image:
            from extract_boot_template import extract
            if not all([args.kernel, args.dtb, args.root_ext4]):
                parser.error('provide all three components with --seller-image')
            output = args.output.absolute()
            with tempfile.TemporaryDirectory(prefix='umi-import-') as td:
                assets = Path(td) / 'assets'
                extract(args.seller_image, assets)
                assemble_files({'kernel.img': args.kernel, 'rockchip.dtb': args.dtb,
                                'root.ext4': args.root_ext4}, assets, output)
        elif args.openwrt_tree:
            output = args.output.absolute()
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='.openwrt-pack-', dir=output.parent) as td:
                result = verify(args.openwrt_tree.resolve(), Path(td) / 'root.ext4')
                artifacts = result['artifacts']
                sources = {
                    'kernel.img': Path(artifacts['kernel_image']['path']),
                    'rockchip.dtb': Path(artifacts['dtb']['path']),
                    'root.ext4': Path(artifacts['root_ext4']['path']),
                }
                assemble_files(sources, args.assets, output)
        else:
            output = args.output.absolute()
            assemble(args.components, args.assets, output)
        print(f'Image: {output}\nSHA-256: {output}.sha256\nManifest: {output}.json')
    except (ValueError, OSError, subprocess.CalledProcessError, StopIteration) as error:
        raise SystemExit(f'ERROR: {error}') from None
