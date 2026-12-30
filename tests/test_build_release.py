#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Release validation regressions; fixtures only, never block devices."""
import base64
import importlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'scripts'))
artifacts = importlib.import_module('build_artifacts')
archive = importlib.import_module('archive_packages')


class ReleaseTests(unittest.TestCase):
    def test_default_service_policy_excludes_acme_and_adblock(self):
        policy = (PROJECT / 'configs/default-service-policy.config').read_text()
        required = (
            'CONFIG_PACKAGE_adblock-fast', 'CONFIG_PACKAGE_luci-app-adblock-fast',
            'CONFIG_PACKAGE_acme-common', 'CONFIG_PACKAGE_acme-acmesh',
            'CONFIG_PACKAGE_acme-acmesh-dnsapi', 'CONFIG_PACKAGE_luci-app-acme',
        )
        for symbol in required:
            self.assertIn(f'# {symbol} is not set', policy)
            self.assertNotIn(f'{symbol}=y', policy)
        self.assertIn('configs/default-service-policy.config', (PROJECT / 'build.sh').read_text())

    def test_network_validator_rejects_shadowed_or_wrong_active_case(self):
        fragment = (PROJECT / 'board/fragments/02_network.fragment').read_bytes()
        artifacts.verify_network_mapping(fragment)
        for bad in (fragment.replace(b'ucidef_', b'# ucidef_'),
                    b'*) ucidef_set_interface_lan eth0 ;;\n' + fragment,
                    b'umi,*) echo stale ;;\n' + fragment,
                    fragment.replace(b'ucidef_set_interfaces', b'echo ucidef_set_interfaces')):
            with self.assertRaises(ValueError):
                artifacts.verify_network_mapping(bad)
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            artifacts.verify_network_mapping(fragment + fragment)
        with self.assertRaisesRegex(ValueError, 'incorrect active'):
            artifacts.verify_network_mapping(fragment.replace(b'platform/3c0400000.pcie', b'platform/3c0800000.pcie'))

    def test_boot_critical_modules_and_initramfs_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            tree, paths, *_ = self.fixture(td)
            kernel = paths['abi'].parent
            config = kernel / '.config'
            original = config.read_text()
            artifacts.verify_boot_config(kernel)
            config.write_text(original.replace('CONFIG_EXT4_FS=y', 'CONFIG_EXT4_FS=m'))
            with self.assertRaisesRegex(ValueError, 'must be built in'):
                artifacts.verify_boot_config(kernel)
            config.write_text(original + 'CONFIG_INITRAMFS_SOURCE="unexpected.cpio"\n')
            with self.assertRaisesRegex(ValueError, 'initramfs'):
                artifacts.verify_boot_config(kernel)

    def test_real_ext4_fast_symlinks_and_executable_validation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'root.ext4'
            with root.open('wb') as stream:
                stream.truncate(16 * 1024 * 1024)
            subprocess.run(['mkfs.ext4', '-q', '-F', root], check=True, capture_output=True)
            source = Path(td) / 'program'; source.write_text('#!/bin/sh\nexit 0\n')
            def edit(command):
                subprocess.run(['debugfs', '-w', '-R', command, root], check=True, capture_output=True)
            edit('mkdir /bin')
            edit('mkdir /sbin')
            edit('write ' + str(source) + ' /sbin/procd')
            edit('set_inode_field /sbin/procd mode 0100755')
            edit('symlink /sbin/init procd')
            edit('symlink /bin/tool /sbin/procd')
            self.assertEqual(artifacts.root_link(root, '/sbin/init'), 'procd')
            self.assertEqual(artifacts.root_executable(root, '/sbin/init'), '/sbin/procd')
            self.assertEqual(artifacts.root_executable(root, '/bin/tool'), '/sbin/procd')
            edit('symlink /bin/cycle /bin/cycle')
            with self.assertRaisesRegex(ValueError, 'symlink loop'):
                artifacts.root_executable(root, '/bin/cycle')
            edit('set_inode_field /sbin/procd mode 0100644')
            with self.assertRaisesRegex(ValueError, 'runtime executable'):
                artifacts.root_executable(root, '/sbin/init')

    def test_resource_limits_are_inherited_without_changing_parent(self):
        before = os.sched_getaffinity(0)
        code = 'import os,json; print(json.dumps([len(os.sched_getaffinity(0)),os.environ["GOMAXPROCS"],os.environ["CARGO_BUILD_JOBS"],os.environ["CMAKE_BUILD_PARALLEL_LEVEL"]]))'
        output = subprocess.check_output([sys.executable, str(PROJECT / 'scripts/build_resources.py'),
                                          '2', sys.executable, '-c', code], text=True)
        self.assertEqual(json.loads(output), [min(2, len(before)), '2', '2', '2'])
        self.assertEqual(os.sched_getaffinity(0), before)

    def fixture(self, directory):
        tree = Path(directory)
        base = tree / 'build_dir/target-test/linux-rockchip_armv8'
        kernel = base / 'linux-6.12.94'
        paths = {'root': base / 'root.ext4', 'image': kernel / 'arch/arm64/boot/Image',
                 'dtb': base / 'image-rk3568-umi-um3568m2.dtb',
                 'release': kernel / 'include/config/kernel.release', 'abi': kernel / '.vermagic',
                 'module': kernel / 'drivers/net/dummy.ko'}
        data = {'root': b'fixture', 'image': b'Linux version 6.12.94 build\x00', 'dtb': b'dtb',
                'release': b'6.12.94\n', 'abi': b'a' * 32,
                'module': b'\x00vermagic=6.12.94 SMP mod_unload aarch64\x00'}
        for key, path in paths.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data[key])
        (kernel / '.config').write_text(''.join('CONFIG_' + symbol + '=y\n' for symbol in
            ('MMC', 'MMC_BLOCK', 'MMC_SDHCI_OF_DWCMSHC', 'EXT4_FS', 'STMMAC_ETH',
             'DWMAC_ROCKCHIP', 'REALTEK_PHY', 'ARM_GIC_V3_ITS', 'ROCKCHIP_ERRATUM_3568002')))
        (tree / '.config').write_text('CONFIG_PACKAGE_kmod-dummy=y\n')
        version = '6.12.94~' + 'a' * 32 + '-r1'
        db = f'P:kernel\nV:{version}\n\nP:kmod-dummy\nV:6.12.94-r1\nD:kernel={version}\n\n'.encode()
        db += f'P:kmod-r8169\nV:6.12.94-r1\nD:kernel={version}\n\nP:r8169-firmware\nV:1\n\n'.encode()
        def run(*args):
            if args[0] == 'e2fsck':
                return b''
            if args[0] == 'fdtget':
                return b'umi,um3568m2 rockchip,rk3568\n'
            if args[0] == 'debugfs':
                dest = Path(args[2].split()[-1]) / 'modules/6.12.94'
                dest.mkdir(parents=True)
                (dest / 'dummy.ko').write_bytes(data['module'])
                return b''
            raise AssertionError(args)
        return tree, paths, data, db, run

    def test_ambiguous_kernel_or_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            tree, paths, *_ = self.fixture(td)
            # A userspace package linux-atm must not count as another kernel.
            (paths['root'].parent / 'linux-atm-2.5.2').mkdir()
            artifacts.select(tree)
            extra = paths['root'].parent / 'linux-6.12.93'; extra.mkdir()
            with self.assertRaisesRegex(ValueError, 'ambiguous'):
                artifacts.select(tree)
            extra.rmdir()
            other = tree / 'build_dir/target-other/linux-rockchip_armv8/root.ext4'
            other.parent.mkdir(parents=True); other.touch()
            with self.assertRaisesRegex(ValueError, 'one root'):
                artifacts.select(tree)

    def test_real_module_bytes_and_abi_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            tree, paths, data, db, run = self.fixture(td)
            with patch.object(artifacts, 'root_cat', return_value=db), patch.object(artifacts, 'run', side_effect=run), patch.object(artifacts, 'verify_network_mapping'):
                self.assertEqual(artifacts.verify(tree)['module_count'], 1)
                with patch.object(artifacts, 'root_cat', return_value=db.split(b'P:r8169-firmware')[0]):
                    with self.assertRaisesRegex(ValueError, 'missing RTL8125 support'):
                        artifacts.verify(tree)
                paths['abi'].write_text('b' * 32)
                with self.assertRaisesRegex(ValueError, 'ABI differs'):
                    artifacts.verify(tree)
                paths['abi'].write_text('a' * 32)
                data['module'] = b'\x00vermagic=6.12.93 SMP mod_unload aarch64\x00'
                with self.assertRaisesRegex(ValueError, 'invalid module vermagic'):
                    artifacts.verify(tree)

    def test_missing_selected_package_and_stale_image(self):
        with tempfile.TemporaryDirectory() as td:
            tree, paths, data, db, run = self.fixture(td)
            with patch.object(artifacts, 'root_cat', return_value=db), patch.object(artifacts, 'run', side_effect=run), patch.object(artifacts, 'verify_network_mapping'):
                (tree / '.config').write_text('CONFIG_PACKAGE_kmod-not-installed=y\n')
                with self.assertRaisesRegex(ValueError, 'missing from rootfs'):
                    artifacts.verify(tree)
                paths['image'].write_bytes(b'Linux version 6.12.93 old\x00')
                with self.assertRaisesRegex(ValueError, 'Image kernel release'):
                    artifacts.verify(tree)

    def test_runtime_dependencies_and_wrong_alternative_are_rejected(self):
        packages = {name: {} for name in ('bash', 'tar', 'gzip', 'e2fsprogs', 'resize2fs', 'coreutils-stat', 'coreutils-dd', 'debugfs', 'fdt-utils')}
        with self.assertRaisesRegex(ValueError, 'coreutils-od'):
            artifacts.verify_runtime(Path('unused'), packages)
        packages['coreutils-od'] = {}
        def executable(root, path):
            return '/bin/busybox' if path == '/bin/tar' else path
        with patch.object(artifacts, 'root_executable', side_effect=executable):
            with self.assertRaisesRegex(ValueError, 'BusyBox'):
                artifacts.verify_runtime(Path('unused'), packages)

    def test_archive_rejects_wrong_identity_and_filters_old_abi(self):
        with tempfile.TemporaryDirectory() as td:
            tree = Path(td); root = tree / 'root.ext4'; root.write_bytes(b'root')
            manifest = tree / 'artifacts.json'
            version = '6.12.94~' + 'a' * 32 + '-r1'
            manifest.write_text(json.dumps({'kernel_package': version,
                'artifacts': {'root_ext4': {'path': str(root), 'sha256': artifacts.digest(root)}}}))
            db = f'P:kernel\nV:{version}\nA:aarch64_generic\nC:Q1{base64.b64encode(bytes(20)).decode()}\n\n'.encode()
            package = tree / 'bin/targets/rockchip/armv8/packages'; package.mkdir(parents=True)
            for name in ('kernel', 'kmod-extra', 'kmod-stale'):
                (package / (name + '.apk')).write_text(name)
            def info(apk, path):
                name = path.stem
                return {'name': name, 'version': version if name == 'kernel' else '6.12.94-r1',
                        'arch': 'aarch64_generic', 'hashes': '00' * 20,
                        'depends': [] if name == 'kernel' else ['kernel=' + ('old' if name == 'kmod-stale' else version)]}
            out = tree / 'out'; out.mkdir()
            def archive_run(*args):
                if 'mkndx' in args:
                    Path(args[args.index('--output') + 1]).write_bytes(b'signed-index-fixture')
                return b''
            with patch.object(archive, 'root_cat', return_value=db), patch.object(archive, 'apk_info', side_effect=info), patch.object(archive, 'run', side_effect=archive_run):
                archive.archive(tree, manifest, out)
                report = json.loads((out / 'packages-manifest.json').read_text())
                self.assertEqual(set(report['packages']), {'kernel', 'kmod-extra'})
                (out / 'packages/kernel.apk').unlink()
                other = tree / 'wrong'; other.mkdir()
                wrong_db = db.replace(base64.b64encode(bytes(20)), base64.b64encode(b'\x01' * 20))
                with patch.object(archive, 'root_cat', return_value=wrong_db):
                    with self.assertRaisesRegex(ValueError, 'exact installed APKs unavailable: kernel'):
                        archive.archive(tree, manifest, other)

    def test_cleanup_leaves_unrecognized_directory_alone(self):
        engine = PROJECT / 'openwrt-overlay/package/umi-sysupgrade/files/umi-sysupgrade'
        with tempfile.TemporaryDirectory() as td:
            stage = Path(td) / 'not-a-stage'
            stage.mkdir()
            subprocess.run(['bash', '-c', 'source "$1"; STAGE=$2; umi_cleanup 0', 'test',
                            str(engine), str(stage)], check=True)
            self.assertTrue(stage.is_dir())

    def test_failure_diagnostics_survive_payload_cleanup(self):
        engine = PROJECT / 'openwrt-overlay/package/umi-sysupgrade/files/umi-sysupgrade'
        with tempfile.TemporaryDirectory() as td:
            path = Path(td); logs = path / 'logs'; logs.mkdir()
            stage = Path(subprocess.check_output(['mktemp', '-d', '/tmp/umi-sysupgrade.XXXXXXXX'], text=True).strip())
            self.addCleanup(shutil.rmtree, stage, ignore_errors=True)
            (stage / 'secret-backup.tgz').write_text('not for diagnostic export')
            (stage / 'resize.log').write_text('resize failure')
            code = 'source "$1"; STAGE=$2; LOGDIR=$3; trap \'umi_cleanup "$?"\' EXIT; umi_phase expanding-rootfs; umi_die "fixture failure"'
            result = subprocess.run(['bash', '-c', code, 'test', str(engine), str(stage), str(logs)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(stage.exists())
            self.assertIn('exit_status=1', (logs / 'result.txt').read_text())
            self.assertIn('expanding-rootfs', (logs / 'error.txt').read_text())
            self.assertEqual((logs / 'resize.log').read_text(), 'resize failure')
            self.assertFalse((logs / 'secret-backup.tgz').exists())


if __name__ == '__main__':
    unittest.main()
