#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Execute the migration installer against a path-rewritten fixture, never /etc."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='umi-bootstrap-test-')
        self.base = Path(self.temp.name)
        self.device = self.base / 'device'
        self.kit = self.base / 'kit'; self.kit.mkdir()
        for directory in ('etc', 'root', 'lib/upgrade', 'lib/preinit', 'tmp/sysinfo', 'usr/libexec'):
            (self.device / directory).mkdir(parents=True, exist_ok=True)
        (self.device / 'tmp/sysinfo/board_name').write_text('umi,um3568m2\n')
        self.platform = self.device / 'lib/upgrade/platform.sh'; self.platform.write_text('original\n')
        (self.device / 'lib/preinit/79_move_config').write_text('stock\n')
        (self.kit / 'platform.sh').write_text('patched\n')
        (self.kit / 'umi-sysupgrade').write_text('engine\n')
        self.compat = self.device / 'compat'; self.compat.write_text('1.0\n')
        script = (PROJECT / 'board/fragments/sysupgrade-bootstrap.sh').read_text()
        for token, data in [('ORIGINAL', b'original\n'), ('PATCHED', b'patched\n'), ('ENGINE', b'engine\n')]:
            script = script.replace('@' + token + '@', hashlib.sha256(data).hexdigest())
        for prefix in ('/root/', '/lib/', '/etc/', '/usr/libexec', '/tmp/sysinfo/', '/tmp/umi-sysupgrade'):
            script = script.replace(prefix, str(self.device) + prefix)
        self.script = script
        self.stub = '''id() { echo 0; }
sync() { :; }
uci() {
    if [ "$1" = -q ]; then shift; fi
    case "$1" in
        get) cat "$FIXTURE/compat" 2>/dev/null ;;
        set) printf '%s\\n' "${2#*=}" > "$FIXTURE/compat" ;;
        delete) rm -f "$FIXTURE/compat" ;;
        commit) if [ -f "$FIXTURE/fail-commit" ]; then rm "$FIXTURE/fail-commit"; return 1; fi ;;
        *) return 1 ;;
    esac
}
'''

    def tearDown(self):
        self.temp.cleanup()

    def run_kit(self, mode):
        env = {**os.environ, 'FIXTURE': str(self.device)}
        return subprocess.run(['sh', '-c', self.stub + self.script, str(self.kit / 'install.sh'), mode],
                              env=env, text=True, capture_output=True)

    def test_check_install_idempotence_and_restore(self):
        result = self.run_kit('--check')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.device / 'root/umi-sysupgrade-migration').exists())
        self.assertEqual(self.platform.read_text(), 'original\n')
        for _ in range(2):
            result = self.run_kit('--acknowledge-no-rollback')
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.compat.read_text(), '2.0\n')
        result = self.run_kit('--rollback')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.platform.read_text(), 'original\n')
        self.assertEqual(self.compat.read_text(), '1.0\n')
        self.assertFalse((self.device / 'usr/libexec/umi-sysupgrade').exists())
        self.assertFalse((self.device / 'etc/umi-sysupgrade-experimental').exists())

    def test_failed_install_restores_missing_compat_and_existing_engine(self):
        self.compat.unlink()
        engine = self.device / 'usr/libexec/umi-sysupgrade'; engine.write_text('prior-engine')
        (self.device / 'fail-commit').touch()
        result = self.run_kit('--acknowledge-no-rollback')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.platform.read_text(), 'original\n')
        self.assertEqual(engine.read_text(), 'prior-engine')
        self.assertFalse(self.compat.exists())
        self.assertFalse((self.device / 'etc/umi-sysupgrade-experimental').exists())

    def test_refuse_unknown_platform_and_post_flash_rollback(self):
        self.platform.write_text('unknown')
        self.assertNotEqual(self.run_kit('--acknowledge-no-rollback').returncode, 0)
        self.assertEqual(self.platform.read_text(), 'unknown')
        self.platform.write_text('original\n')
        self.assertEqual(self.run_kit('--acknowledge-no-rollback').returncode, 0)
        (self.device / 'lib/preinit/79_move_config').write_text('# UMI backup lives on p2\n')
        self.assertNotEqual(self.run_kit('--rollback').returncode, 0)
        self.assertEqual(self.platform.read_text(), 'patched\n')

    def preinstall(self):
        self.platform.write_text('patched\n')
        (self.device / 'lib/preinit/79_move_config').write_text('# UMI backup lives on p2\n')
        engine = self.device / 'usr/libexec/umi-sysupgrade'
        engine.write_text('engine\n')
        engine.chmod(0o755)
        return engine

    def test_preinstalled_opt_in_is_explicit_and_reversible(self):
        engine = self.preinstall()
        marker = self.device / 'etc/umi-sysupgrade-experimental'
        before = (self.platform.stat().st_ino, engine.stat().st_ino)
        check = self.run_kit('--check')
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn('locked', check.stdout)
        self.assertFalse(marker.exists())
        for _ in range(2):
            result = self.run_kit('--acknowledge-no-rollback')
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(marker.read_text(), 'I-accept-no-rollback\n')
        self.assertEqual(self.compat.read_text(), '2.0\n')
        result = self.run_kit('--rollback')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(self.compat.read_text(), '1.0\n')
        self.assertEqual((self.platform.stat().st_ino, engine.stat().st_ino), before)

    def test_preinstalled_failed_enable_remains_locked_and_can_retry(self):
        self.preinstall()
        (self.device / 'fail-commit').touch()
        result = self.run_kit('--acknowledge-no-rollback')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.device / 'etc/umi-sysupgrade-experimental').exists())
        self.assertEqual(self.compat.read_text(), '1.0\n')
        self.assertEqual(self.run_kit('--acknowledge-no-rollback').returncode, 0)

    def previous_installation(self, release='9e10843'):
        engine = self.preinstall()
        if release == 'da1bfc2':
            # Only the updater changed since this release.
            engine.write_text('recent engine\n')
        else:
            self.platform.write_text('previous platform\n')
            engine.write_text('previous engine\n')
        # Substitute hashes only in this generated fixture. Production pins
        # the actual historical files, never a version string or prefix.
        import re
        for name, data in [('previous_base', b'original\n'), ('previous_platform', b'previous platform\n'),
                           ('previous_engine', b'previous engine\n'), ('recent_platform', b'patched\n'),
                           ('recent_engine', b'recent engine\n')]:
            self.script, count = re.subn(rf'(?m)^{name}=[0-9a-f]{{64}}$',
                                         name + '=' + hashlib.sha256(data).hexdigest(), self.script)
            self.assertEqual(count, 1)
        return engine

    def test_recent_locked_updater_migrates_and_restores_with_same_platform(self):
        engine = self.previous_installation('da1bfc2')
        marker = self.device / 'etc/umi-sysupgrade-experimental'
        check = self.run_kit('--check')
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn('da1bfc2', check.stdout)
        self.assertFalse(marker.exists())
        self.assertEqual(engine.read_text(), 'recent engine\n')
        result = self.run_kit('--acknowledge-no-rollback')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(engine.read_text(), 'engine\n')
        self.assertEqual(marker.read_text(), 'I-accept-no-rollback\n')
        state = self.device / 'root/umi-sysupgrade-migration'
        # Another known-good pair is still the wrong backup for this device.
        (state / 'platform.sh').write_text('previous platform\n')
        (state / 'engine').write_text('previous engine\n')
        self.assertNotEqual(self.run_kit('--rollback').returncode, 0)
        self.assertTrue(marker.exists())
        (state / 'platform.sh').write_text('patched\n')
        (state / 'engine').write_text('recent engine\n')
        result = self.run_kit('--rollback')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.platform.read_text(), 'patched\n')
        self.assertEqual(engine.read_text(), 'recent engine\n')
        self.assertEqual(self.compat.read_text(), '1.0\n')
        self.assertFalse(marker.exists())

    def test_recent_updater_requires_exact_pair_and_locked_state(self):
        engine = self.previous_installation('da1bfc2')
        marker = self.device / 'etc/umi-sysupgrade-experimental'
        marker.write_text('I-accept-no-rollback\n')
        self.assertNotEqual(self.run_kit('--acknowledge-no-rollback').returncode, 0)
        marker.unlink()
        for platform, updater in [('previous platform\n', 'recent engine\n'),
                                  ('patched\n', 'previous engine\n'), ('patched\n', 'unknown\n')]:
            self.platform.write_text(platform)
            engine.write_text(updater)
            for mode in ('--check', '--acknowledge-no-rollback'):
                self.assertNotEqual(self.run_kit(mode).returncode, 0)
                self.assertFalse(marker.exists())
                self.assertFalse((self.device / 'root/umi-sysupgrade-migration').exists())

    def test_previous_locked_release_can_migrate_and_restore_only_verified_files(self):
        engine = self.previous_installation()
        marker = self.device / 'etc/umi-sysupgrade-experimental'
        check = self.run_kit('--check')
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn('9e10843', check.stdout)
        self.assertFalse(marker.exists())
        self.assertEqual(engine.read_text(), 'previous engine\n')
        (self.device / 'fail-commit').touch()
        self.assertNotEqual(self.run_kit('--acknowledge-no-rollback').returncode, 0)
        self.assertEqual(self.platform.read_text(), 'previous platform\n')
        self.assertEqual(engine.read_text(), 'previous engine\n')
        self.assertFalse(marker.exists())
        result = self.run_kit('--acknowledge-no-rollback')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(engine.read_text(), 'engine\n')
        self.assertEqual(self.platform.read_text(), 'patched\n')
        saved = self.device / 'root/umi-sysupgrade-migration/engine'
        saved.write_text('unknown\n')
        self.assertNotEqual(self.run_kit('--rollback').returncode, 0)
        self.assertEqual(engine.read_text(), 'engine\n')
        saved.write_text('previous engine\n')
        result = self.run_kit('--rollback')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.platform.read_text(), 'previous platform\n')
        self.assertEqual(engine.read_text(), 'previous engine\n')
        self.assertEqual(self.compat.read_text(), '1.0\n')
        self.assertFalse(marker.exists())

    def test_previous_unlocked_or_modified_release_is_rejected(self):
        engine = self.previous_installation()
        marker = self.device / 'etc/umi-sysupgrade-experimental'
        marker.write_text('I-accept-no-rollback\n')
        self.assertNotEqual(self.run_kit('--check').returncode, 0)
        self.assertNotEqual(self.run_kit('--acknowledge-no-rollback').returncode, 0)
        marker.unlink()
        engine.write_text('modified previous engine\n')
        self.assertNotEqual(self.run_kit('--check').returncode, 0)
        self.assertNotEqual(self.run_kit('--acknowledge-no-rollback').returncode, 0)
        self.assertEqual(self.platform.read_text(), 'previous platform\n')
        self.assertFalse(marker.exists())

    def test_preinstalled_reject_incomplete_state_during_check_and_install(self):
        engine = self.preinstall()
        def reject():
            for mode in ['--check', '--acknowledge-no-rollback']:
                self.assertNotEqual(self.run_kit(mode).returncode, 0)
                self.assertFalse((self.device / 'root/umi-sysupgrade-migration').exists())
        for name in ['etc/umi-expand-emmc.pending', 'tmp/umi-sysupgrade.lock', 'tmp/umi-sysupgrade-services',
                     'etc/umi-sysupgrade-experimental']:
            token = self.device / name
            token.touch()
            reject()
            token.unlink()
        engine.chmod(0o644)
        reject()
        engine.chmod(0o755)
        engine.write_text('different version\n')
        reject()
        engine.write_text('engine\n')
        (self.device / 'lib/preinit/79_move_config').write_text('stock\n')
        reject()


if __name__ == '__main__':
    unittest.main()
