#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Fail-closed artifact selection and kernel/module checks without mounting."""
import argparse
import fnmatch
import hashlib
import json
import posixpath
import re
import shlex
import subprocess
import tempfile
from pathlib import Path


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(*args):
    result = subprocess.run(list(map(str, args)), capture_output=True)
    if result.returncode:
        detail = (result.stdout + result.stderr).decode(errors='replace')[-2000:]
        raise ValueError(f'{args[0]} failed ({result.returncode}): {detail}')
    return result.stdout


def root_cat(root, name):
    data = run('debugfs', '-R', 'cat ' + name, root)
    if not data:
        raise ValueError('missing or empty rootfs file: ' + name)
    return data


def installed_packages(data):
    packages = {}
    for paragraph in data.decode().split('\n\n'):
        fields = {}
        for line in paragraph.splitlines():
            if len(line) > 2 and line[1] == ':' and line[0] in 'PVACD':
                fields[line[0]] = line[2:]
        if 'P' in fields:
            if fields['P'] in packages:
                raise ValueError('duplicate installed package')
            packages[fields['P']] = fields
    if not packages:
        raise ValueError('empty APK database')
    return packages


def root_link(root, name, info=None):
    if info is None:
        info = run('debugfs', '-R', 'stat ' + name, root).decode()
    if 'Type: symlink' not in info:
        raise ValueError('not a rootfs symlink: ' + name)
    # ext4 stores short links in the inode; debugfs cat cannot read them.
    fast = re.search(r'^Fast link dest: "([^"\n]+)"$', info, re.M)
    return fast[1] if fast else root_cat(root, name).decode().strip()


def root_executable(root, name):
    for _ in range(8):
        info = run('debugfs', '-R', 'stat ' + name, root).decode()
        if 'Type: symlink' in info:
            target = root_link(root, name, info)
            name = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
            continue
        mode = re.search(r'Mode:\s+0?([0-7]+)', info)
        if 'Type: regular' not in info or not mode or not (int(mode[1], 8) & 0o111):
            raise ValueError('missing rootfs runtime executable: ' + name)
        return name
    raise ValueError('rootfs executable symlink loop: ' + name)


def verify_runtime(root, packages):
    required = {'bash', 'tar', 'gzip', 'e2fsprogs', 'resize2fs', 'coreutils-stat', 'coreutils-od', 'coreutils-dd', 'debugfs', 'fdt-utils'}
    if required - packages.keys():
        raise ValueError('missing upgrade runtime packages: ' + ', '.join(sorted(required - packages.keys())))
    for path in ('/bin/bash', '/bin/tar', '/bin/gzip', '/bin/stat', '/usr/bin/od',
                 '/usr/sbin/e2fsck', '/usr/sbin/resize2fs', '/usr/sbin/debugfs', '/usr/bin/fdtget', '/bin/dd', '/usr/libexec/umi-sysupgrade'):
        resolved = root_executable(root, path)
        if path in ('/bin/tar', '/bin/stat', '/usr/bin/od', '/bin/dd') and resolved.endswith('/busybox'):
            raise ValueError('upgrade runtime unexpectedly resolves to BusyBox: ' + path)


