# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
import gzip
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'scripts'))
from assemble_bundled_image import assemble
from image_layout import layout, range_hash
from verify_image import verify_image
from build_artifacts import digest, run
from extract_boot_template import extract, extract_vendor_zip, VENDOR_MEMBER


MIB = 1024**2


class BundledBootTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        work = Path(temp.name)
        payload = work / 'boot-files'
        payload.mkdir()
        (payload / 'boot.scr').write_bytes(b'test boot script')
        (payload / 'kernel.img').write_bytes(b'old kernel')
        dts = work / 'board.dts'
        dts.write_text('/dts-v1/; / { compatible = "umi,um3568m2", "rockchip,rk3568"; };\n')
        run('dtc', '-I', 'dts', '-O', 'dtb', '-o', payload / 'rockchip.dtb', dts)
        cls.source_dtb = payload / 'rockchip.dtb'
        boot = work / 'boot.ext4'
        run('mke2fs', '-q', '-t', 'ext4', '-b', '4096', '-O', '^64bit,^metadata_csum',
            '-d', payload, boot, '8192')
        image = work / 'base.img'
        cls.image = image
        mbr = bytearray(512)
        mbr[510:512] = b'\x55\xaa'
        struct.pack_into('<I', mbr, 440, 0x5452574f)
        for offset, start, size in [(446, 65536, 65536), (462, 196608, 16384)]:
            mbr[offset + 4] = 0x83
            struct.pack_into('<II', mbr, offset + 8, start, size)
        with image.open('wb') as stream:
            stream.truncate(104 * MIB)
            stream.write(mbr)
            stream.write(b'test SPL/U-Boot region')
            stream.seek(32 * MIB)
            stream.write(boot.read_bytes())
        cls.assets = work / 'assets'
        extract(image, cls.assets, with_dts=True)

    def test_import_vendor_zip_with_boot_bitmap_padding(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            data = bytearray(self.image.read_bytes())
            start = 32 * MIB
            inodes = struct.unpack_from('<I', data, start + 1024 + 40)[0]
            bitmap = struct.unpack_from('<I', data, start + 4096 + 4)[0]
            data[start + bitmap * 4096 + inodes // 8] = 0
            archive = work / 'vendor.zip'
            with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
                z.writestr('other.img', b'unrelated image')
                z.writestr(VENDOR_MEMBER, data)
            assets = work / 'assets'
            with self.assertRaisesRegex(ValueError, 'ZIP SHA256 mismatch'):
                extract_vendor_zip(archive, assets)
            self.assertFalse(assets.exists())
            before = digest(archive)
            with patch('extract_boot_template.VENDOR_ZIP_SHA256', before):
                extract_vendor_zip(archive, assets)
            self.assertEqual(digest(archive), before)
            self.assertEqual((assets / 'boot.scr').read_bytes(), b'test boot script')
            self.assertEqual((assets / 'rk3568-umi-um3568m2.dts').read_bytes(),
                             (self.assets / 'rk3568-umi-um3568m2.dts').read_bytes())
            self.assertEqual(set(work.iterdir()), {archive, assets})

    def test_bundled_checksums(self):
        assets = self.assets
        manifest = json.loads((assets / 'manifest.json').read_text())
        for name, expected in manifest['files'].items():
            self.assertEqual(digest(assets / name), expected)
        self.assertEqual(manifest['source_dtb_sha256'], digest(self.source_dtb))
        imported_dts = assets / 'rk3568-umi-um3568m2.dts'
        self.assertIn('umi,um3568m2', imported_dts.read_text())
        with gzip.open(assets / 'boot-template.bin.gz', 'rb') as stream:
            header = stream.read(512)
        self.assertEqual(header[510:512], b'\x55\xaa')
        self.assertEqual(struct.unpack_from('<I', header, 440)[0], 0x5452574f)

    def test_assemble_and_keep_vendor_boot(self):
        assets = self.assets
        with tempfile.TemporaryDirectory() as td:
            temp = Path(td)
            kernel = bytearray(4096)
            kernel[56:60] = b'ARM\x64'
            (temp / 'kernel.img').write_bytes(kernel)
            (temp / 'rockchip.dtb').write_bytes(self.source_dtb.read_bytes())
            payload = temp / 'init'
            payload.write_bytes(b'init')
            net = temp / '02_network'
            net.write_bytes((PROJECT / 'board/fragments/02_network.fragment').read_bytes())
            subprocess.run(['mke2fs', '-q', '-t', 'ext4', '-b', '4096',
                            str(temp / 'root.ext4'), '2048'], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            cmds = ['mkdir /sbin', 'mkdir /lib', 'mkdir /lib/netifd', 'mkdir /etc', 'mkdir /etc/board.d',
                    f'write {payload} /sbin/procd', 'set_inode_field /sbin/procd mode 0100755',
                    'symlink /sbin/init procd', f'write {payload} /lib/netifd/ppp-up',
                    'set_inode_field /lib/netifd/ppp-up uid 0', 'set_inode_field /lib/netifd/ppp-up gid 0',
                    f'write {net} /etc/board.d/02_network']
            subprocess.run(['debugfs', '-w', str(temp / 'root.ext4')], input='\n'.join(cmds)+'\n',
                           text=True, check=True, capture_output=True)
            output = temp / 'disk.img'
            sums = temp / 'SHA256SUMS'
            sums.write_text('incorrect\n')
            with self.assertRaisesRegex(ValueError, 'component checksums'):
                assemble(temp, assets, output)
            self.assertFalse(output.exists())
            sums.write_text(''.join(f'{digest(temp / name)}  {name}\n'
                                    for name in ('kernel.img', 'rockchip.dtb', 'root.ext4')))
            assemble(temp, assets, output)
            verify_image(output)
            self.assertEqual(layout(output)[1]['size'], 16384)
            with gzip.open(assets / 'boot-template.bin.gz', 'rb') as src:
                expected = src.read(32 * 1024**2)
            with output.open('rb') as src:
                actual = src.read(32 * 1024**2)
            offset = 446 + 16 + 12
            self.assertEqual(actual[:offset], expected[:offset])
            self.assertEqual(actual[offset + 4:], expected[offset + 4:])
            self.assertEqual(range_hash(output, 96 * 1024**2, 8 * 1024**2), digest(temp / 'root.ext4'))
            manifest = json.loads(output.with_suffix('.img.json').read_text())
            self.assertEqual(manifest['image_sha256'], digest(output))
            self.assertEqual(manifest['inputs']['root.ext4'], digest(temp / 'root.ext4'))
            self.assertEqual(output.with_suffix('.img.sha256').read_text(),
                             f"{manifest['image_sha256']}  disk.img\n")
            with self.assertRaises(ValueError):
                assemble(temp, assets, output)
            manifest['inputs']['root.ext4'] = '0' * 64
            output.with_suffix('.img.json').write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, 'assembly record mismatch'):
                verify_image(output)


if __name__ == '__main__':
    unittest.main()
