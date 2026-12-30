#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Offline tests only: all write tests target regular files in TemporaryDirectory."""
import gzip
import hashlib
import importlib.util
import io
import os
import shutil
from pathlib import Path
import shlex
import struct
import subprocess
import tarfile
import tempfile
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'openwrt-overlay/package/umi-sysupgrade/files/umi-sysupgrade'


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class UpgradeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='umi-upgrade-tests-')
        cls.base = Path(cls.temp.name)
        cls.kernel = b'\x00' * 56 + b'ARM\x64' + b'\x00' * 68
        cls.dtb = subprocess.check_output(['dtc', '-I', 'dts', '-O', 'dtb'],
            input=b'/dts-v1/; / { compatible = "umi,um3568m2", "rockchip,rk3568"; };\n')
        # A bounded synthetic superblock exercises validators without mounting anything.
        header = bytearray(2048)
        struct.pack_into('<I', header, 1028, 65536)
        struct.pack_into('<I', header, 1036, 40000)
        struct.pack_into('<I', header, 1048, 2)
        header[1080:1082] = b'\x53\xef'
        raw = cls.base / 'root.ext4'
        with raw.open('wb') as f:
            f.write(header); f.truncate(256 * 1024**2)
        cls.raw = raw
        packed = cls.base / 'root.ext4.gz'
        with raw.open('rb') as src, gzip.open(packed, 'wb', compresslevel=1) as dst:
            while chunk := src.read(1024**2):
                dst.write(chunk)
        cls.gz = packed.read_bytes()
        sha = lambda b: hashlib.sha256(b).hexdigest()
        cls.manifest = {
            'format': 'umi-vendor-sysupgrade-1', 'board': 'umi,um3568m2',
            'boot_sha256': sha(b'boot'), 'kernel_sha256': sha(cls.kernel), 'dtb_sha256': sha(cls.dtb),
            'root_gz_sha256': sha(cls.gz), 'root_sha256': load('make_sysupgrade').digest(raw),
            'root_bytes': raw.stat().st_size, 'root_free_bytes': 40000 * 4096,
        }

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def shell(self, code, *args):
        # Keep locally built dtc/fdtget discoverable in the host-only fixture.
        return subprocess.run(['bash', '-c', 'saved=$PATH; source "$1"; PATH=$saved; shift\n' + code, 'test', str(ENGINE), *map(str, args)],
                              text=True, capture_output=True)

    def archive(self, path, alter=None):
        content = ''.join(f'{k}={v}\n' for k, v in self.manifest.items()).encode()
        entries = [('CONTROL', content), ('kernel', self.kernel), ('dtb', self.dtb), ('root.ext4.gz', self.gz)]
        if alter:
            entries = alter(entries)
        with tarfile.open(path, 'w', format=tarfile.USTAR_FORMAT) as tar:
            for name, data in entries:
                info = tarfile.TarInfo(name); info.size = len(data); info.mode = 0o644
                tar.addfile(info, io.BytesIO(data))

    def test_geometry_accepts_original_and_expanded(self):
        for size, disk in [(6078464, 6275072), (60874752, 61071360)]:
            result = self.shell(f'umi_geometry 65536 65536 196608 {size} {disk} 2147483648')
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_geometry_rejects_wrong_offsets_and_capacity(self):
        for values in ['65535 65536 196608 60874752 61071360 2147483648',
                       '65536 65536 131072 60874752 61071360 2147483648',
                       '65536 65536 196608 100 61071360 2147483648',
                       '65536 65536 196608 60874753 61071360 2147483648',
                       '65536 65536 196608 6078465 61071360 2147483648',
                       '65536 65536 196608 08 61071360 2147483648']:
            self.assertNotEqual(self.shell('umi_geometry ' + values).returncode, 0)

    def test_mbr_must_match_exact_kernel_slots_and_lengths(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td) / 'mbr'
            data = bytearray(512)
            data[510:] = b'\x55\xaa'
            for offset, start, size in [(446, 65536, 65536), (462, 196608, 6078464)]:
                data[offset+4] = 0x83
                struct.pack_into('<II', data, offset+8, start, size)
            path.write_bytes(data)
            result = self.shell('umi_check_mbr "$1" 6078464', path)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotEqual(self.shell('umi_check_mbr "$1" 60874752', path).returncode, 0)
            for offset in (450, 454, 458, 466, 470, 474, 478, 509, 510):
                malformed = data.copy()
                malformed[offset] ^= 1
                path.write_bytes(malformed)
                self.assertNotEqual(self.shell('umi_check_mbr "$1" 6078464', path).returncode, 0)

    def test_only_unambiguous_boot_p2_is_selected(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td)
            # Substitute both the device directory and its type check in a
            # private script. No real block device is enumerated or opened.
            body = ENGINE.read_text().replace('/proc/cmdline', str(path / 'cmdline'))
            (path / 'sys').mkdir(); (path / 'dev').mkdir()
            body = body.replace('/sys/class/block/', td + '/sys/').replace('/dev/$name', td + '/dev/$name')
            body = body.replace('-b ' + td + '/dev/$name', '-f ' + td + '/dev/$name')
            script = path / 'mock'; script.write_text(body)
            def run(cmdline):
                (path / 'cmdline').write_text(cmdline + '\n')
                return self.shell('source "$1"; umi_boot_disk', script)
            data = bytearray(512)
            struct.pack_into('<I', data, 440, 0x1234abcd)
            def add(name, sectors=6078464):
                (path / 'sys' / name).mkdir()
                (path / 'sys' / name / 'size').write_text(str(sectors) + '\n')
                (path / 'dev' / name).write_bytes(data)
            for name in ['mmcblk0', 'mmcblk0p2', 'mmcblk0boot0', 'mmcblk0rpmb', 'sda1', 'nvme0n1p2']:
                add(name)
            add('sdb', 0)
            correct = 'root=PARTUUID=1234ABCD-02'
            selected = run('console=ttyS2 ' + correct + ' rootwait')
            self.assertEqual(selected.returncode, 0, selected.stderr)
            self.assertEqual(selected.stdout.strip(), 'mmcblk0')
            for cmdline in ['root=/dev/mmcblk0p2', 'root=PARTUUID=1234abcd-01',
                            'root=PARTUUID=00000000-02', 'root= ' + correct, correct + ' ' + correct]:
                self.assertNotEqual(run(cmdline).returncode, 0)
            for name in ['mmcblk1', 'sda', 'vda', 'nvme0n1']:
                add(name)
                self.assertIn('ambiguous boot disk ID', run(correct).stderr)
                (path / 'sys' / name / 'size').write_text('0\n')
            (path / 'sys/mmcblk0/size').write_text('0\n')
            (path / 'sys/sda/size').write_text('6078464\n')
            self.assertIn('cannot identify boot eMMC', run(correct).stderr)

    def test_unmounted_requires_readable_mountinfo_and_no_matching_device(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td); mountinfo = path / 'mountinfo'
            script = path / 'mock'
            script.write_text(ENGINE.read_text().replace('/proc/self/mountinfo', str(mountinfo)))
            def run(device):
                return self.shell('source "$1"; umi_unmounted "$2"', script, device)
            self.assertNotEqual(run('179:2').returncode, 0)
            mountinfo.write_text('')
            self.assertNotEqual(run('179:2').returncode, 0)
            mountinfo.write_text('30 21 0:25 / / rw - tmpfs tmpfs rw\n')
            self.assertEqual(run('179:2').returncode, 0)
            self.assertNotEqual(run('').returncode, 0)
            with mountinfo.open('a') as f:
                f.write('31 30 179:2 / /mnt rw - ext4 /dev/mmcblk0p2 rw\n')
            self.assertNotEqual(run('179:2').returncode, 0)

    def test_device_preflight_requires_matching_board_nonremovable_emmc_and_live_root(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td)
            body = ENGINE.read_text()
            for src, dst in [('/sys/class/block/', '/sys/'), ('/dev/$name', '/dev/$name'),
                             ('/dev/$diskdev', '/dev/$diskdev'), ('/tmp/sysinfo/board_name', '/board'),
                             ('/proc/cmdline', '/cmdline'), ('/proc/self/mountinfo', '/mountinfo')]:
                body = body.replace(src, td + dst)
            script = path / 'mock'; script.write_text(body.replace('-b ', '-f '))
            (path / 'dev').mkdir()
            data = bytearray(512); data[510:] = b'\x55\xaa'
            struct.pack_into('<I', data, 440, 0x1234abcd)
            for offset, start, size in [(446, 65536, 65536), (462, 196608, 6078464)]:
                data[offset+4] = 0x83
                struct.pack_into('<II', data, offset+8, start, size)
            (path / 'dev/mmcblk0').write_bytes(data)
            for part in ['mmcblk0p1', 'mmcblk0p2']:
                (path / 'dev' / part).touch()
            mounted = '30 21 179:2 / / rw - ext4 /dev/mmcblk0p2 rw'
            files = {'board': 'umi,um3568m2', 'cmdline': 'root=PARTUUID=1234abcd-02', 'mountinfo': mounted,
                     'sys/mmcblk0/queue/logical_block_size': 512, 'sys/mmcblk0/device/type': 'MMC',
                     'sys/mmcblk0/removable': 0, 'sys/mmcblk0/size': 6275072, 'sys/mmcblk0/ro': 0,
                     'sys/mmcblk0p1/start': 65536, 'sys/mmcblk0p1/size': 65536, 'sys/mmcblk0p1/dev': '179:1',
                     'sys/mmcblk0p2/start': 196608, 'sys/mmcblk0p2/size': 6078464, 'sys/mmcblk0p2/dev': '179:2'}
            def run(mode='check', **changes):
                for name, value in {**files, **changes}.items():
                    out = path / name; out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_text(str(value) + '\n')
                with tempfile.TemporaryDirectory(dir=path) as stage:
                    (Path(stage) / 'kernel').write_bytes(self.kernel)
                    (Path(stage) / 'dtb').write_bytes(self.dtb)
                    return self.shell(r'''
source "$1"; STAGE=$2
declare -A M=([root_bytes]=2147483648 [boot_sha256]="$3")
e2fsck() { test -f "$2"; }
mount() { printf boot > "$STAGE/boot/boot.scr"; touch "$STAGE/boot/kernel.img" "$STAGE/boot/rockchip.dtb"; }
umount() { :; }
umi_device "$4"
''', script, stage, self.manifest['boot_sha256'], mode)
            result = run()
            self.assertEqual(result.returncode, 0, result.stderr)
            ram = '30 21 0:25 / / rw - tmpfs tmpfs rw'
            result = run('write', mountinfo=ram)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name, changed in [('board', 'other,board'), ('sys/mmcblk0/removable', 1),
                                  ('sys/mmcblk0/device/type', 'SD'), ('sys/mmcblk0/ro', 1),
                                  ('sys/mmcblk0p2/size', 6078456), ('mountinfo', ram),
                                  ('mountinfo', mounted + '\n31 30 179:1 / /boot rw - ext4 /dev/mmcblk0p1 rw')]:
                self.assertNotEqual(run(**{name: changed}).returncode, 0, name)

    def test_cleanup_requires_positive_confirmation_of_no_mounted_children(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td); mountinfo = path / 'mountinfo'
            script = path / 'mock'
            body = ENGINE.read_text().replace('/proc/self/mountinfo', str(mountinfo))
            # Replace recursive cleanup with a message before calling it.
            script.write_text(body.replace('rm -rf -- "$STAGE"', 'echo cleaned'))
            def run():
                return self.shell('source "$1"; STAGE=/tmp/umi-sysupgrade.TEMP1234; umi_cleanup 0', script).stdout
            self.assertEqual(run(), '')
            root = '30 21 0:25 / / rw - tmpfs tmpfs rw\n'
            for suffix in ['', '/root', '/boot/nested']:
                mountinfo.write_text(root + f'31 30 179:2 / /tmp/umi-sysupgrade.TEMP1234{suffix} rw - ext4 /dev/mmcblk0p2 rw\n')
                self.assertEqual(run(), '')
            mountinfo.write_text(root)
            self.assertEqual(run(), 'cleaned\n')

    def test_expansion_pending_blocks_capture_and_writes(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td); pending = path / 'pending'
            script = path / 'mock'
            script.write_text(ENGINE.read_text().replace('/etc/umi-expand-emmc.pending', str(pending)))
            self.assertEqual(self.shell('source "$1"; umi_no_expansion', script).returncode, 0)
            pending.touch()
            for cmd in ('umi_no_expansion', 'umi_write'):
                result = self.shell('source "$1"; ' + cmd, script)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('pending eMMC expansion', result.stderr)
            pending.unlink()
            pending.symlink_to('stale')
            self.assertNotEqual(self.shell('source "$1"; umi_no_expansion', script).returncode, 0)

    def test_sparse_staging_rejects_size_mismatch_or_low_memory(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            p = Path(td)
            data = p / 'input'
            out = p / 'output'
            data.write_bytes(b'a' * 4096 + bytes(4096) + b'b' * 4096 + bytes(4096))
            cmd = 'STAGE=$1; umi_sparse_root "$2" "$3" < "$4"'
            result = self.shell(cmd, p, out, 16384, data)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(out.read_bytes(), data.read_bytes())
            for size in [8192, 16385, 20480]:
                self.assertNotEqual(self.shell(cmd, p, out, size, data).returncode, 0)
            result = self.shell('df() { echo "tmpfs 99 90 9 90% /tmp"; }; ' + cmd, p, out, 16384, data)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('insufficient', result.stderr)

    def test_unpack_validates_payload(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            stage = Path(td) / 'stage'; stage.mkdir()
            archive = Path(td) / 'image.tar'; self.archive(archive)
            result = self.shell('STAGE=$1; umi_unpack "$2"', stage, archive)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_duplicate_traversal_and_corruption(self):
        changes = [lambda e: e + [e[0]], lambda e: e + [('../outside', b'x')],
                   lambda e: [(n, b'bad' if n == 'kernel' else b) for n, b in e],
                   lambda e: [(n, b.replace(b'board=umi,um3568m2', b'board=other,board') if n == 'CONTROL' else b) for n, b in e]]
        for change in changes:
            with tempfile.TemporaryDirectory(dir=self.base) as td:
                stage = Path(td) / 'stage'; stage.mkdir()
                archive = Path(td) / 'image.tar'; self.archive(archive, change)
                result = self.shell('STAGE=$1; umi_unpack "$2"', stage, archive)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((Path(td) / 'outside').exists())

    def test_wrong_dtb_rejected_even_when_checksum_matches(self):
        wrong = self.dtb.replace(b'umi,um3568m2', b'umi,um3568m3')
        def change(entries):
            return [(name, wrong if name == 'dtb' else data.replace(self.manifest['dtb_sha256'].encode(),
                      hashlib.sha256(wrong).hexdigest().encode()) if name == 'CONTROL' else data) for name, data in entries]
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            stage = Path(td) / 'stage'; stage.mkdir()
            archive = Path(td) / 'image.tar'; self.archive(archive, change)
            result = self.shell('STAGE=$1; umi_unpack "$2"', stage, archive)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('unexpected DTB', result.stderr)

    def test_manifest_never_executes_input(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td)
            content = ''.join(f'{k}={v}\n' for k, v in self.manifest.items())
            (path / 'CONTROL').write_text(content + 'malicious=$(touch ' + str(path / 'owned') + ')\n')
            self.assertNotEqual(self.shell('STAGE=$1; umi_manifest', path).returncode, 0)
            self.assertFalse((path / 'owned').exists())

    def test_corrupt_gzip_crc_cannot_hide_behind_valid_hashes(self):
        broken = bytearray(self.gz); broken[-8] ^= 1; broken = bytes(broken)
        newhash = hashlib.sha256(broken).hexdigest().encode()
        def change(entries):
            return [(name, broken if name == 'root.ext4.gz' else
                     data.replace(str(self.manifest['root_gz_sha256']).encode(), newhash) if name == 'CONTROL' else data)
                    for name, data in entries]
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            stage = Path(td) / 'stage'; stage.mkdir()
            archive = Path(td) / 'image.tar'; self.archive(archive, change)
            result = self.shell('STAGE=$1; umi_unpack "$2"', stage, archive)
            self.assertNotEqual(result.returncode, 0)

    def test_link_member_and_insufficient_space_are_rejected(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            stage = Path(td) / 'stage'; stage.mkdir()
            archive = Path(td) / 'image.tar'
            with tarfile.open(archive, 'w') as tar:
                info = tarfile.TarInfo('CONTROL'); info.type = tarfile.SYMTYPE; info.linkname = '/etc/passwd'
                tar.addfile(info)
            self.assertNotEqual(self.shell('STAGE=$1; umi_unpack "$2"', stage, archive).returncode, 0)
            self.archive(archive)
            result = self.shell('STAGE=$1; df() { echo "tmpfs 100 99 1 99% /tmp"; }; umi_unpack "$2"', stage, archive)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('insufficient', result.stderr)

    def test_expanded_backup_budget_is_enforced(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td); backup = path / 'backup.tgz'
            with tarfile.open(backup, 'w:gz') as tar, self.raw.open('rb') as src:
                info = tarfile.TarInfo('etc/large-data'); info.size = 160 * 1024**2
                tar.addfile(info, src)
            result = self.shell('STAGE=$1; declare -A M=([root_free_bytes]=134217728); umi_backup_check "$2"', path, backup)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('expanded backup', result.stderr)

    def test_platform_idempotence_and_non_umi_delegation(self):
        module = load('install_sysupgrade')
        text = ''.join(f'platform_{name}() {{ echo generic-{name}; }}\n' for name in ['check_image', 'do_upgrade', 'copy_config'])
        patched = module.patch_platform(text)
        self.assertEqual(patched, module.patch_platform(patched))
        # No installed device program is invoked for another board.
        result = subprocess.run(['sh', '-c', 'board_name() { echo other,board; };\n' + patched + '\nplatform_check_image fake'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'generic-check_image')
        out = subprocess.check_output(['sh', '-c', 'board_name() { echo umi,um3568m2; };\n' + patched +
                                      '\n echo "$RAMFS_COPY_BIN $RAMFS_COPY_DATA"'], text=True)
        for required in ('dd', 'debugfs', 'e2fsck', 'resize2fs', 'fdtget', '/etc/e2fsck.conf', '/etc/umi-expand-emmc.pending',
                         '/usr/libexec/umi-sysupgrade', '/etc/umi-sysupgrade-experimental'):
            self.assertIn(required, out.split())

    def test_ram_handoff_never_falls_back_to_generic_writer_if_board_name_is_lost(self):
        text = ''.join(f'platform_{name}() {{ echo generic-{name}; }}\n' for name in ['check_image', 'do_upgrade', 'copy_config'])
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            handoff = Path(td) / 'services'
            patched = load('install_sysupgrade').patch_platform(text)
            patched = patched.replace('/tmp/umi-sysupgrade-services', str(handoff))
            patched = patched.replace('/usr/libexec/umi-sysupgrade', 'mock_updater')
            setup = 'board_name() { echo unknown; }; mock_updater() { echo unexpected; }; sleep() { exit 75; };\n'
            for flag in ['1', '0']:
                if flag == '0':
                    handoff.touch()
                result = subprocess.run(['sh', '-c', setup + patched +
                    f'\nUMI_RAM_UPGRADE={flag}; platform_copy_config; platform_do_upgrade example'],
                    capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 75, result.stderr)
                self.assertEqual(result.stdout, '')
                self.assertIn('No automatic reboot', result.stderr)

    def test_install_and_bootstrap_are_idempotent(self):
        module = load('install_sysupgrade')
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            tree = Path(td) / 'tree'; base = tree / 'target/linux/rockchip/armv8/base-files'
            platform = base / 'lib/upgrade/platform.sh'; platform.parent.mkdir(parents=True)
            original = ''.join(f'platform_{n}() {{ return 0; }}\n' for n in ['check_image', 'do_upgrade', 'copy_config'])
            platform.write_text(original)
            move = base / 'lib/preinit/79_move_config'; move.parent.mkdir()
            move.write_text('move_config() {\n echo legacy\n}\n')
            module.install(tree)
            first = (platform.read_bytes(), move.read_bytes())
            module.install(tree)
            self.assertEqual(first, (platform.read_bytes(), move.read_bytes()))
            load('make_bootstrap').build(tree, Path(td) / 'out')
            with tarfile.open(Path(td) / 'out/umi-sysupgrade-bootstrap-EXPERIMENTAL.tar.gz') as tar:
                script = tar.extractfile('install.sh').read()
            self.assertIn(hashlib.sha256(original.encode()).hexdigest().encode(), script)
            self.assertNotIn(b'@ORIGINAL@', script)
            subprocess.run(['sh', '-n'], input=script, check=True)

    def test_builder_real_ext4_and_fwtool_roundtrip(self):
        trees = (ROOT / 'work/openwrt', ROOT / 'openwrt_source_code')
        fwtool = shutil.which('fwtool') or next(
            (path for tree in trees if (path := tree / 'staging_dir/host/bin/fwtool').is_file()),
            None,
        )
        if fwtool is None or not (shutil.which('mke2fs') and shutil.which('debugfs')):
            self.skipTest('integration test needs mke2fs/debugfs and locally built fwtool')
        builder = load('make_sysupgrade')
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td); rootfs = path / 'root.ext4'
            with rootfs.open('wb') as f:
                f.truncate(256 * 1024**2)
            subprocess.run(['mke2fs', '-q', '-t', 'ext4', '-b', '4096', '-F', str(rootfs)], check=True, capture_output=True)
            platform = path / 'platform.sh'; platform.write_text('# BEGIN UMI SYSUPGRADE V1\n')
            move = path / 'move'; move.write_text('# UMI backup lives on p2\n')
            commands = '\n'.join(['mkdir /usr', 'mkdir /usr/libexec', 'mkdir /lib', 'mkdir /sbin',
                'mkdir /lib/upgrade', 'mkdir /lib/preinit', 'mkdir /etc',
                f'write "{ENGINE}" /usr/libexec/umi-sysupgrade',
                'set_inode_field /usr/libexec/umi-sysupgrade mode 0100755',
                f'write {platform} /lib/upgrade/platform.sh',
                f'write {move} /lib/preinit/79_move_config'])
            subprocess.run(['debugfs', '-w', str(rootfs)], input=commands, text=True, check=True, capture_output=True)
            kernel = path / 'kernel'; kernel.write_bytes(self.kernel)
            dtb = path / 'dtb'
            subprocess.run(['dtc', '-I', 'dts', '-O', 'dtb', '-o', dtb],
                           input=b'/dts-v1/; / { compatible = "umi,um3568m2", "rockchip,rk3568"; };\n',
                           check=True)
            boot = bytearray(64); boot[:4] = b'\x27\x05\x19\x56'; boot[30] = 6
            bootscript = path / 'boot.scr'; bootscript.write_bytes(boot)
            output = path / 'upgrade.tar'
            inputs = SimpleNamespace(kernel=kernel, dtb=dtb, root_ext4=rootfs,
                boot_script=bootscript, fwtool=fwtool, output=output)
            def edit(command):
                subprocess.run(['debugfs', '-w', '-R', command, rootfs], check=True, capture_output=True)
            def reject(message):
                with self.assertRaisesRegex(ValueError, message):
                    builder.make_bundle(inputs)
                self.assertFalse(output.exists())
                result = self.shell('STAGE=$1; umi_verify_root', path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
            reject('/sbin/init')
            edit(f'write "{platform}" /sbin/procd')
            edit('symlink /sbin/init /sbin/procd')
            edit('set_inode_field /sbin/procd mode 0100644')
            reject('/sbin/procd')
            edit('set_inode_field /sbin/procd mode 0100755')
            edit('set_inode_field /usr/libexec/umi-sysupgrade mode 0100644')
            reject('/usr/libexec/umi-sysupgrade')
            edit('set_inode_field /usr/libexec/umi-sysupgrade mode 0100755')
            for flag in ('umi-expand-emmc.pending', 'umi-sysupgrade-experimental'):
                edit(f'write "{platform}" /etc/{flag}')
                reject(flag)
                edit(f'rm /etc/{flag}')
            builder.make_bundle(inputs)
            meta = path / 'meta.json'
            subprocess.run([str(fwtool), '-i', str(meta), str(output)], check=True)
            import json
            metadata = json.loads(meta.read_text())
            self.assertEqual(metadata['compat_version'], '2.0')
            self.assertEqual(metadata['supported_devices'], [])
            self.assertEqual(metadata['new_supported_devices'], ['umi,um3568m2'])
            stage = path / 'stage'; stage.mkdir()
            result = self.shell('STAGE=$1; umi_unpack "$2"; umi_verify_root', stage, output)
            self.assertEqual(result.returncode, 0, result.stderr)
            # Prevent accidental reuse of an old output with new inputs.
            with self.assertRaises(ValueError):
                builder.make_bundle(SimpleNamespace(kernel=kernel, dtb=dtb, root_ext4=rootfs,
                    boot_script=bootscript, fwtool=fwtool, output=output))

    def test_bad_image_cannot_be_forced(self):
        module = load('install_sysupgrade')
        text = ''.join(f'platform_{name}() {{ return 0; }}\n' for name in ['check_image', 'do_upgrade', 'copy_config'])
        patched = module.patch_platform(text).replace('/usr/libexec/umi-sysupgrade check', 'false')
        result = subprocess.run(['sh', '-c', 'board_name() { echo umi,um3568m2; };\n' + patched + '\nplatform_check_image fake'])
        self.assertEqual(result.returncode, 74)

    def test_profile_preserves_packages_and_detects_drops(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            cfg = Path(td) / '.config'
            cfg.write_text('CONFIG_PACKAGE_luci-app-openclash=y\n# CONFIG_PACKAGE_kmod-dummy is not set\n')
            command = ['python3', str(ROOT / 'scripts/config_profile.py')]
            profile = ROOT / 'configs/modules-router.config'
            subprocess.run(command + ['merge', str(cfg), str(profile)], check=True)
            self.assertIn('CONFIG_PACKAGE_luci-app-openclash=y', cfg.read_text())
            subprocess.run(command + ['verify', str(cfg), str(profile)], check=True, capture_output=True)
            cfg.write_text(cfg.read_text().replace('CONFIG_PACKAGE_kmod-dummy=y', 'CONFIG_PACKAGE_kmod-dummy=m'))
            self.assertNotEqual(subprocess.run(command + ['verify', str(cfg), str(profile)], capture_output=True).returncode, 0)

    def test_backup_traversal_rejected(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td); backup = path / 'backup.tgz'
            with tarfile.open(backup, 'w:gz') as tar:
                info = tarfile.TarInfo('../escape'); info.size = 1
                tar.addfile(info, io.BytesIO(b'x'))
            result = self.shell('STAGE=$1; umi_backup_check "$2"', path, backup)
            self.assertNotEqual(result.returncode, 0)
            with tarfile.open(backup, 'w:gz') as tar:
                tar.addfile(tarfile.TarInfo('./etc/umi-expand-emmc.pending'))
            result = self.shell('STAGE=$1; umi_backup_check "$2"', path, backup)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('pending eMMC', result.stderr)
            for member in ['etc//umi-expand-emmc.pending', 'etc/./umi-expand-emmc.pending',
                           'root/umi-sysupgrade-migration/ready', 'etc/uci-defaults/99-umi-final']:
                with tarfile.open(backup, 'w:gz') as tar:
                    tar.addfile(tarfile.TarInfo(member))
                result = self.shell('STAGE=$1; declare -A M=([root_free_bytes]=134217728); umi_backup_check "$2"', path, backup)
                self.assertNotEqual(result.returncode, 0, member)

    def test_service_state_restored_and_legacy_reset_removed(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            root = Path(td) / 'root'
            for name in ['init.d', 'rc.d', 'uci-defaults']:
                (root / 'etc' / name).mkdir(parents=True)
            for name in ['adguardhome', 'openclash']:
                (root / 'etc/init.d' / name).touch()
                (root / 'etc/rc.d' / ('S99' + name)).symlink_to('../init.d/' + name)
            reset = root / 'etc/uci-defaults/99-umi-final'; reset.write_text('reset settings')
            state = Path(td) / 'services'
            state.write_text('UMI-SERVICE-STATE-1\nservice adguardhome\nlink S19adguardhome\nlink K89adguardhome\nservice openclash\n')
            result = self.shell('umi_restore_services "$1" "$2"', state, root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(os.readlink(root / 'etc/rc.d/S19adguardhome'), '../init.d/adguardhome')
            self.assertFalse((root / 'etc/rc.d/S99openclash').exists())
            self.assertFalse((root / 'etc/rc.d/S99adguardhome').exists())
            self.assertFalse(reset.exists())

    def test_preservation_requires_startup_and_backup_cleanup(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            state = Path(td) / 'state'
            for service in ('boot', 'done'):
                for links in ('', f'link K95{service}\n'):
                    state.write_text(f'UMI-SERVICE-STATE-1\nservice {service}\n' + links)
                    result = self.shell('umi_services_check "$1"', state)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f'disabled {service} service', result.stderr)
            state.write_text('UMI-SERVICE-STATE-1\nservice boot\nlink S10boot\nservice done\nlink S95done\n')
            self.assertEqual(self.shell('umi_services_check "$1"', state).returncode, 0)

    def test_service_state_rejects_path_injection(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            state = Path(td) / 'state'
            state.write_text('UMI-SERVICE-STATE-1\nservice ../../etc\n')
            self.assertNotEqual(self.shell('umi_services_check "$1"', state).returncode, 0)

    def test_missing_preflight_or_changed_mbr_never_writes_p2(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            stage = Path(td)
            (stage / 'disk').write_bytes(b'new' + bytes(509))
            (stage / 'mbr.before').write_bytes(b'old' + bytes(509))
            (stage / 'p2').write_bytes(b'old-rootfs')
            (stage / 'root.ext4').write_bytes(b'new-rootfs')
            code = r'''
STAGE=$1; DISK="$STAGE/disk"; P2="$STAGE/p2"; UPGRADE_BACKUP=
declare -A M=([root_sha256]=$(umi_hash "$STAGE/root.ext4"))
cat() { echo 999:999; }
mount() { return 1; }
'''
            for state, error in [('', 'must pass preflight'), ('ROOT_VERIFIED=${M[root_sha256]}', 'MBR changed')]:
                result = self.shell(code + state + '\numi_write', stage)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)
                self.assertEqual((stage / 'p2').read_bytes(), b'old-rootfs')

    def test_regular_file_write_preserves_mbr_and_boot_script(self):
        with tempfile.TemporaryDirectory(dir=self.base) as td:
            path = Path(td); stage = path / 'stage'; stage.mkdir()
            archive = path / 'image.tar'; self.archive(archive)
            disk = path / 'disk'; disk.write_bytes(b'MBR protected' + b'\0' * 512)
            p2 = path / 'p2'; p2.touch()
            boot = stage / 'boot'; boot.mkdir(); (boot / 'boot.scr').write_bytes(b'boot')
            newroot = stage / 'root'; (newroot / 'sbin').mkdir(parents=True)
            (newroot / 'usr/libexec').mkdir(parents=True); (newroot / 'etc').mkdir()
            (newroot / 'sbin/init').symlink_to('/sbin/procd')
            for f in [newroot / 'sbin/procd', newroot / 'usr/libexec/umi-sysupgrade']:
                f.write_text('#!/bin/sh\n'); f.chmod(0o755)
            with tarfile.open(path / 'backup.tgz', 'w:gz') as tar:
                info = tarfile.TarInfo('etc/config/network'); info.size = 4
                tar.addfile(info, io.BytesIO(b'test'))
            state = path / 'services'; state.write_text('UMI-SERVICE-STATE-1\n')
            # Explicit mocks for the write function only. Production main/device checks
            # do not expose a test mode and require real eMMC block devices.
            code = r'''
STAGE=$1; DISK=$2; P1=unused; P2=$3; UPGRADE_BACKUP=$4; SERVICE_STATE=$6
umi_unpack "$5"
# The sparse synthetic filesystem tests byte writes only. A separate test
# runs the real filesystem preflight against valid and invalid ext4.
ROOT_VERIFIED=${M[root_sha256]}
head -c 512 "$DISK" > "$STAGE/mbr.before"
cat() { if [[ "$1" = /sys/class/block/*/dev ]]; then echo '999:999'; else command cat "$@"; fi; }
mount() { :; }; umount() { :; }; e2fsck() { :; }; resize2fs() { :; }; sync() { :; }
cp() { if [[ "$1" = /etc/umi-sysupgrade-experimental ]]; then echo I-accept-no-rollback > "$2"; else command cp "$@"; fi; }
umi_write
'''
            result = self.shell(code, stage, disk, p2, path / 'backup.tgz', archive, state)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(disk.read_bytes(), b'MBR protected' + b'\0' * 512)
            self.assertEqual((boot / 'boot.scr').read_bytes(), b'boot')
            self.assertEqual((boot / 'kernel.img').read_bytes(), self.kernel)
            self.assertEqual((newroot / 'sysupgrade.tgz').read_bytes(), (path / 'backup.tgz').read_bytes())
            (boot / 'kernel.img').write_bytes(b'old-kernel')
            failed = code.replace('umi_write\n', 'UPGRADE_BACKUP=; printf bad > "$STAGE/root.ext4"; umi_write\n')
            p2.write_bytes(b'must not overwrite')
            result = self.shell(failed, stage, disk, p2, path / 'backup.tgz', archive, state)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(p2.read_bytes(), b'must not overwrite')
            self.assertIn('rootfs changed after preflight', result.stderr)
            self.assertEqual((boot / 'kernel.img').read_bytes(), b'old-kernel')
            self.assertEqual(disk.read_bytes(), b'MBR protected' + b'\0' * 512)


if __name__ == '__main__':
    unittest.main()
