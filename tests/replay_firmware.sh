#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail
# Exercise the locally built bundle against regular files. Never source an
# image's contents or call a device entrypoint. Mount points are simulated.
[[ $EUID -ne 0 && $# == 1 && -d "$1" ]] || {
    echo 'Usage (non-root): tests/replay_firmware.sh OUTPUT_DIRECTORY' >&2; exit 2;
}
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$(realpath "$1")"
image="$OUT/openwrt-25.12.5-umi-um3568m2.img"
archive="$OUT/openwrt-25.12.5-umi-um3568m2-EXPERIMENTAL-sysupgrade.tar"
components="$OUT/firmware-components"
for input in "$image" "$archive" "$components"/{root.ext4,rockchip.dtb,kernel.img}; do
    [[ -f "$input" && ! -L "$input" ]] || { echo "Missing regular file: $input" >&2; exit 1; }
done
work="$(mktemp -d /tmp/umi-replay.XXXXXXXX)"
trap 'rm -rf -- "$work"' EXIT
source "$PROJECT/openwrt-overlay/package/umi-sysupgrade/files/umi-sysupgrade"

# Keep the real parser, sparse staging, filesystem checks, data copy, readback,
# ext4 expansion and config preservation. Only mount/sysfs effects are stubs.
STAGE="$work/stage"
DISK="$work/disk.img"
P1="$work/boot-partition"
P2="$work/root-partition"
SERVICE_STATE="$work/services"
UPGRADE_BACKUP="$work/backup.tgz"
mkdir -p "$STAGE"/{root,boot} "$work/backup/etc/config"
printf 'config interface lan\n' > "$work/backup/etc/config/network"
tar -czf "$UPGRADE_BACKUP" -C "$work/backup" etc
printf 'UMI-SERVICE-STATE-1\nservice boot\nlink S10boot\nservice done\nlink S95done\nservice umi-expand-emmc\nlink S20umi-expand-emmc\n' > "$SERVICE_STATE"
head -c 512 "$image" > "$DISK"
command cp "$DISK" "$work/original.mbr"
dd if="$image" of="$P1" bs=1M skip=32 count=32 status=none
debugfs -R "dump /boot.scr $STAGE/boot/boot.scr" "$P1"
[[ -s "$STAGE/boot/boot.scr" ]]
# Replay the expansion helper's exact partition edit on the real image MBR.
# Keep the larger p2 in a separate ordinary file to avoid loop devices.
size=$(stat -c %s "$components/root.ext4")
# Match the post-expansion p2 sector count recorded in docs/HARDWARE.md.
target=$((60874752 * 512))
((size < target))
umi_check_mbr "$work/original.mbr" "$((size / 512))"
truncate -s "$((target + 96 * 1024 * 1024))" "$DISK"
printf 'start=196608, size=%s, type=83\n' "$((target / 512))" |
    sfdisk --no-reread --no-tell-kernel --wipe never --wipe-partitions never -N 2 "$DISK"
head -c 512 "$DISK" > "$STAGE/mbr.before"
cmp -n 463 "$work/original.mbr" "$STAGE/mbr.before"
umi_check_mbr "$STAGE/mbr.before" "$((target / 512))"
truncate -s "$target" "$P2"
[[ -f "$P2" && ! -L "$P2" ]]
cat() {
    if [[ $1 = /sys/class/block/root-partition/dev ]]; then
        echo 999:999
    else
        command cat "$@"
    fi
}
mount() {
    case "${*: -2}" in
        "$P2 $STAGE/root")
            for dir in sbin usr etc; do
                debugfs -R "rdump /$dir $STAGE/root" "$P2" 2>"$work/rdump.log" || return 1
                # The unprivileged host cannot chown copies to uid 0. Validate
                # ownership on the ext4 image itself, never on this directory.
                awk '!/^debugfs [0-9]/ && !/Operation not permitted while changing ownership of / {
                    print > "/dev/stderr"; fail=1
                } END { exit fail }' "$work/rdump.log" || return 1
            done ;;
        "$P1 $STAGE/boot") : ;;
        *) return 1 ;;
    esac
}
umount() { [[ $1 = "$STAGE/root" || $1 = "$STAGE/boot" ]]; }
sync() { command sync -f "$work"; }
cp() {
    if [[ $1 = /etc/umi-sysupgrade-experimental ]]; then
        [[ $2 = "$STAGE/root/etc/umi-sysupgrade-experimental" ]] || return 1
        printf 'I-accept-no-rollback\n' > "$2"
    else
        command cp "$@"
    fi
}
umi_unpack "$archive"
umi_verify_root
cmp "$STAGE/root.ext4" "$components/root.ext4"
cmp "$STAGE/kernel" "$components/kernel.img"
cmp "$STAGE/dtb" "$components/rockchip.dtb"
[[ $(umi_hash "$STAGE/boot/boot.scr") = "${M[boot_sha256]}" ]]
umi_write
cmp -n 512 "$STAGE/mbr.before" "$DISK"
cmp "$STAGE/boot/kernel.img" "$components/kernel.img"
cmp "$STAGE/boot/rockchip.dtb" "$components/rockchip.dtb"
cmp "$STAGE/root/sysupgrade.tgz" "$UPGRADE_BACKUP"
cmp "$STAGE/root/usr/libexec/umi-sysupgrade" "$PROJECT/openwrt-overlay/package/umi-sysupgrade/files/umi-sysupgrade"
cmp "$STAGE/root/usr/sbin/umi-expand-emmc" "$PROJECT/openwrt-overlay/package/umi-um3568m2-utils/files/usr/sbin/umi-expand-emmc"
[[ $(readlink "$STAGE/root/etc/rc.d/S10boot") = ../init.d/boot ]]
[[ $(readlink "$STAGE/root/etc/rc.d/S95done") = ../init.d/done ]]
[[ $(readlink "$STAGE/root/etc/rc.d/S20umi-expand-emmc") = ../init.d/umi-expand-emmc ]]
blocks="$(od -An -tu4 -j1028 -N4 "$P2" | tr -d ' \n')"
((blocks * 4096 == target))
e2fsck -fn "$P2"
echo "PASS: experimental upgrade replay on a regular file, expanded p2 to $blocks blocks (mock mounts)"
