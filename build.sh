#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail
ORIGINAL_ARGS=("$@")

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$PROJECT_DIR/scripts/openwrt_source.sh"
TREE=""
SELLER=""
DTS="$PROJECT_DIR/vendor/local/rk3568-umi-um3568m2.dts"
CONFIG=""
MODULE_PROFILE="$PROJECT_DIR/configs/modules-router.config"
AUTOLOAD_PROFILE="$PROJECT_DIR/configs/modules-autoload.txt"
EXPERIMENTAL_SYSUPGRADE=0
SYSUPGRADE_ONLY=0
COMPONENTS_ONLY=0
BOOT_SCRIPT=""
JOBS=2
OUT="$PROJECT_DIR/out"
PREPARE_ONLY=0
SKIP_FEEDS=0
UPDATE_FEEDS=0
ALLOW_DIRTY=0

usage() {
    cat <<'EOF_USAGE'
Usage:
  build.sh --openwrt-tree PATH [--dts FILE] [--seller-image FILE]
           [--config FILE] [--jobs N] [--output-dir DIR]
           [--prepare-only] [--skip-feeds] [--update-feeds] [--allow-dirty]
           [--module-profile FILE|none] [--experimental-sysupgrade]
           [--sysupgrade-only] [--boot-script FILE] [--components-only]

Notes:
  The imported DTS is used by default; --dts selects a replacement.
  Existing .config is preserved by default; --config explicitly selects a seed.
  Existing feeds are reused; --update-feeds explicitly updates their revisions.
  The broad router module profile is merged and checked after defconfig.
  --components-only builds kernel/DTB/rootfs without a seller image or bootloader.
  --seller-image is required except for --prepare-only / --sysupgrade-only / --components-only.
  Experimental sysupgrade output requires the proven seller --boot-script.
  Default jobs: 2. CPU affinity and Go/Cargo/CMake concurrency follow --jobs.
  The source tree must be OpenWrt v25.12.5. A dirty Git tree is rejected
  unless --allow-dirty is explicitly supplied.
EOF_USAGE
}

while (($#)); do
    case "$1" in
        --openwrt-tree) TREE="$2"; shift 2 ;;
        --seller-image) SELLER="$2"; shift 2 ;;
        --dts) DTS="$2"; shift 2 ;;
        --config) CONFIG="$2"; shift 2 ;;
        --module-profile) MODULE_PROFILE="$2"; shift 2 ;;
        --experimental-sysupgrade) EXPERIMENTAL_SYSUPGRADE=1; shift ;;
        --sysupgrade-only) SYSUPGRADE_ONLY=1; EXPERIMENTAL_SYSUPGRADE=1; shift ;;
        --components-only) COMPONENTS_ONLY=1; shift ;;
        --boot-script) BOOT_SCRIPT="$2"; shift 2 ;;
        --jobs) JOBS="$2"; shift 2 ;;
        --output-dir) OUT="$2"; shift 2 ;;
        --prepare-only) PREPARE_ONLY=1; shift ;;
        --skip-feeds) SKIP_FEEDS=1; shift ;;
        --update-feeds) UPDATE_FEEDS=1; shift ;;
        --allow-dirty) ALLOW_DIRTY=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "ERROR: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

((COMPONENTS_ONLY == 0 || SYSUPGRADE_ONLY == 0)) || { echo 'ERROR: choose either --components-only or --sysupgrade-only' >&2; exit 2; }
[[ -n "$TREE" && -f "$TREE/Makefile" ]] || { echo "ERROR: invalid --openwrt-tree" >&2; exit 2; }
[[ -n "$DTS" && -f "$DTS" ]] || { echo "ERROR: invalid --dts" >&2; exit 2; }
if [[ -z "$CONFIG" ]]; then
    CONFIG="$TREE/.config"
    [[ -s "$CONFIG" ]] || CONFIG="$PROJECT_DIR/configs/openwrt-25.12.5-cn.config"
fi
[[ -f "$CONFIG" ]] || { echo "ERROR: config seed not found: $CONFIG" >&2; exit 2; }
[[ "$MODULE_PROFILE" == none || -f "$MODULE_PROFILE" ]] || { echo 'ERROR: invalid module profile' >&2; exit 2; }
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || { echo "ERROR: invalid --jobs" >&2; exit 2; }
[[ $EUID -ne 0 ]] || { echo "ERROR: run as a normal build user, not root" >&2; exit 1; }
if ((!PREPARE_ONLY)) && [[ ${UMI_BUILD_AFFINITY_READY:-} != "$JOBS" ]]; then
    exec python3 "$PROJECT_DIR/scripts/build_resources.py" "$JOBS" "$PROJECT_DIR/build.sh" "${ORIGINAL_ARGS[@]}"
