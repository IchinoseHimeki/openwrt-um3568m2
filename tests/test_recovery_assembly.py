# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Real ext4 files; never use mounts, loop devices or physical storage."""
import importlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'scripts'))
recovery = importlib.import_module('assemble_recovery')
bundled = importlib.import_module('assemble_bundled_image')
layout_tools = importlib.import_module('image_layout')
policy = importlib.import_module('apply_module_policy')


def vendor_mbr(slots=(0, 1), root_sectors=32768):
    mbr = bytearray(512)
    struct.pack_into('<I', mbr, 440, 0x5452574f)
    mbr[510:512] = b'\x55\xaa'
    for index, (start, size) in zip(slots, ((65536, 65536), (196608, root_sectors))):
        offset = 446 + index * 16
        mbr[offset + 4] = 0x83
        struct.pack_into('<II', mbr, offset + 8, start, size)
    return mbr


class RecoveryTests(unittest.TestCase):
    def test_mbr_requires_exact_slots_and_nonempty_p2(self):
        self.assertEqual(layout_tools.mbr_partitions(vendor_mbr())[1]['size'], 32768)
        for slots in ((0, 2), (0, 3), (1, 2), (1, 3), (2, 3)):
            with self.subTest(slots=slots), self.assertRaisesRegex(ValueError, 'MBR slots'):
                layout_tools.mbr_partitions(vendor_mbr(slots))
        with self.assertRaisesRegex(ValueError, 'root partition geometry'):
            layout_tools.mbr_partitions(vendor_mbr(root_sectors=0))
        empty = vendor_mbr()
        empty[440:444] = bytes(4)
        with self.assertRaisesRegex(ValueError, 'disk identifier'):
            layout_tools.mbr_partitions(empty)
        extra = vendor_mbr()
        extra[509] = 1
        with self.assertRaisesRegex(ValueError, 'MBR slots'):
            layout_tools.mbr_partitions(extra)

    def test_bundled_readback_allows_only_p2_size_change(self):
        with tempfile.TemporaryDirectory() as td:
            image = Path(td) / 'disk.img'
            original = vendor_mbr()
            root_size = 16384 * 512
            with image.open('wb') as stream:
                stream.write(vendor_mbr(root_sectors=16384))
                stream.truncate(196608 * 512 + root_size)
            bundled.verify_disk_layout(image, original, root_size)
            with self.assertRaisesRegex(ValueError, 'size mismatch'):
                bundled.verify_disk_layout(image, original, root_size - 4096)
            with image.open('r+b') as stream:
                stream.seek(440)
                stream.write(b'\x01')
            with self.assertRaisesRegex(ValueError, 'vendor MBR'):
                bundled.verify_disk_layout(image, original, root_size)

    def test_autoload_policy_evaluates_only_for_this_board(self):
        with tempfile.TemporaryDirectory() as td:
            tree = Path(td)
            (tree / 'include').mkdir()
            (tree / 'target/linux/rockchip').mkdir(parents=True)
            original = '$(call ModuleAutoLoad,$(1),$$(1),$(filter-out 0-,$(word 1,$(AUTOLOAD))-),$(filter-out 0,$(word 2,$(AUTOLOAD))),$(sort $(wordlist 3,99,$(AUTOLOAD))))'
            path = tree / 'include/kernel.mk'; path.write_text(original + '\n')
            allowed = tree / 'allow.txt'; allowed.write_text('dummy\nr8169\n')
            policy.apply(tree, allowed)
            first = path.read_bytes(); policy.apply(tree, allowed)
            self.assertEqual(path.read_bytes(), first)
            expression = path.read_text().splitlines()[-1]
            makefile = tree / 'probe.mk'
            makefile.write_text('UMI_MODULE_AUTOLOAD_ALLOW := dummy r8169\n'
                'ModuleAutoLoad = load-$(1)\n'
                'define Probe\n' + expression + '\nendef\n'
                'all:\n\t@echo "dummy=$(call Probe,dummy);nvme=$(call Probe,nvme)"\n')
            def result(board):
                return subprocess.check_output(['make', '-s', '-f', makefile,
                    'CONFIG_TARGET_rockchip_armv8_DEVICE_umi_um3568m2=' + board], text=True).strip()
            self.assertEqual(result('y'), 'dummy=load-dummy;nvme=')
            self.assertEqual(result(''), 'dummy=load-dummy;nvme=load-nvme')

    def test_real_ext4_assembly_preserves_boot_chain_and_partition_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            def fs(name, size, files):
                path = work / name
                with path.open('wb') as stream: stream.truncate(size)
                subprocess.run(['mkfs.ext4', '-q', '-F', '-b', '4096', path], check=True, capture_output=True)
                commands = []; dirs = set()
                for index, (dest, data) in enumerate(files.items()):
                    for parent in reversed(Path(dest).parents):
                        if str(parent) not in ('/', '.') and str(parent) not in dirs:
                            commands.append('mkdir ' + str(parent)); dirs.add(str(parent))
                    payload = work / (name + '.' + str(index)); payload.write_bytes(data)
                    commands += ['write ' + str(payload) + ' ' + dest]
                    if dest == '/lib/netifd/ppp-up':
                        commands += [f'set_inode_field {dest} uid 0', f'set_inode_field {dest} gid 0']
                    if dest in ('/sbin/init', '/sbin/procd'):
                        commands.append('set_inode_field ' + dest + ' mode 0100755')
                command_file = work / (name + '.cmd'); command_file.write_text('\n'.join(commands) + '\n')
                subprocess.run(['debugfs', '-w', '-f', command_file, path], check=True, capture_output=True)
                return path
            kernel = work / 'Image'; kernel.write_bytes(bytes(56) + b'ARM\x64' + bytes(68))
            dtb = work / 'board.dtb'
            subprocess.run(['dtc', '-I', 'dts', '-O', 'dtb', '-o', dtb, '-'], check=True,
                           input=b'/dts-v1/; / { compatible = "umi,um3568m2", "rockchip,rk3568"; };')
            boot = b'fixture-proven-boot-script'
            p1 = fs('boot.ext4', 32 * 1024**2,
                    {'/kernel.img': b'old kernel', '/rockchip.dtb': dtb.read_bytes(), '/boot.scr': boot})
            root = fs('root.ext4', 8 * 1024**2, {
                '/sbin/init': b'init', '/sbin/procd': b'procd', '/lib/netifd/ppp-up': b'ppp',
                '/lib/apk/db/installed': b'package-db', '/usr/libexec/umi-sysupgrade': b'engine',
                '/etc/board.d/02_network': (PROJECT / 'board/fragments/02_network.fragment').read_bytes()})
            base = work / 'base.img'
            with base.open('wb') as stream:
                stream.truncate((196608 + 32768) * 512)
                stream.seek(0); stream.write(vendor_mbr())
                stream.seek(512); stream.write(b'keep-vendor-loader')
                stream.seek(65536 * 512); stream.write(p1.read_bytes())
            manifest = work / 'artifacts.json'
            manifest.write_text(json.dumps({'kernel_abi': 'test', 'kernel_release': '6.12.94',
                'artifacts': {key: {'path': str(path), 'sha256': recovery.digest(path)} for key, path in
                              [('root_ext4', root), ('kernel_image', kernel), ('dtb', dtb)]}}))
            original = recovery.digest(base)
            output = work / 'recovery.img'
            report = recovery.assemble(base, manifest, output, original)
            self.assertEqual(recovery.digest(base), original)
            self.assertFalse(report['hardware_validated'])
            self.assertEqual(recovery.layout(output), recovery.layout(base))
            self.assertEqual(recovery.range_hash(output, 0, 65536 * 512), recovery.range_hash(base, 0, 65536 * 512))
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                recovery.assemble(base, manifest, output, original)
            with self.assertRaisesRegex(ValueError, 'SHA256 mismatch'):
                recovery.assemble(base, manifest, work / 'other.img', '0' * 64)
