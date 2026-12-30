#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Inventory first-boot scripts for manual migration review; no execution."""
import argparse
import json
import re
import tempfile
from pathlib import Path
from build_artifacts import digest, run


def audit(root, output):
    with tempfile.TemporaryDirectory(prefix='umi-defaults-audit-') as td:
        run('debugfs', '-R', 'rdump /etc/uci-defaults ' + td, root)
        directory = Path(td) / 'uci-defaults'
        if not directory.is_dir():
            raise ValueError('could not inspect first-boot defaults')
        records = []
        for path in sorted(directory.iterdir()):
            if path.is_symlink():
                records.append({'name': path.name, 'symlink': str(path.readlink()), 'review_required': True})
                continue
            if not path.is_file():
                continue
            lines = path.read_text(errors='replace').splitlines()
            matches = [number for number, line in enumerate(lines, 1)
                       if re.search(r'\buci\b|/etc/init\.d/|\b(enable|disable)\b|/etc/config/', line)]
            records.append({'name': path.name, 'sha256': digest(path),
                            'configuration_or_service_lines': matches,
                            'review_required': bool(matches),
                            'skipped_when_preserving_config': path.name == '99-umi-final'})
    output.write_text(json.dumps({'scope': 'Heuristic inventory, not proof of safe migration; scripts are not executed.',
                                  'scripts': records}, indent=2) + '\n')
    print(f'First-boot inventory: {len(records)} scripts in {output}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    audit(args.root, args.output)
