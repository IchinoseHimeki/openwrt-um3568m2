#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Validate an explicit local, previously installed Rust toolchain cache.

No build stamps are written here. The normal OpenWrt host recipe may finish
only after this check succeeds. This is cache reuse, not a fresh Rust build.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def run(*args, env=None):
    return subprocess.check_output(list(map(str, args)), env=env, stderr=subprocess.STDOUT).decode()


def inventory(prefix):
    base = prefix / 'lib/rustlib'
    manifests = sorted(base.glob('manifest-*'))
    if len(manifests) < 5:
        raise ValueError('incomplete Rust installation manifests')
    files = set(manifests) | {base / 'components'}
    marker = '/staging_dir/target-aarch64_generic_musl/host/'
    for manifest in manifests:
        for line in manifest.read_text().splitlines():
            kind, name = line.split(':', 1)
            if kind != 'file':
                raise ValueError('unsupported Rust manifest entry')
            if marker not in name:
                raise ValueError('unexpected original Rust installation prefix')
            relative = Path(name.split(marker, 1)[1])
            if relative.is_absolute() or '..' in relative.parts:
                raise ValueError('unsafe cache entry')
            files.add(prefix / relative)
    result = {}
    for path in sorted(files):
        if not path.resolve().is_relative_to(prefix.resolve()) or not path.is_file():
            raise ValueError('missing/outside-prefix toolchain file: ' + str(path))
        with path.open('rb') as stream:
            result[str(path.relative_to(prefix))] = hashlib.file_digest(stream, 'sha256').hexdigest()
    return result


def validate(prefix, version):
    rust = prefix / 'bin/rustc'
    info = run(rust, '--version', '--verbose')
    if f'release: {version}\n' not in info or 'host: x86_64-unknown-linux-gnu\n' not in info:
        raise ValueError('staged Rust version/host does not match this build')
    cargo = run(prefix / 'bin/cargo', '--version')
    if not cargo.startswith('cargo ' + version + ' '):
        raise ValueError('staged cargo version mismatch')
    tree = prefix.parents[2]
    compilers = list(tree.glob('staging_dir/toolchain-aarch64_generic_*/bin/aarch64-openwrt-linux-musl-gcc'))
    if len(compilers) != 1:
        raise ValueError('ambiguous cross compiler')
    cc = compilers[0]
    env = dict(os.environ)
    env['PATH'] = str(cc.parent) + os.pathsep + env['PATH']
    with tempfile.TemporaryDirectory(prefix='umi-rust-probe-') as td:
        work = Path(td)
        source = work / 'probe.rs'
        source.write_text('fn main() { let v: Vec<u64> = (0..1000).collect(); assert_eq!(v.iter().sum::<u64>(), 499500); println!("ok"); }\n')
        run(rust, source, '-o', work / 'host', env=env)
        if run(work / 'host', env=env).strip() != 'ok':
            raise ValueError('native Rust smoke test failed')
        run(rust, source, '--target=aarch64-unknown-linux-musl', '-C', 'target-feature=-crt-static',
            '-C', 'linker=' + str(cc), '-o', work / 'target', env=env)
        data = (work / 'target').read_bytes()
        if data[:6] != b'\x7fELF\x02\x01' or int.from_bytes(data[18:20], 'little') != 183 or b'/lib/ld-musl-aarch64.so.1' not in data:
            raise ValueError('cross-linked probe is not ARM64/musl')
    return {'rustc': info, 'cargo': cargo, 'cross_compiler': run(cc, '--version', env=env),
            'scope': 'Native execution and ARM64/musl link verified; target probe not executed.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('version')
    parser.add_argument('--record', action='store_true')
    args = parser.parse_args()
    prefix = args.prefix.resolve()
    hashes = inventory(prefix)
    checks = validate(prefix, args.version)
    if args.record:
        if args.manifest.exists():
            raise ValueError('cache manifest already exists')
        args.manifest.write_text(json.dumps({'schema': 1, 'version': args.version,
            'files': hashes, 'checks': checks}, indent=2) + '\n')
    else:
        expected = json.loads(args.manifest.read_text())
        if expected['version'] != args.version or hashes != expected['files'] or checks != expected['checks']:
            raise ValueError('staged Rust cache changed; refuse reuse')
    print(f'PASS: explicitly reused staged Rust {args.version}, {len(hashes)} files verified; no fresh Rust build claimed.')


if __name__ == '__main__':
    main()
