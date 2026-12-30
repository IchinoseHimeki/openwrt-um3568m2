#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Bound this build's CPU discovery and Go/Cargo/CMake concurrency."""
import os
from pathlib import Path
import sys


def select_cpus(jobs, available, topology=Path('/sys/devices/system/cpu')):
    chosen, siblings, cores = [], [], set()
    for cpu in sorted(available):
        try:
            base = topology / f'cpu{cpu}/topology'
            core = ((base / 'physical_package_id').read_text().strip(),
                    (base / 'core_id').read_text().strip())
        except OSError:
            core = ('unknown', cpu)
        if core in cores:
            siblings.append(cpu)
        else:
            cores.add(core); chosen.append(cpu)
    return (chosen + siblings)[:jobs]


def main():
    jobs = int(sys.argv[1])
    if jobs < 1:
        raise SystemExit('jobs must be positive')
    # Avoid pinning two workers to the two SMT threads of just one physical core.
    selected = select_cpus(jobs, os.sched_getaffinity(0))
    os.sched_setaffinity(0, selected)
    env = dict(os.environ)
    env.update(UMI_BUILD_AFFINITY_READY=str(jobs), GOMAXPROCS=str(jobs),
               CARGO_BUILD_JOBS=str(jobs), CMAKE_BUILD_PARALLEL_LEVEL=str(jobs))
    os.execvpe(sys.argv[2], sys.argv[2:], env)


if __name__ == '__main__':
    main()