def verify_network_mapping(data):
    text = data.decode()
    # Parse the single generated branch. Never run code from an image.
    cases = list(re.finditer(r'^[ \t]*umi,um3568m2\)[ \t]*\n(.*?);;', text, re.M | re.S))
    if len(cases) != 1:
        raise ValueError('expected exactly one UMI network case; legacy cases may shadow new mapping')
    branch = cases[0]
    prefix = text[:branch.start()]
    if re.search(r'(?m)^[ \t]*\*\)', prefix) or re.search(r'(?m)^\s*esac\b', prefix):
        raise ValueError('UMI mapping follows the fallback branch')
    for pattern in re.findall(r'(?m)^[ \t]*([a-zA-Z0-9_,.{}*+?|\[\]!:-]+)\)', prefix.replace('\\\n', '')):
        if any(fnmatch.fnmatchcase('umi,um3568m2', part) for part in pattern.split('|')):
            raise ValueError('UMI mapping shadowed by earlier case: ' + pattern)
    if 'rockchip_setup_interfaces()' in text:
        if not re.search(r'(?ms)^rockchip_setup_interfaces\(\)\s*\{\s*local board="\$1"\s*case "\$board" in\b', prefix):
            raise ValueError('UMI branch outside interface setup')
        if re.search(r'(?m)^}', prefix.split('rockchip_setup_interfaces()', 1)[1]):
            raise ValueError('UMI branch outside interface setup')
    commands = [line.strip() for line in branch[1].splitlines()
                if line.strip() and not line.lstrip().startswith('#')]
    if len(commands) != 3:
        raise ValueError('incorrect active UMI network mapping: expected three commands')
    for expected in (
        "ucidef_set_interfaces_lan_wan 'eth0 eth1 eth2' 'eth3'",
        "ucidef_set_network_device_path eth2 'platform/3c0400000.pcie/pci0001:10/0001:10:00.0/0001:11:00.0'",
        "ucidef_set_network_device_path eth3 'platform/3c0800000.pcie/pci0002:20/0002:20:00.0/0002:21:00.0'",
    ):
        if expected not in commands:
            raise ValueError('incorrect active UMI network mapping: ' + expected)


def verify_boot_config(kernel):
    config = (kernel / '.config').read_text()
    required = ('MMC', 'MMC_BLOCK', 'MMC_SDHCI_OF_DWCMSHC', 'EXT4_FS',
                'STMMAC_ETH', 'DWMAC_ROCKCHIP', 'REALTEK_PHY', 'ARM_GIC_V3_ITS',
                'ROCKCHIP_ERRATUM_3568002')
    for symbol in required:
        if not re.search(r'^CONFIG_' + symbol + r'=y$', config, re.M):
            raise ValueError('boot-critical kernel prerequisite must be built in: ' + symbol)
    embedded = re.search(r'^CONFIG_INITRAMFS_SOURCE="([^"]*)"$', config, re.M)
    if embedded and embedded[1]:
        raise ValueError('final kernel unexpectedly embeds an initramfs')


def select(tree):
    roots = list(tree.glob('build_dir/target-*/linux-rockchip_armv8/root.ext4'))
    if len(roots) != 1:
        raise ValueError(f'expected one root.ext4, found {len(roots)}; use an isolated build tree')
    root = roots[0]
    kernels = [p for p in root.parent.glob('linux-[0-9]*') if p.is_dir()]
    if len(kernels) != 1:
        raise ValueError(f'expected one kernel directory, found {len(kernels)}; refusing ambiguous artifacts')
    kernel = kernels[0]
    image = kernel / 'arch/arm64/boot/Image'
    # OpenWrt Device/Build/dtb emits here with FORCE, not under arch/.../boot/dts.
    dtb = root.parent / 'image-rk3568-umi-um3568m2.dtb'
    for path in (image, dtb, kernel / 'include/config/kernel.release', kernel / '.vermagic'):
        if not path.is_file() or not path.stat().st_size:
            raise ValueError('missing build artifact: ' + str(path))
    return root, kernel, image, dtb


