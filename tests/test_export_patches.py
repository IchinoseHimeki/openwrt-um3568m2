# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
from pathlib import Path
import subprocess
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]


def git(tree, *args):
    return subprocess.run(['git', '-C', str(tree), *args], check=True, capture_output=True).stdout


class BoardPatchTests(unittest.TestCase):
    def test_exports_working_files_against_head(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree = root / 'openwrt'
            git(root, 'init', str(tree))
            image_mk = tree / 'target/linux/rockchip/image/armv8.mk'
            image_mk.parent.mkdir(parents=True)
            image_mk.write_text('upstream\n')
            git(tree, 'add', '.')
            git(tree, '-c', 'commit.gpgsign=false', '-c', 'user.name=Test',
                '-c', 'user.email=test@example.invalid', 'commit', '-m', 'Base')

            image_mk.write_text('staged\n')
            git(tree, 'add', '.')
            image_mk.write_text('working tree\n')
            package = tree / 'package/umi-um3568m2-utils/Makefile'
            package.parent.mkdir(parents=True)
            package.write_text('new package\n')
            (tree / 'local.txt').write_text('outside the board patch\n')
            staged = git(tree, 'diff', '--cached')

            patch = root / 'board.patch'
            subprocess.run([str(PROJECT / 'tools/export-patches.sh'), str(tree), str(patch)],
                           check=True, capture_output=True)
            self.assertEqual(git(tree, 'diff', '--cached'), staged)
            self.assertNotIn('local.txt', patch.read_text())

            clean = root / 'clean'
            git(root, 'clone', str(tree), str(clean))
            git(clean, 'apply', str(patch))
            self.assertEqual((clean / image_mk.relative_to(tree)).read_text(), 'working tree\n')
            self.assertEqual((clean / package.relative_to(tree)).read_text(), 'new package\n')