fi

TREE="$(readlink -f "$TREE")"
DTS="$(readlink -f "$DTS")"
CONFIG="$(readlink -f "$CONFIG")"
mkdir -p "$OUT"
OUT="$(readlink -f "$OUT")"
if ((!PREPARE_ONLY)); then
    [[ ! -e "$OUT/build.log" && ! -e "$OUT/packages" ]] || { echo 'ERROR: use a new output directory for each build' >&2; exit 1; }
    exec > >(tee "$OUT/build.log") 2>&1
    echo "Build concurrency: $JOBS; inherited CPU affinity and Go/Cargo/CMake limits enabled."
    BUILD_STAGE=preparation
    trap 'result=$?; printf "stage=%s\nexit_status=%s\n" "$BUILD_STAGE" "$result" > "$OUT/build-status.txt"' EXIT
fi
if ((!PREPARE_ONLY)); then
    if ((!SYSUPGRADE_ONLY && !COMPONENTS_ONLY)); then
        [[ -n "$SELLER" && -f "$SELLER" ]] || { echo 'ERROR: seller image required' >&2; exit 1; }
        SELLER="$(readlink -f "$SELLER")"
        python3 "$PROJECT_DIR/scripts/extract_boot_template.py" --image "$SELLER" --output "$OUT/imported-boot"
        if ((EXPERIMENTAL_SYSUPGRADE)) && ! cmp -s "$OUT/imported-boot/boot.scr" "$BOOT_SCRIPT"; then
            echo 'ERROR: upgrade boot script differs from seller image' >&2
            exit 1
        fi
        BOOT_SCRIPT="$OUT/imported-boot/boot.scr"
    fi
    if ((EXPERIMENTAL_SYSUPGRADE)); then
        [[ -f "$BOOT_SCRIPT" ]] || { echo 'ERROR: --boot-script required for experimental upgrades' >&2; exit 1; }
        BOOT_SCRIPT="$(readlink -f "$BOOT_SCRIPT")"
    fi
fi

# Keep exact input and prior configuration for review/recovery, even if defconfig fails.
CONFIG_SNAPSHOT="$(mktemp "$OUT/config-input.XXXXXX")"
cp "$CONFIG" "$CONFIG_SNAPSHOT"
if [[ -f "$TREE/.config" ]]; then
    cp "$TREE/.config" "$(mktemp "$OUT/config-before.XXXXXX")"
fi

if [[ -e "$TREE/.git" ]]; then
    check_openwrt_revision "$TREE"
    if [[ -n "$(git -C "$TREE" status --porcelain)" && "$ALLOW_DIRTY" != 1 ]]; then
        echo "ERROR: OpenWrt source tree is dirty; use a clean tree or --allow-dirty." >&2
        exit 1
    fi
fi

if ((EXPERIMENTAL_SYSUPGRADE == 0)); then
    BASE="$TREE/target/linux/rockchip/armv8/base-files"
    if grep -Fq '# BEGIN UMI SYSUPGRADE V1' "$BASE/lib/upgrade/platform.sh" ||
       grep -Fq '# UMI backup lives on p2' "$BASE/lib/preinit/79_move_config" ||
       [[ -e "$BASE/etc/uci-defaults/99-umi-sysupgrade" ]] ||
       grep -qx 'CONFIG_PACKAGE_umi-sysupgrade=y' "$CONFIG_SNAPSHOT"; then
        echo 'ERROR: experimental integration found in ordinary build; use a clean tree or explicitly select experimental sysupgrade' >&2
        exit 1
    fi
fi

if ((SKIP_FEEDS == 0)); then
    "$PROJECT_DIR/tools/prepare-feeds.sh" "$TREE" "$UPDATE_FEEDS"
fi

"$PROJECT_DIR/tools/apply-board-support.sh" \
    --openwrt-tree "$TREE" \
    --dts "$DTS" \
    --with-emmc-utils

python3 "$PROJECT_DIR/scripts/apply_module_policy.py" "$TREE" "$AUTOLOAD_PROFILE"

PROFILES=()
[[ "$MODULE_PROFILE" == none ]] || PROFILES+=("$MODULE_PROFILE")
PROFILES+=("$PROJECT_DIR/configs/nikki-prerequisites.config")
PROFILES+=("$PROJECT_DIR/configs/default-service-policy.config")
if ((EXPERIMENTAL_SYSUPGRADE)); then
    python3 "$PROJECT_DIR/scripts/install_sysupgrade.py" "$TREE"
    PROFILES+=("$PROJECT_DIR/configs/sysupgrade-experimental.config")
    python3 "$PROJECT_DIR/scripts/make_bootstrap.py" "$TREE" "$OUT"
