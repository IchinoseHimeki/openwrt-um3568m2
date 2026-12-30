# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Real filesystem fixtures; repair must not conceal unrelated corruption."""
import importlib
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
ext4 = importlib.import_module('normalize_ext4')


class Ext4NormalizationTests(unittest.TestCase):
    def fixture(self, directory, padding=False):
        root = Path(directory) / 'root.ext4'
        with root.open('wb') as stream:
            stream.truncate(16 * 1024 * 1024)
        subprocess.run(['mkfs.ext4', '-q', '-F', '-b', '4096', '-N', '1024',
                        '-O', '^64bit,^metadata_csum', root], check=True, capture_output=True)
        payload = Path(directory) / 'payload'
        payload.write_text('preserve this file\n')
        self.edit(root, 'write ' + str(payload) + ' /payload')
        if padding:
            with root.open('r+b') as stream:
                stream.seek(1024 + 40)
                inodes = struct.unpack('<I', stream.read(4))[0]
                stream.seek(4096 + 4)
                bitmap = struct.unpack('<I', stream.read(4))[0]
                stream.seek(bitmap * 4096 + inodes // 8)
                stream.write(bytes(4096 - inodes // 8))
        return root

    def edit(self, root, command):
        subprocess.run(['debugfs', '-w', '-R', command, root], check=True, capture_output=True)

    def test_padding_repair_preserves_source_and_file_data(self):
        with tempfile.TemporaryDirectory() as td:
            source = self.fixture(td, padding=True)
            checksum = ext4.digest(source)
            target = Path(td) / 'fixed.ext4'
            report = ext4.normalize(source, target)
            self.assertEqual(report['checks'], {'original-check': 4, 'repair': 1, 'final-check': 0})
            self.assertEqual(ext4.digest(source), checksum)
            self.assertEqual(subprocess.check_output(['debugfs', '-R', 'cat /payload', target],
                                                     stderr=subprocess.DEVNULL), b'preserve this file\n')
            # Post-repair data alteration must fail even if ordinary fsck would pass.
            corrupt = Path(td) / 'corrupt.ext4'
            shutil.copyfile(target, corrupt)
            self.edit(corrupt, 'set_inode_field /payload uid 1234')
            with self.assertRaisesRegex(ValueError, 'unexpected filesystem change'):
                ext4.check_changes(source, corrupt)

    def test_unrelated_fsck_errors_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            source = self.fixture(td, padding=True)
            self.edit(source, 'set_inode_field /payload links_count 7')
            target = Path(td) / 'fixed.ext4'
            with self.assertRaisesRegex(ValueError, 'root[.]ext4 check failed'):
                ext4.normalize(source, target)
            self.assertFalse(target.exists())

    def test_clean_image_is_byte_identical_and_existing_output_refused(self):
        with tempfile.TemporaryDirectory() as td:
            source = self.fixture(td)
            target = Path(td) / 'copy.ext4'
            self.assertEqual(ext4.normalize(source, target)['changed_blocks'], [])
            self.assertEqual(ext4.digest(source), ext4.digest(target))
            with self.assertRaisesRegex(ValueError, 'new output'):
                ext4.normalize(source, target)
