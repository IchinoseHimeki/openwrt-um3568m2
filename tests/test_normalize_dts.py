#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
from pathlib import Path
import importlib.util

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("normalize_dts", ROOT / "scripts/normalize_dts.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

sample = r'''
/dts-v1/;
/ {
    model = "UMI UM3568M2";
    compatible = "umi,um3568m2-v13", "rockchip,rk3568";
    aliases {
        ethernet0 = "/ethernet@fe010000";
    };
    interrupt-controller@fd400000 {
        compatible = "arm,gic-v3";
        interrupt-controller@fd440000 {
            compatible = "arm,gic-v3-its";
        };
    };
    pcie@fe270000 {
        pcie@0,0 {
            pcie-eth@10,0 {
                label = "eth3";
            };
        };
    };
    pcie@fe280000 {
        pcie@0,0 {
            pcie-eth@20,0 {
                label = "eth2";
            };
        };
    };
    gpio-leds {
        led-0 {
            label = "green:status";
            gpios = <1 2 0>;
            linux,default-trigger = "timer";
        };
        led-1 {
            label = "red:status";
            gpios = <1 3 0>;
            default-state = "on";
        };
    };
};
'''
with_keys = sample.replace('    gpio-leds {', """    adc-keys {
        key-menu {
            linux,code;
        };
    };
    gpio-leds {""")
disabled = mod.normalize(with_keys)
assert 'status = "disabled";' in disabled and 'linux,code;' not in disabled
assert mod.normalize(disabled) == disabled
assert 'linux,code = <42>;' in mod.normalize(with_keys.replace('linux,code;', 'linux,code = <42>;'))
first = mod.normalize(sample)
second = mod.normalize(first)
assert first == second, "normalization must be idempotent"
assert first.count("dma-noncoherent;") == 2
assert mod.normalize(first.replace("        dma-noncoherent;\n", "", 1)) == first
s1,e1 = mod.node_bounds(first, "pcie@fe270000")
s2,e2 = mod.node_bounds(first, "pcie@fe280000")
assert 'label = "eth2";' in first[s1:e1]
assert 'label = "eth3";' in first[s2:e2]
assert 'ethernet2 = "/pcie@fe270000/pcie@0,0/pcie-eth@10,0";' in first
assert 'ethernet3 = "/pcie@fe280000/pcie@0,0/pcie-eth@20,0";' in first
assert first.count('default-state = "off";') == 2

original = '"umi,um3568m2-v13", "rockchip,rk3568"'
for compatible in (r'"umi,um3568m2\0rockchip,rk3568"', r'"umi,um3568m2-v13\0rockchip,rk3568"'):
    assert mod.normalize(sample.replace(original, compatible)) == first
assert 'compatible = "umi,um3568m2", "rockchip,rk3568";' in first
assert 'model = "UMI UM3568M2 X4s v13";' in first


def reject(data):
    try:
        mod.normalize(data)
    except ValueError:
        return
    raise AssertionError("accepted incompatible board or missing alias target")


reject(sample.replace(original, '"umi,um3568m2", "rockchip,rk3566"'))
reject(sample.replace(original, r'"umi,um3568m2\0rockchip,rk3568\0unknown"'))
reject(sample.replace(original, '"another,board"').replace(
    'aliases {', 'aliases {\n        compatible = "umi,um3568m2", "rockchip,rk3568";'))
reject(sample.replace("UMI UM3568M2", "UMI UM3568M2 X4s v14"))
reject(sample.replace("pcie-eth@10,0 {", "pcie-eth@11,0 {"))
reject(sample.replace("pcie@0,0 {", "pcie@1,0 {", 1))
reject(sample.replace("led-0 {", "led-5 {"))
reject(sample.replace("green:status", "temp").replace("red:status", "green:status").replace("temp", "red:status"))
print("PASS: DTS identity, alias targets, normalization and idempotence")