def verify(tree, normalized_root=None):
    root, kernel, image, dtb = select(tree)
    verify_boot_config(kernel)
    normalization = None
    if normalized_root is not None:
        from normalize_ext4 import normalize
        normalization = normalize(root, normalized_root)
        root = normalized_root
    run('e2fsck', '-fn', root)
    release = (kernel / 'include/config/kernel.release').read_text().strip()
    abi = (kernel / '.vermagic').read_text().strip()
    if not re.fullmatch(r'[0-9a-f]{32}', abi):
        raise ValueError('invalid OpenWrt kernel ABI hash')
    banner = re.search(rb'Linux version ([^\x00\s]+)', image.read_bytes())
    if not banner or banner[1].decode() != release:
        raise ValueError('Image kernel release differs from build directory')
    if run('fdtget', '-t', 's', dtb, '/', 'compatible').decode().split() != ['umi,um3568m2', 'rockchip,rk3568']:
        raise ValueError('DTB root compatible identifies another board')
    packages = installed_packages(root_cat(root, '/lib/apk/db/installed'))
    verify_network_mapping(root_cat(root, '/etc/board.d/02_network'))
    config = (tree / '.config').read_text().splitlines()
    for package in ('umi-um3568m2-utils', 'umi-sysupgrade'):
        if (f'CONFIG_PACKAGE_{package}=y' in config) != (package in packages):
            raise ValueError('board package differs from configuration: ' + package)
    if 'umi-um3568m2-utils' in packages:
        for name in ('sfdisk', 'resize2fs', 'coreutils-od'):
            if name not in packages:
                raise ValueError('missing eMMC runtime package: ' + name)
        for path in ('/usr/sbin/umi-expand-emmc', '/etc/init.d/umi-expand-emmc'):
            root_executable(root, path)
        if root_link(root, '/etc/rc.d/S20umi-expand-emmc') != '../init.d/umi-expand-emmc':
            raise ValueError('missing eMMC finish hook')
    if 'umi-sysupgrade' in packages:
        verify_runtime(root, packages)
    version = packages.get('kernel', {}).get('V', '')
    if not version.startswith(release + '~' + abi + '-r'):
        raise ValueError('rootfs kernel package ABI differs from built kernel')
    required = re.findall(r'^CONFIG_PACKAGE_(kmod-[^=]+)=y$', (tree / '.config').read_text(), re.M)
    missing = sorted(set(required) - packages.keys())
    if missing:
        raise ValueError('selected modules missing from rootfs: ' + ', '.join(missing))
    missing = {'kmod-r8169', 'r8169-firmware'} - packages.keys()
    if missing:
        raise ValueError('missing RTL8125 support: ' + ', '.join(sorted(missing)))
    for name, fields in packages.items():
        if name.startswith('kmod-') and 'kernel=' + version not in fields.get('D', '').split():
            raise ValueError('incorrect kernel dependency in ' + name)
    with tempfile.TemporaryDirectory(prefix='umi-modules-') as td:
        run('debugfs', '-R', 'rdump /lib/modules ' + td, root)
        module_root = Path(td) / 'modules'
        if [p.name for p in module_root.iterdir() if p.is_dir()] != [release]:
            raise ValueError('rootfs module directory differs from kernel release')
        modules = list(module_root.rglob('*.ko'))
        if not modules:
            raise ValueError('rootfs has no modules')
        magics = set()
        for module in modules:
            found = re.search(rb'\x00vermagic=([^\x00]+)', module.read_bytes())
            if not found or found[1].split()[0].decode() != release:
                raise ValueError('invalid module vermagic: ' + module.name)
            magics.add(found[1])
        if len(magics) != 1:
            raise ValueError('mixed module build flags')
        reference = kernel / 'drivers/net/dummy.ko'
        if not reference.is_file():
            reference = next(kernel.rglob('*.ko'))
        found = re.search(rb'\x00vermagic=([^\x00]+)', reference.read_bytes())
        if not found or found[1] not in magics:
            raise ValueError('rootfs module flags differ from built kernel modules')
    return {'schema': 1, 'kernel_release': release, 'kernel_abi': abi, 'kernel_package': version,
            'ext4_normalization': normalization,
            'module_count': len(modules), 'selected_kmods': sorted(required),
            'config_sha256': digest(tree / '.config'),
            'artifacts': {name: {'path': str(path), 'sha256': digest(path)} for name, path in
                          [('root_ext4', root), ('kernel_image', image), ('dtb', dtb)]}}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tree', type=Path)
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--started-at', type=Path)
    parser.add_argument('--normalized-root', type=Path,
                        help='Verify a new copy; narrowly repair make_ext4fs inode bitmap padding if needed')
    args = parser.parse_args()
    try:
        if args.started_at:
            root, _, _, dtb = select(args.tree.resolve())
            for key, path in (('root_ext4', root), ('dtb', dtb)):
                if path.stat().st_mtime_ns < args.started_at.stat().st_mtime_ns:
                    raise ValueError(key + ' was not regenerated by this build')
        report = verify(args.tree.resolve(), args.normalized_root.resolve() if args.normalized_root else None)
        if args.manifest:
            args.manifest.write_text(json.dumps(report, indent=2) + '\n')
        for key, value in report['artifacts'].items():
            print(key.upper() + '=' + shlex.quote(value['path']))
    except (ValueError, OSError, subprocess.CalledProcessError, StopIteration) as error:
        raise SystemExit('ERROR: ' + str(error))
