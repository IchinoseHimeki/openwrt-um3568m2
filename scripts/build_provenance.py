#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Record source revisions/config and reject source drift during a build."""
import argparse
import hashlib
import re
import json
import subprocess
from pathlib import Path
from build_artifacts import digest


def git(path, *args):
    return subprocess.run(['git', '-C', str(path), *args], check=True, capture_output=True).stdout


def repository(path, scopes):
    if not (path / '.git').exists():
        raise ValueError('source revision cannot be verified: ' + str(path))
    diff = git(path, 'diff', '--binary', 'HEAD', '--', *scopes)
    extras = git(path, 'ls-files', '--others', '--exclude-standard', '-z', '--', *scopes)
    files = {}
    for item in extras.decode().split('\0'):
        if not item:
            continue
        file = path / item
        if file.is_symlink():
            files[item] = {'symlink': str(file.readlink())}
        elif file.is_file():
            files[item] = {'sha256': digest(file)}
    return {'commit': git(path, 'rev-parse', 'HEAD').decode().strip(),
            'diff_sha256': hashlib.sha256(diff).hexdigest(), 'untracked_source': files}


def snapshot(tree):
    scopes = ['Makefile', 'rules.mk', 'Config.in', 'include', 'config', 'package',
              'target', 'scripts', 'tools', 'toolchain', 'files']
    report = {'config_sha256': digest(tree / '.config'), 'source': repository(tree, scopes), 'feeds': {}}
    feed_config = tree / 'feeds.conf'
    if not feed_config.exists():
        feed_config = tree / 'feeds.conf.default'
    for line in feed_config.read_text().splitlines():
        fields = line.split()
        if not fields or fields[0].startswith('#'):
            continue
        if len(fields) < 3 or not fields[0].startswith('src-git'):
            raise ValueError('only revisioned Git feeds supported for release provenance')
        feed = tree / 'feeds' / fields[1]
        if feed.name in report['feeds']:
            raise ValueError('duplicate feed: ' + feed.name)
        state = repository(feed, ['.'])
        pin = fields[2].rpartition('^')[2]
        if not re.fullmatch('[0-9a-f]{40}', pin) or state['commit'] != pin:
            raise ValueError('feed is not at its pinned revision: ' + feed.name)
        report['feeds'][feed.name] = state
    if not report['feeds']:
        raise ValueError('no pinned feeds recorded')
    default = tree / 'feeds.conf.default'
    # OpenWrt ignores files/ in Git but includes its contents in every rootfs.
    extras = tree / 'files'
    if extras.is_symlink():
        raise ValueError('release builds require an ordinary files directory')
    overlay = report['root_overlay'] = {}
    for path in sorted(extras.rglob('*')):
        name = str(path.relative_to(tree))
        if path.is_symlink():
            overlay[name] = {'link': str(path.readlink())}
        elif path.is_file():
            overlay[name] = {'mode': path.stat().st_mode, 'sha256': digest(path)}
        elif path.is_dir():
            overlay[name] = {'mode': path.stat().st_mode}
        else:
            raise ValueError('unsupported file in root overlay: ' + name)
    if (default.read_bytes() != git(tree, 'show', 'HEAD:feeds.conf.default') or
            feed_config.read_bytes() != default.read_bytes()):
        raise ValueError('release builds require the pinned upstream feeds.conf.default')
    report['feed_config'] = {name: digest(tree / name) for name in ('feeds.conf', 'feeds.conf.default') if (tree / name).is_file()}
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['record', 'verify'])
    parser.add_argument('tree', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    report = snapshot(args.tree)
    if args.mode == 'verify':
        if report != json.loads(args.output.read_text()):
            raise SystemExit('ERROR: source/feed/config changed during build; refusing release packaging')
        print('PASS: source/feed/config unchanged during build')
    else:
        args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
