#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$PROJECT_DIR/scripts/openwrt_source.sh"
TREE="$PROJECT_DIR/work/openwrt"
OUT="$PROJECT_DIR/out/public-build"
ASSETS="$PROJECT_DIR/vendor/local"
DTS=""
JOBS=2
MODE=build
EXTRA=()
COMPONENTS_ONLY=0
UPGRADE=0

usage() {
    cat <<'EOF'
Usage: build-public.sh [--tree DIR] [--output-dir DIR] [--jobs N]
                       [--assets DIR] [--dts FILE]
                       [--fetch-only|--prepare-only|--components-only]
                       [--allow-dirty] [--skip-feeds] [--experimental-sysupgrade]

Assemble an eMMC image using the board files imported into vendor/local.
--assets selects another import directory. --dts selects a device tree file.
--components-only builds the kernel, DTB and rootfs using just the DTS.
EOF
}

while (($#)); do
    case "$1" in
        --tree|--output-dir|--jobs|--assets|--dts)
            [[ $# -ge 2 && -n "$2" ]] || { echo "Missing value for $1" >&2; exit 2; }
            case "$1" in
                --tree) TREE="$2" ;;
                --output-dir) OUT="$2" ;;
                --jobs) JOBS="$2" ;;
                --assets) ASSETS="$2" ;;
                --dts) DTS="$2" ;;
            esac
            shift 2 ;;
        --fetch-only) MODE=fetch; shift ;;
        --prepare-only) MODE=prepare; shift ;;
        --allow-dirty) EXTRA+=(--allow-dirty); shift ;;
        --skip-feeds) EXTRA+=(--skip-feeds); shift ;;
        --experimental-sysupgrade) UPGRADE=1; shift ;;
        --components-only) COMPONENTS_ONLY=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "ERROR: unknown option: $1" >&2; exit 2 ;;
    esac
done
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || { echo 'ERROR: jobs must be positive' >&2; exit 2; }
if [[ "$MODE" != fetch ]]; then
    DTS="${DTS:-$ASSETS/rk3568-umi-um3568m2.dts}"
    REQUIRED_FILES=("$DTS")
    if [[ "$MODE" == build && "$COMPONENTS_ONLY" == 0 ]]; then
        REQUIRED_FILES+=("$ASSETS/boot-template.bin.gz" "$ASSETS/boot.scr" "$ASSETS/manifest.json")
    fi
    if [[ "$MODE" == build && "$UPGRADE" == 1 ]]; then
        REQUIRED_FILES+=("$ASSETS/boot.scr")
    fi
    for file in "${REQUIRED_FILES[@]}"; do
        [[ -f "$file" ]] || {
            echo "Board file missing: $file. See README.md for image import." >&2
            exit 1
        }
    done
fi
ensure_openwrt_checkout "$TREE"
echo "OpenWrt: $OPENWRT_COMMIT at $TREE"
[[ "$MODE" != fetch ]] || exit 0
ARGS=(--openwrt-tree "$TREE" --dts "$DTS" --config "$PROJECT_DIR/configs/openwrt-25.12.5-cn.config"
      --components-only --update-feeds --jobs "$JOBS" --output-dir "$OUT")
[[ "$MODE" != prepare ]] || ARGS+=(--prepare-only)
((UPGRADE == 0)) || ARGS+=(--experimental-sysupgrade --boot-script "$ASSETS/boot.scr")
"$PROJECT_DIR/build.sh" "${ARGS[@]}" "${EXTRA[@]}"
[[ "$MODE" == build && "$COMPONENTS_ONLY" == 0 ]] || exit 0
IMAGE="openwrt-${OPENWRT_TAG#v}-umi-um3568m2.img"
BUILD_STAGE=firmware-packaging
trap 'result=$?; printf "stage=%s\nexit_status=%s\n" "$BUILD_STAGE" "$result" > "$OUT/build-status.txt"' EXIT
python3 "$PROJECT_DIR/scripts/assemble_bundled_image.py" \
    --components "$OUT/firmware-components" \
    --assets "$ASSETS" \
    --output "$OUT/$IMAGE"
(cd "$OUT" && sha256sum -c "$IMAGE.sha256")
"$PROJECT_DIR/tools/verify-image.sh" "$OUT/$IMAGE"
BUILD_STAGE=complete
