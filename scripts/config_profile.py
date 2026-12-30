#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Merge explicit profiles, or fail if defconfig silently dropped selections."""
import argparse
import re
from pathlib import Path


def selections(path):
    result = {}
    for line in Path(path).read_text().splitlines():
        match = re.fullmatch(r'(CONFIG_\w[\w-]*)=(.*)', line)
        disabled = re.fullmatch(r'# (CONFIG_\w[\w-]*) is not set', line)
        if match:
            result[match[1]] = line
        elif disabled:
            result[disabled[1]] = line
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['merge', 'verify'])
    p.add_argument('config', type=Path)
    p.add_argument('profiles', nargs='+', type=Path)
    args = p.parse_args()
    wanted = {}
    for profile in args.profiles:
        wanted.update(selections(profile))
    if args.mode == 'merge':
        existing = selections(args.config)
        existing.update(wanted)
        args.config.write_text('\n'.join(existing.values()) + '\n')
    else:
        actual = selections(args.config)
        missing = [line for key, line in wanted.items() if actual.get(key) != line]
        if missing:
            raise SystemExit('defconfig dropped or changed required selections:\n' + '\n'.join(missing))
        print(f'PASS: {len(wanted)} required profile selections retained')


if __name__ == '__main__':
    main()
