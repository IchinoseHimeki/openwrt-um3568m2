#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Normalize the proven vendor-derived DTS without trying to rewrite phandles."""
from __future__ import annotations

import argparse
import re
from pathlib import Path


def node_bounds(text: str, node_name: str) -> tuple[int, int]:
    match = re.search(rf"(?m)^[ \t]*{re.escape(node_name)}[ \t]*\{{", text)
    if not match:
        raise ValueError(f"DTS node not found: {node_name}")
    brace = text.find("{", match.start())
    depth = 0
    for index in range(brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                semi = text.find(";", index)
                return match.start(), (semi + 1 if semi != -1 else index + 1)
    raise ValueError(f"unbalanced DTS node: {node_name}")


def replace_or_add_alias(text: str, alias: str, value: str) -> str:
    start, end = node_bounds(text, "aliases")
    block = text[start:end]
    pattern = re.compile(rf"(?m)^([ \t]*){re.escape(alias)}[ \t]*=[ \t]*[^;]+;")
    if pattern.search(block):
        block = pattern.sub(rf'\1{alias} = "{value}";', block, count=1)
    else:
        close = block.rfind("};")
        if close == -1:
            raise ValueError("aliases node has no closing brace")
        indent = "\t\t" if "\t" in block else "        "
        block = block[:close] + f'{indent}{alias} = "{value}";\n' + block[close:]
    return text[:start] + block + text[end:]


def normalize_led_node(text: str, label: str) -> str:
    match = re.search(rf'(?m)^[ \t]*label[ \t]*=[ \t]*"{re.escape(label)}";', text)
    if not match:
        raise ValueError(f"LED label missing: {label}")
    node_open = text.rfind("{", 0, match.start())
    line_start = text.rfind("\n", 0, node_open) + 1
    depth = 0
    node_end = None
    for index in range(node_open, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                semi = text.find(";", index)
                node_end = semi + 1 if semi != -1 else index + 1
                break
    if node_end is None:
        raise ValueError(f"unbalanced LED node: {label}")
    block = text[line_start:node_end]
    block = re.sub(r'(?m)^[ \t]*linux,default-trigger[ \t]*=[ \t]*"[^"]+";[ \t]*\n?', "", block)
    block = re.sub(r'(?m)^[ \t]*default-state[ \t]*=[ \t]*"[^"]+";[ \t]*\n?', "", block)
    gpios = re.search(r"(?m)^([ \t]*)gpios[ \t]*=[^;]+;", block)
    if not gpios:
        raise ValueError(f"gpios property missing for LED: {label}")
    block = block[:gpios.end()] + f'\n{gpios.group(1)}default-state = "off";' + block[gpios.end():]
    return text[:line_start] + block + text[node_end:]


def set_endpoint_label(text: str, controller: str, label: str) -> str:
    start, end = node_bounds(text, controller)
    block = text[start:end]
    matches = list(re.finditer(r'(?m)^([ \t]*)label[ \t]*=[ \t]*"eth[23]";', block))
    if len(matches) != 1:
        raise ValueError(f"expected one RTL8125 label in {controller}, found {len(matches)}")
    block = re.sub(r'(?m)^([ \t]*)label[ \t]*=[ \t]*"eth[23]";', rf'\1label = "{label}";', block, count=1)
    return text[:start] + block + text[end:]


def normalize_interrupts(text: str) -> str:
    for node, compatible in (("interrupt-controller@fd400000", "arm,gic-v3"),
                             ("interrupt-controller@fd440000", "arm,gic-v3-its")):
        start, end = node_bounds(text, node)
        # Check only this node's properties. The ITS is a child of the GIC.
        props = text[start:end].split("{", 1)[1].split("{", 1)[0]
        match = re.search(rf'(?m)^([ \t]*)compatible\s*=\s*"{re.escape(compatible)}";', props)
        if not match or re.search(r"(?m)^\s*dma-coherent;", props):
            raise ValueError(f"unexpected interrupt controller properties: {node}")
        if not re.search(r"(?m)^\s*dma-noncoherent;", props):
            pos = text.index("{", start) + 1 + match.start()
            text = text[:pos] + match[1] + "dma-noncoherent;\n" + text[pos:]
    return text


def normalize_identity(text: str) -> str:
    # DTS properties precede child nodes. Never accept a child device's identity.
    root = re.search(r'(?m)^[ \t]*/[ \t]*\{([^{}]*)', text)
    if not root:
        raise ValueError("missing DTS root")
    props = root[1]
    # dtc 1.7.0 can render a string list as one string with an escaped NUL.
    for name, allowed, canonical in (
        ("compatible", r'"umi,um3568m2(?:-v13)?(?:\\0|"\s*,\s*")rockchip,rk3568"',
         '"umi,um3568m2", "rockchip,rk3568"'),
        ("model", r'"UMI UM3568M2(?: X4s)?(?: v13)?"', '"UMI UM3568M2 X4s v13"'),
    ):
        pattern = re.compile(rf'(?m)^([ \t]*){name}\s*=\s*([^;]+);')
        values = pattern.findall(props)
        if len(values) != 1 or not re.fullmatch(allowed, values[0][1].strip()):
            raise ValueError(f"unexpected root {name} for UM3568M2 X4s v13")
        props = pattern.sub(rf'\1{name} = {canonical};', props)
    return text[:root.start(1)] + props + text[root.end(1):]


def validate_alias_targets(text: str, targets: dict[str, str]) -> None:
    # Match full paths in dtc output. The vendor tree also has /pinctrl/gpio-leds.
    stack = []
    labels = {}
    for match in re.finditer(r'(?m)^[ \t]*(?:([^\s;{}]+)[ \t]*\{|(\};)|label\s*=\s*"([^"]+)";)', text):
        if match[1]:
            stack.append(match[1].rstrip("/"))
        elif match[2]:
            if not stack:
                raise ValueError("unbalanced DTS node")
            stack.pop()
        else:
            labels["/".join(stack)] = match[3]
    for path, label in targets.items():
        if labels.get(path) != label:
            raise ValueError(f"missing or mislabeled alias target: {path}")


def disable_empty_menu_key(text: str) -> str:
    # The vendor DTB exports an empty keycode. Do not guess a reset button.
    if not re.search(r'(?m)^[ \t]*adc-keys\s*\{', text):
        return text
    start, end = node_bounds(text, "adc-keys")
    keys = text[start:end]
    if not re.search(r'(?m)^[ \t]*key-menu\s*\{', keys):
        return text
    left, right = node_bounds(keys, "key-menu")
    menu = keys[left:right]
    if not re.search(r'(?m)^[ \t]*linux,code\s*;', menu):
        return text
    if re.search(r'(?m)^[ \t]*status\s*=', menu):
        menu = re.sub(r'(?m)^([ \t]*)status\s*=[^;]*;', r'\1status = "disabled";', menu)
        menu = re.sub(r'(?m)^[ \t]*linux,code\s*;\n?', '', menu)
    else:
        menu = re.sub(r'linux,code\s*;', 'status = "disabled";', menu)
    return text[:start + left] + menu + text[start + right:]


def normalize(text: str) -> str:
    text = normalize_identity(text)
    text = normalize_interrupts(text)
    text = disable_empty_menu_key(text)
    eth2 = "/pcie@fe270000/pcie@0,0/pcie-eth@10,0"
    eth3 = "/pcie@fe280000/pcie@0,0/pcie-eth@20,0"
    green = "/gpio-leds/led-0"
    red = "/gpio-leds/led-1"
    for alias, path in (("ethernet2", eth2), ("ethernet3", eth3), ("led-boot", green),
                        ("led-running", green), ("led-upgrade", green), ("led-failsafe", red)):
        text = replace_or_add_alias(text, alias, path)
    text = normalize_led_node(text, "green:status")
    text = normalize_led_node(text, "red:status")
    text = set_endpoint_label(text, "pcie@fe270000", "eth2")
    text = set_endpoint_label(text, "pcie@fe280000", "eth3")
    validate_alias_targets(text, {eth2: "eth2", eth3: "eth3", green: "green:status", red: "red:status"})
    return text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = args.input.read_text(encoding="utf-8")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(normalize(data), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
