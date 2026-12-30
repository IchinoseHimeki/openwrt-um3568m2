#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Limit this board's boot autoload without removing modules or bypassing APK metadata."""
import argparse
import re
from pathlib import Path


def apply(tree, profile):
    names = [line.strip() for line in profile.read_text().splitlines()
             if line.strip() and not line.startswith('#')]
    if not names or any(not re.fullmatch(r'[a-z0-9][a-z0-9-]*', name) for name in names):
        raise ValueError('invalid module autoload allowlist')
    policy = tree / 'target/linux/rockchip/umi-module-autoload.mk'
    policy.write_text('# UMI boot autoload policy.\n'
                      'UMI_MODULE_AUTOLOAD_ALLOW := ' + ' '.join(sorted(set(names))) + '\n')
    path = tree / 'include/kernel.mk'
    text = path.read_text()
    original = '$(call ModuleAutoLoad,$(1),$$(1),$(filter-out 0-,$(word 1,$(AUTOLOAD))-),$(filter-out 0,$(word 2,$(AUTOLOAD))),$(sort $(wordlist 3,99,$(AUTOLOAD))))'
    marker = '# UMI MODULE AUTOLOAD POLICY V1'
    if marker not in text:
        if text.count(original) != 1:
            raise ValueError('unexpected KernelPackage autoload installation recipe')
        condition = '$(and $(CONFIG_TARGET_rockchip_armv8_DEVICE_umi_um3568m2),$(UMI_MODULE_AUTOLOAD_ALLOW))'
        replacement = '$(if ' + condition + ',$(if $(filter $(1),$(UMI_MODULE_AUTOLOAD_ALLOW)),' + original + '),' + original + ')'
        text = text.replace(original, replacement)
        text = marker + '\n-include $(TOPDIR)/target/linux/rockchip/umi-module-autoload.mk\n' + text
        path.write_text(text)
    print(f'UMI boot autoload limited to {len(set(names))} package names; module payloads unchanged')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('tree', type=Path)
    p.add_argument('profile', type=Path)
    a = p.parse_args()
    apply(a.tree, a.profile)
