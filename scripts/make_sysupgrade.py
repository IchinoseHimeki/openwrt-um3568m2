#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Build a UMI sysupgrade archive with fwtool metadata."""
import argparse
import gzip
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import tarfile
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ENGINE = PROJECT / 'openwrt-overlay/package/umi-sysupgrade/files/umi-sysupgrade'


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def root_info(path):
    with path.open('rb') as f:
        f.seek(1024)
        sb = f.read(1024)
    if len(sb) != 1024 or sb[56:58] != b'\x53\xef':
        raise ValueError('rootfs must be ext4')
    blocks, free, logsize = (struct.unpack_from('<I', sb, n)[0] for n in (4, 12, 24))
    if logsize != 2 or blocks * 4096 != path.stat().st_size:
        raise ValueError('rootfs must be an exact 4 KiB-block filesystem image')
    if path.stat().st_size > 4 * 1024**3 or free * 4096 < 128 * 1024**2:
        raise ValueError('rootfs must be <=4 GiB with >=128 MiB free for config restoration')
    return path.stat().st_size, free * 4096


def debugfs_cat(root, name):
    return subprocess.run(['debugfs', '-R', f'cat {name}', str(root)], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def debugfs_stat(root, name):
    return subprocess.run(['debugfs', '-R', f'stat {name}', str(root)], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          env={**os.environ, 'LC_ALL': 'C'}).stdout


def check_root_executable(root, name):
    info = debugfs_stat(root, name)
    if name == '/sbin/init' and 'Type: symlink' in info:
        if not re.search(r'^Fast link dest: "(?:/sbin/)?procd"$', info, re.M):
            raise ValueError('unsupported /sbin/init symlink')
        name = '/sbin/procd'
        info = debugfs_stat(root, name)
    mode = re.search(r'Mode:\s+([0-7]{3,5})', info)
    if ('Type: regular' not in info or not mode or not int(mode[1], 8) & 0o111
            or not re.search(r'\sSize:\s*[1-9][0-9]*', info)):
        raise ValueError('missing, empty or non-executable rootfs program: ' + name)


def pack_sparse_compatible(source, destination):
    # Match the board's bounded GNU dd staging. Count nonzero 4 KiB blocks
    # without relying on the host filesystem's physical allocation.
    used = 0
    empty = bytes(4096)
    with source.open('rb') as src:
        while chunk := src.read(16 * 1024**2):
            if used + len(chunk) > 768 * 1024**2:
                raise ValueError('rootfs exceeds sparse staging budget')
            if chunk.count(0) != len(chunk):
                used += sum(chunk[i:i+4096] != empty for i in range(0, len(chunk), 4096)) * 4096
            destination.write(chunk)


def make_bundle(args):
    args.output = args.output.resolve()
    if args.output.exists():
        raise ValueError('output already exists; choose a new path')
    for path in (args.kernel, args.dtb, args.root_ext4, args.boot_script):
        if not path.is_file():
            raise ValueError(f'missing input: {path}')
    with args.kernel.open('rb') as f:
        header = f.read(64)
    if header[56:60] != b'ARM\x64' or args.kernel.stat().st_size > 30 * 1024**2:
        raise ValueError('kernel must be raw ARM64 Image <=30 MiB')
    dtb = args.dtb.read_bytes()
    if dtb[:4] != b'\xd0\x0d\xfe\xed' or b'umi,um3568m2\x00' not in dtb or len(dtb) > 2 * 1024**2:
        raise ValueError('DTB must identify umi,um3568m2')
    if subprocess.check_output(['fdtget', '-t', 's', args.dtb, '/', 'compatible']).split() != [
            b'umi,um3568m2', b'rockchip,rk3568']:
        raise ValueError('unexpected DTB root compatible')
    if args.kernel.stat().st_size + len(dtb) > 30 * 1024**2:
        raise ValueError('kernel plus DTB exceeds p1 safety budget')
    boot = args.boot_script.read_bytes()
    if len(boot) < 64 or boot[:4] != b'\x27\x05\x19\x56' or boot[30] != 6:
        raise ValueError('boot script must be a legacy U-Boot script image')
    size, free = root_info(args.root_ext4)
    subprocess.run(['e2fsck', '-fn', args.root_ext4], check=True, capture_output=True)
    check_root_executable(args.root_ext4, '/sbin/init')
    check_root_executable(args.root_ext4, '/usr/libexec/umi-sysupgrade')
    if debugfs_cat(args.root_ext4, '/usr/libexec/umi-sysupgrade') != ENGINE.read_bytes():
        raise ValueError('rootfs does not contain this exact updater; rebuild base-files/package')
    platform = debugfs_cat(args.root_ext4, '/lib/upgrade/platform.sh')
    if b'# BEGIN UMI SYSUPGRADE V1' not in platform:
        raise ValueError('rootfs has no experimental platform dispatcher')
    if b'# UMI backup lives on p2' not in debugfs_cat(args.root_ext4, '/lib/preinit/79_move_config'):
        raise ValueError('rootfs can still import stale backups from p1')
    # Lock is intentionally absent from distributed images; local opt-in is required.
    for name in ['/etc/umi-sysupgrade-experimental', '/etc/umi-expand-emmc.pending', '/etc/uci-defaults/99-umi-final']:
        if debugfs_stat(args.root_ext4, name):
            raise ValueError('refusing to distribute image with local control state: ' + name)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.umi-build-', dir=args.output.parent) as td:
        temp = Path(td)
        rootgz = temp / 'root.ext4.gz'
        with rootgz.open('wb') as dst:
            with gzip.GzipFile(filename='', mode='wb', fileobj=dst, mtime=0, compresslevel=6) as zipped:
                pack_sparse_compatible(args.root_ext4, zipped)
        if rootgz.stat().st_size > 512 * 1024**2:
            raise ValueError('compressed rootfs exceeds the 512 MiB RAM budget')
        control = {
            'format': 'umi-vendor-sysupgrade-1', 'board': 'umi,um3568m2',
            'boot_sha256': digest(args.boot_script), 'kernel_sha256': digest(args.kernel),
            'dtb_sha256': digest(args.dtb), 'root_gz_sha256': digest(rootgz),
            'root_sha256': digest(args.root_ext4), 'root_bytes': size, 'root_free_bytes': free,
        }
        payload = ''.join(f'{k}={v}\n' for k, v in control.items()).encode()
        archive = temp / 'sysupgrade.tar'
        with tarfile.open(archive, 'w', format=tarfile.USTAR_FORMAT) as tar:
            info = tarfile.TarInfo('CONTROL'); info.size = len(payload); info.mode = 0o644
            tar.addfile(info, io.BytesIO(payload))
            for name, path in [('kernel', args.kernel), ('dtb', args.dtb), ('root.ext4.gz', rootgz)]:
                info = tarfile.TarInfo(name); info.size = path.stat().st_size; info.mode = 0o644
                with path.open('rb') as src:
                    tar.addfile(info, src)
        metadata = temp / 'metadata.json'
        metadata.write_text(json.dumps({
            'metadata_version': '1.1', 'compat_version': '2.0',
            'supported_devices': [], 'new_supported_devices': ['umi,um3568m2'],
            'compat_message': 'Install the UMI vendor-layout updater before upgrading.',
            'version': {'dist': 'OpenWrt', 'version': '25.12.5', 'target': 'rockchip/armv8',
                        'board': 'umi_um3568m2'},
        }) + '\n')
        subprocess.run([str(args.fwtool), '-I', str(metadata), str(archive)], check=True)
        verify = temp / 'verify.json'
        subprocess.run([str(args.fwtool), '-i', str(verify), str(archive)], check=True)
        if json.loads(verify.read_text()) != json.loads(metadata.read_text()):
            raise ValueError('fwtool metadata roundtrip failed')
        os.replace(archive, args.output)
    args.output.with_suffix(args.output.suffix + '.sha256').write_text(f'{digest(args.output)}  {args.output.name}\n')
    print(f'Sysupgrade archive: {args.output}')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('kernel', 'dtb', 'root-ext4', 'boot-script', 'fwtool', 'output'):
        p.add_argument('--' + name, required=True, type=Path)
    try:
        make_bundle(p.parse_args())
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f'ERROR: {error}')
