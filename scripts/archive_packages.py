#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Archive exact installed APK identities plus ABI-compatible extra kmods."""
import argparse
import base64
import json
import re
import shutil
import tempfile
from pathlib import Path
from build_artifacts import digest, installed_packages, root_cat, run


def apk_info(apk, path):
    # The hash stored INSIDE an APK's info block is not the identity recorded by
    # the installed database. Ask apk to compute the repository identity instead.
    with tempfile.TemporaryDirectory(prefix='umi-apk-identity-') as td:
        index = Path(td) / 'probe.adb'
        run(apk, 'mkndx', '--allow-untrusted', '--output', index, path)
        records = json.loads(run(apk, 'adbdump', '--format', 'json', index))['packages']
    if len(records) != 1:
        raise ValueError('ambiguous APK metadata: ' + str(path))
    info = records[0]
    fields = {key: info[key] for key in ('name', 'version', 'arch')}
    identity = info['hashes']
    if not re.fullmatch('[0-9a-f]{64}', identity):
        raise ValueError('expected APK v3 SHA256 identity: ' + str(path))
    # OpenWrt's legacy-text Q1 database stores the first 160 bits of this digest.
    fields['identity_sha256'] = identity
    fields['hashes'] = identity[:40]
    fields['depends'] = [item for item in info.get('depends', []) if item.startswith('kernel=')]
    return fields


def archive(tree, manifest, out):
    report = json.loads(manifest.read_text())
    root = Path(report['artifacts']['root_ext4']['path'])
    if digest(root) != report['artifacts']['root_ext4']['sha256']:
        raise ValueError('rootfs changed after verification')
    installed = installed_packages(root_cat(root, '/lib/apk/db/installed'))
    arch = installed['kernel']['A']
    apk = tree / 'staging_dir/host/bin/apk'
    destination = out / 'packages'
    destination.mkdir()  # Never merge releases or overwrite an earlier archive.
    selected, excluded = {}, []
    paths = sorted(set(tree.glob('bin/targets/rockchip/armv8/packages/*.apk')) |
                   set(tree.glob('bin/packages/*/*/*.apk')))
    for path in paths:
        info = apk_info(apk, path)
        name = info['name']
        expected = installed.get(name)
        matched = False
        if expected and expected['C'].startswith('Q1'):
            identity = base64.b64decode(expected['C'][2:], validate=True).hex()
            matched = info['version'] == expected['V'] and info['hashes'] == identity
        is_kmod = name.startswith('kmod-')
        compatible = info['depends'] == ['kernel=' + report['kernel_package']]
        if info['arch'] not in (arch, 'noarch') or (is_kmod and not compatible):
            excluded.append(str(path)); continue
        if not matched and not (is_kmod and compatible and expected is None):
            excluded.append(str(path)); continue
        checksum = digest(path)
        if name in selected:
            if selected[name]['sha256'] != checksum:
                raise ValueError('ambiguous APK candidates: ' + name)
            continue
        target = destination / path.name
        shutil.copy2(path, target)
        if digest(target) != checksum:
            raise ValueError('APK copy mismatch: ' + name)
        selected[name] = {**info, 'file': target.name, 'sha256': checksum, 'installed': matched}
    missing = sorted(installed.keys() - selected.keys())
    if missing:
        raise ValueError('exact installed APKs unavailable: ' + ', '.join(missing))
    result = {'kernel_package': report['kernel_package'], 'architecture': arch,
              'packages': selected, 'excluded_stale_or_unselected': excluded,
              'scope': 'Exact rootfs APK identities and additional matching-ABI kmods; not a universal repository.'}
    public_keys = out / 'package-keys'
    public_keys.mkdir()
    run('debugfs', '-R', 'rdump /etc/apk/keys ' + str(public_keys), root)
    # OpenWrt signs repository indexes, not the individual locally built APKs.
    # Match upstream's offline index-generation command. This flag is NEVER used
    # for package installation or final index signature verification. The private key stays here.
    # First validate content checksums of unsigned local build outputs; publisher
    # authentication is provided separately by the signed index below.
    run(apk, '--allow-untrusted', 'verify',
        *[destination / item['file'] for item in selected.values()])
    index = destination / 'packages.adb'
    run(apk, 'mkndx', '--allow-untrusted', '--sign-key', tree / 'private-key.pem',
        '--output', index, *[destination / item['file'] for item in selected.values()])
    run(apk, '--keys-dir', public_keys / 'keys', 'verify', index)
    result['signed_index_sha256'] = digest(index)
    (out / 'packages-manifest.json').write_text(json.dumps(result, indent=2) + '\n')
    (destination / 'SHA256SUMS').write_text(''.join(
        entry['sha256'] + '  ' + entry['file'] + '\n' for entry in sorted(selected.values(), key=lambda e: e['file']))
        + digest(index) + '  packages.adb\n')
    print(f'Archived {len(selected)} exact/ABI-compatible APKs; excluded {len(excluded)} other artifacts.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tree', type=Path)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    archive(args.tree.resolve(), args.manifest, args.out.resolve())
