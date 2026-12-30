#!/usr/bin/env bash
# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
set -Eeuo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$PROJECT/scripts/openwrt_source.sh"
JOBS=2
OUT=""
LOCAL_SOURCE=""
INPUT=()
OPTIONS=()

usage() {
    cat <<'EOF'
Usage: ./firmware.sh [--vendor-zip FILE | --image FILE] [--jobs N]
                     [--output-dir DIR] [--dummy-source DIR] [--prepare-only]
                     [--experimental-sysupgrade]

Build an eMMC image in a fresh workspace. Default input is
vendor/RKDevTool_Release_v2.86.zip or previously imported vendor/local/.
--dummy-source clones OpenWrt and its feeds from a local checkout.
--prepare-only stops after board changes and defconfig, before make download.
--experimental-sysupgrade also builds the locked updater and upgrade archive.
EOF
}

while (($#)); do
    case "$1" in
        --vendor-zip|--image|--jobs|--output-dir|--dummy-source)
            [[ $# -ge 2 && -n "$2" ]] || { echo "Missing value for $1" >&2; exit 2; }
            case "$1" in
                --vendor-zip|--image)
                    ((${#INPUT[@]} == 0)) || { echo "Choose one board input." >&2; exit 2; }
                    INPUT=("$1" "$2") ;;
                --jobs) JOBS="$2" ;;
                --output-dir) OUT="$2" ;;
                --dummy-source) LOCAL_SOURCE="$(realpath -e -- "$2")" ;;
            esac
            shift 2 ;;
        --experimental-sysupgrade|--prepare-only) OPTIONS+=("$1"); shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

[[ $EUID -ne 0 ]] || { echo "Run OpenWrt builds as a regular user." >&2; exit 1; }
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || { echo "Expected a positive job count." >&2; exit 2; }
[[ -z "$OUT" || ( ! -e "$OUT" && ! -L "$OUT" ) ]] || { echo "Choose a new output directory: $OUT" >&2; exit 1; }
ZIP="$PROJECT/vendor/RKDevTool_Release_v2.86.zip"
if ((${#INPUT[@]} == 0)) && [[ -f "$ZIP" ]]; then
    INPUT=(--vendor-zip "$ZIP")
fi
if ((${#INPUT[@]} == 0)) && [[ ! -f "$PROJECT/vendor/local/manifest.json" ]]; then
    echo "Provide --vendor-zip FILE or --image FILE, or place the vendor ZIP at $ZIP." >&2
    exit 1
fi

mkdir -p "$PROJECT/work"
WORK="$(mktemp -d "$PROJECT/work/firmware.XXXXXXXX")"
TREE="$WORK/openwrt"
OUT="${OUT:-$PROJECT/out/${WORK##*/}}"
ASSETS="$PROJECT/vendor/local"
printf 'Workspace: %s\nOutput: %s\n' "$WORK" "$OUT"
if ((${#INPUT[@]})); then
    ASSETS="$WORK/board"
    python3 "$PROJECT/scripts/extract_boot_template.py" "${INPUT[@]}" --with-dts --output "$ASSETS"
fi

if [[ -n "$LOCAL_SOURCE" ]]; then
    prepare_local_openwrt "$LOCAL_SOURCE" "$WORK"
    OPTIONS+=(--skip-feeds)
fi

exec "$PROJECT/tools/build-public.sh" --tree "$TREE" --assets "$ASSETS" \
    --output-dir "$OUT" --jobs "$JOBS" "${OPTIONS[@]}"