fi
cp "$CONFIG_SNAPSHOT" "$TREE/.config"
if ((${#PROFILES[@]})); then
    python3 "$PROJECT_DIR/scripts/config_profile.py" merge "$TREE/.config" "${PROFILES[@]}"
fi
make -C "$TREE" defconfig
for selection in CONFIG_TARGET_rockchip=y CONFIG_TARGET_rockchip_armv8=y \
    CONFIG_TARGET_rockchip_armv8_DEVICE_umi_um3568m2=y CONFIG_TARGET_ROOTFS_EXT4FS=y \
    CONFIG_TARGET_EXT4_BLOCKSIZE_4K=y CONFIG_PACKAGE_kmod-r8169=y CONFIG_PACKAGE_r8169-firmware=y; do
    grep -Fxq "$selection" "$TREE/.config" || {
        echo "ERROR: incompatible board/rootfs configuration: expected $selection" >&2
        exit 1
    }
done
if ((${#PROFILES[@]})); then
    python3 "$PROJECT_DIR/scripts/config_profile.py" verify "$TREE/.config" "${PROFILES[@]}"
fi
cp "$TREE/.config" "$OUT/config-resolved.config"

if ((PREPARE_ONLY)); then
    echo "Prepared source tree only: $TREE"
    exit 0
fi

python3 "$PROJECT_DIR/scripts/build_provenance.py" record "$TREE" "$OUT/source-lock.json"
BUILD_STAGE=download
make -C "$TREE" download -j"$JOBS"
BUILD_STAGE=compile
touch "$OUT/build-started"
make -C "$TREE" -j"$JOBS" || make -C "$TREE" -j1 V=sc
BUILD_STAGE=verification
python3 "$PROJECT_DIR/scripts/build_provenance.py" verify "$TREE" "$OUT/source-lock.json"
ARTIFACTS="$(python3 "$PROJECT_DIR/scripts/build_artifacts.py" "$TREE" \
    --manifest "$OUT/artifacts.json" --started-at "$OUT/build-started" \
    --normalized-root "$OUT/root.release.ext4")"
eval "$ARTIFACTS"

python3 "$PROJECT_DIR/scripts/verify_rootfs.py" "$ROOT_EXT4"
python3 "$PROJECT_DIR/scripts/audit_defaults.py" "$ROOT_EXT4" "$OUT/defaults-audit.json"
BUILD_STAGE=package-archive
python3 "$PROJECT_DIR/scripts/archive_packages.py" "$TREE" "$OUT/artifacts.json" "$OUT"
BUILD_STAGE=firmware-packaging
if ((EXPERIMENTAL_SYSUPGRADE)); then
    python3 "$PROJECT_DIR/scripts/make_sysupgrade.py" \
        --kernel "$KERNEL_IMAGE" --dtb "$DTB" --root-ext4 "$ROOT_EXT4" \
        --boot-script "$BOOT_SCRIPT" --fwtool "$TREE/staging_dir/host/bin/fwtool" \
        --output "$OUT/openwrt-25.12.5-umi-um3568m2-EXPERIMENTAL-sysupgrade.tar"
fi
if ((!SYSUPGRADE_ONLY)); then
    mkdir "$OUT/firmware-components"
    cp --reflink=auto --sparse=always "$KERNEL_IMAGE" "$OUT/firmware-components/kernel.img"
    cp "$DTB" "$OUT/firmware-components/rockchip.dtb"
    cp --reflink=auto --sparse=always "$ROOT_EXT4" "$OUT/firmware-components/root.ext4"
    (cd "$OUT/firmware-components" && sha256sum kernel.img rockchip.dtb root.ext4 > SHA256SUMS)
fi
if ((COMPONENTS_ONLY)); then
    BUILD_STAGE=complete
    echo "Kernel, DTB and rootfs: $OUT/firmware-components"
    exit 0
fi
if ((SYSUPGRADE_ONLY)); then
    BUILD_STAGE=complete
    echo "Sysupgrade output: $OUT"
    exit 0
fi
OUTPUT="$OUT/openwrt-25.12.5-rockchip-armv8-umi-um3568m2-vendor-layout.img"
python3 "$PROJECT_DIR/scripts/assemble_bundled_image.py" \
    --components "$OUT/firmware-components" --assets "$OUT/imported-boot" --output "$OUTPUT"
"$PROJECT_DIR/tools/verify-image.sh" "$OUTPUT"

BUILD_STAGE=complete
echo "Complete: $OUTPUT"
