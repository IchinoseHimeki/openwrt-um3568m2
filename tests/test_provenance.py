#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
import importlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'scripts'))
provenance = importlib.import_module('build_provenance')


class ProvenanceTests(unittest.TestCase):
    def git(self, tree, *args):
        return subprocess.run(['git', '-C', str(tree), *args], check=True, capture_output=True)

    def repo(self, tree):
        tree.mkdir(parents=True)
        self.git(tree, 'init', '-q')
        (tree / 'Makefile').write_text('fixture\n')
        self.git(tree, 'add', 'Makefile')
        # Disposable fixture commits must not access the user's signing agent.
        self.git(tree, '-c', 'commit.gpgsign=false', '-c', 'user.name=Fixture',
                 '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture')

    def test_detect_source_feed_and_config_drift(self):
        with tempfile.TemporaryDirectory(prefix='umi-provenance-test-') as td:
            tree = Path(td) / 'tree'; self.repo(tree)
            feed = tree / 'feeds/packages'; self.repo(feed)
            (tree / 'feeds/packages.tmp').mkdir()
            rev = self.git(feed, 'rev-parse', 'HEAD').stdout.decode().strip()
            (tree / 'feeds.conf.default').write_text(f'src-git packages https://example.invalid/feed^{rev}\n')
            (tree / '.config').write_text('config\n')
            for bad in ('', '^' + '0' * 40):
                (tree / 'feeds.conf.default').write_text(f'src-git packages https://example.invalid/feed{bad}\n')
                with self.assertRaisesRegex(ValueError, 'pinned revision'):
                    provenance.snapshot(tree)
            (tree / 'feeds.conf.default').write_text(f'src-git packages https://example.invalid/feed^{rev}\n')
            self.git(tree, 'add', 'feeds.conf.default')
            self.git(tree, '-c', 'commit.gpgsign=false', '-c', 'user.name=Fixture',
                     '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'pins')
            baseline = provenance.snapshot(tree)
            default = tree / 'feeds.conf.default'
            original = default.read_bytes()
            default.write_bytes(original + b'# drift\n')
            with self.assertRaisesRegex(ValueError, 'pinned upstream'):
                provenance.snapshot(tree)
            default.write_bytes(original)
            (tree / 'files').mkdir()
            (tree / 'files/fixture').write_text('before')
            overlay = provenance.snapshot(tree)
            (tree / 'files/fixture').chmod(0o755)
            self.assertNotEqual(overlay, provenance.snapshot(tree))
            (tree / 'files/fixture').unlink()
            self.assertEqual(provenance.snapshot(tree), baseline)
            (tree / 'package/custom').mkdir(parents=True)
            custom = tree / 'package/custom/Makefile'; custom.write_text('new source\n')
            changed = provenance.snapshot(tree)
            self.assertNotEqual(changed, baseline)
            custom.write_text('different source\n')
            self.assertNotEqual(provenance.snapshot(tree), changed)
            custom.unlink()
            (feed / 'Makefile').write_text('changed feed\n')
            self.assertNotEqual(provenance.snapshot(tree), baseline)
            (feed / 'Makefile').write_text('fixture\n')
            (tree / '.config').write_text('changed config\n')
            self.assertNotEqual(provenance.snapshot(tree), baseline)

    def test_unversioned_feed_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix='umi-provenance-test-') as td:
            tree = Path(td) / 'tree'; self.repo(tree)
            (tree / '.config').write_text('config\n')
            (tree / 'feeds.conf.default').write_text('src-git packages https://example.invalid/feed\n')
            (tree / 'feeds/packages').mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'revision cannot be verified'):
                provenance.snapshot(tree)

    def test_local_source_clones_commits_and_rejects_a_moved_tag(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mirror = root / 'dummy upstream'
            self.repo(mirror)
            feed = mirror / 'feeds/packages'
            self.repo(feed)
            rev = self.git(feed, 'rev-parse', 'HEAD').stdout.decode().strip()
            (mirror / 'feeds.conf.default').write_text(f'src-git packages https://example.invalid/packages^{rev}\n')
            feeds = mirror / 'scripts/feeds'
            feeds.parent.mkdir()
            feeds.write_text("""#!/bin/sh
set -eu
test "$GIT_ALLOW_PROTOCOL" = file
case "$*" in
    'update -a') git clone https://example.invalid/packages feeds/packages ;;
    'install -a') test -f feeds/packages/Makefile ;;
    *) exit 1 ;;
esac
""")
            feeds.chmod(0o755)
            self.git(mirror, 'add', 'scripts', 'feeds.conf.default')
            self.git(mirror, '-c', 'commit.gpgsign=false', '-c', 'user.name=Fixture',
                     '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'feeds')
            self.git(mirror, '-c', 'tag.gpgSign=false', 'tag', 'dummy')
            commit = self.git(mirror, 'rev-parse', 'HEAD').stdout.decode().strip()
            (mirror / 'Makefile').write_text('local edit\n')
            script = '''set -eu
source "$1"
OPENWRT_TAG=dummy
OPENWRT_COMMIT=$2
prepare_local_openwrt "$3" "$4"
'''
            def prepare(directory):
                directory.mkdir()
                return subprocess.run(['bash', '-c', script, 'test', PROJECT / 'scripts/openwrt_source.sh',
                                       commit, mirror, directory], capture_output=True, text=True)
            work = root / 'run'
            result = prepare(work)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((work / 'openwrt/Makefile').read_text(), 'fixture\n')
            self.assertEqual(self.git(work / 'openwrt/feeds/packages', 'rev-parse', 'HEAD').stdout.decode().strip(), rev)
            self.git(mirror, '-c', 'tag.gpgSign=false', 'tag', '-f', 'dummy', 'HEAD~1')
            failed = prepare(root / 'wrong')
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn('Expected an OpenWrt dummy checkout', failed.stderr)


if __name__ == '__main__':
    unittest.main()
