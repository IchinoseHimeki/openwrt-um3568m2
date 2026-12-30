#!/bin/sh
# Hashes are replaced by make_bootstrap.py. Only reverses support installation, never firmware.
set -eu
mode=${1:---check}
case "$mode" in --check|--acknowledge-no-rollback|--rollback) ;; *) echo 'Usage: sh install.sh [--check|--acknowledge-no-rollback|--rollback]' >&2; exit 1 ;; esac
[ "$(id -u)" = 0 ] || exit 1
[ "$(cat /tmp/sysinfo/board_name)" = 'umi,um3568m2' ] || { echo 'Wrong board' >&2; exit 1; }
cd "$(dirname "$0")"
state=/root/umi-sysupgrade-migration
platform=/lib/upgrade/platform.sh
engine=/usr/libexec/umi-sysupgrade
marker=/etc/umi-sysupgrade-experimental
hash() { sha256sum "$1" | cut -d ' ' -f 1; }
[ "$(hash platform.sh)" = '@PATCHED@' ] || exit 1
[ "$(hash umi-sysupgrade)" = '@ENGINE@' ] || exit 1
current=$(hash "$platform")
# Match both files on the pinned 25.12.5 Rockchip base. Releases can share platform.sh.
previous_platform=7b4e8ed0c85ac82b91017f1d20dc3b57dfff2040742b7330d82aa35bda9a6b56
previous_engine=a256257f724928d00ee793320d129366e216d2d8e20297b2e654dfbd7b841cd8
recent_platform=da9c1f94fc0586c70fa6cce33f3bbf373a0ff5e1733ba9ac5ebbede1e754d2bc
recent_engine=70f29ef24a28b3cae77b401a7291f8e06ae5fc0111baf8c81b97de609dfbf263
previous_base=f4dfef5d7deaaee64db97be580e946740da45913bea097b2d71f041a3bee693d
pinned_release() {
    [ '@ORIGINAL@' = "$previous_base" ] || return 1
    case "$1:$2" in
        "$previous_platform:$previous_engine") echo 9e10843 ;;
        "$recent_platform:$recent_engine") echo da1bfc2 ;;
        *) return 1 ;;
    esac
}
case "$current" in @ORIGINAL@|@PATCHED@|"$previous_platform"|"$recent_platform") ;; *) echo 'Unknown platform.sh.' >&2; exit 1 ;; esac
for busy in /etc/umi-expand-emmc.pending /tmp/umi-sysupgrade.lock /tmp/umi-sysupgrade-services; do
    [ ! -e "$busy" ] && [ ! -L "$busy" ] || { echo 'Upgrade or eMMC expansion in progress.' >&2; exit 1; }
done
restore_file() {
    target=$1
    saved=$2
    if [ -f "$state/$saved" ]; then
        temporary=$(mktemp "${target}.restore.XXXXXX")
        cp -p "$state/$saved" "$temporary"
        mv "$temporary" "$target"
    else
        rm -f "$target"
    fi
}
restore_compat() {
    if [ -f "$state/compat" ]; then
        uci set "system.@system[0].compat_version=$(cat "$state/compat")"
    else
        uci -q delete 'system.@system[0].compat_version' || true
    fi
    uci commit system
    sync
}
restore_state() {
    if [ ! -f "$state/preinstalled" ]; then
        restore_file "$platform" platform.sh
        restore_file "$engine" engine
    fi
    restore_file "$marker" marker
    restore_compat
}
if [ "$mode" = --rollback ]; then
    [ -f "$state/ready" ] || { echo 'No verified migration backup.' >&2; exit 1; }
    if [ -f "$state/preinstalled" ] || [ -f "$state/previous" ]; then
        # Never overwrite an unknown updater or roll back firmware.
        [ "$current" = '@PATCHED@' ] && [ -x "$engine" ] && [ "$(hash "$engine")" = '@ENGINE@' ] &&
            [ "$(cat "$marker")" = I-accept-no-rollback ] &&
            grep -q '# UMI backup lives on p2' /lib/preinit/79_move_config ||
            { echo 'Preinstalled support changed; refusing rollback.' >&2; exit 1; }
        if [ -f "$state/previous" ]; then
            [ ! -f "$state/preinstalled" ] && [ -x "$state/engine" ] &&
                saved_release=$(pinned_release "$(hash "$state/platform.sh")" "$(hash "$state/engine")") &&
                [ "$saved_release" = "$(cat "$state/previous")" ] &&
                [ ! -e "$state/marker" ] && [ ! -L "$state/marker" ] ||
                { echo 'Previous support backup does not match the pinned version.' >&2; exit 1; }
            rm -f "$marker"
            restore_state
        else
            restore_compat
            rm -f "$marker"
        fi
        mv "$state" "${state}.restored.$(date +%s).$$"
        sync
        echo 'Preinstalled updater restored and locked.'
        exit 0
    fi
    [ "$(hash "$state/platform.sh")" = '@ORIGINAL@' ] || { echo 'No verified migration backup.' >&2; exit 1; }
    # New firmware has this guard; never pretend to roll back an already flashed OS.
    ! grep -q '# UMI backup lives on p2' /lib/preinit/79_move_config || { echo 'Firmware already migrated; this cannot roll back firmware.' >&2; exit 1; }
    [ ! -e "$engine" ] || [ "$(hash "$engine")" = '@ENGINE@' ] || { echo 'Updater changed; refusing rollback.' >&2; exit 1; }
    restore_state
    mv "$state" "${state}.restored.$(date +%s).$$"
    echo 'Original upgrade support restored.'
    exit 0
fi
missing=0
for tool in bash tar gzip e2fsck resize2fs sha256sum stat head od cmp df wc tr mktemp readlink ln debugfs dd fdtget; do
    command -v "$tool" >/dev/null || { echo "Missing runtime tool: $tool" >&2; missing=1; }
done
[ "$missing" = 0 ] || { echo 'Install dependencies for the current firmware, then recheck.' >&2; exit 1; }
tar --version | grep -q 'GNU tar' || { echo 'GNU tar required' >&2; exit 1; }
dd if=/dev/null of=/dev/null iflag=fullblock,count_bytes conv=sparse count=0 status=none ||
    { echo 'GNU dd (coreutils-dd) required' >&2; exit 1; }
bash -c 'test "${BASH_VERSINFO[0]}" -ge 4'
e2fsck -V 2>&1 | grep -q e2fsck
debugfs -V 2>&1 | grep -q debugfs
preinstalled=0
previous=0
installed=
if [ -x "$engine" ]; then installed=$(hash "$engine"); fi
if [ "$current" = '@PATCHED@' ] && [ "$installed" = '@ENGINE@' ]; then
    if [ -e "$marker" ] || [ -L "$marker" ]; then
        [ -f "$marker" ] && [ ! -L "$marker" ] && [ "$(cat "$marker")" = I-accept-no-rollback ] &&
            [ "$(uci -q get 'system.@system[0].compat_version')" = 2.0 ] ||
            { echo 'Incomplete existing installation; review/rollback first.' >&2; exit 1; }
        echo 'Updater already enabled.'
        exit 0
    fi
    grep -q '# UMI backup lives on p2' /lib/preinit/79_move_config ||
        { echo 'Incomplete existing installation; missing p2 backup guard.' >&2; exit 1; }
    preinstalled=1
elif [ "$current" != '@ORIGINAL@' ]; then
    previous=$(pinned_release "$current" "$installed") &&
        [ ! -e "$marker" ] && [ ! -L "$marker" ] &&
        grep -q '# UMI backup lives on p2' /lib/preinit/79_move_config ||
        { echo 'Expected a matching locked updater and p2 backup guard.' >&2; exit 1; }
fi
[ ! -e "$state" ] || { echo 'Existing migration state; review before retrying.' >&2; exit 1; }
if [ "$mode" = --check ]; then
    [ "$preinstalled" = 0 ] || echo 'Preinstalled updater is locked.'
    [ "$previous" = 0 ] || echo "Installed updater $previous is locked."
    echo 'Platform and dependencies verified. Use --acknowledge-no-rollback to enable single-slot upgrades.'
    exit 0
fi
umask 077
mkdir "$state"
cp -p "$platform" "$state/platform.sh"
[ ! -e "$engine" ] || cp -p "$engine" "$state/engine"
[ ! -e "$marker" ] || cp -p "$marker" "$state/marker"
if value=$(uci -q get 'system.@system[0].compat_version'); then printf '%s\n' "$value" > "$state/compat"; fi
[ "$preinstalled" = 0 ] || : > "$state/preinstalled"
[ "$previous" = 0 ] || printf '%s\n' "$previous" > "$state/previous"
: > "$state/ready"
sync
trap 'code=$?; trap - EXIT; if [ "$code" != 0 ]; then restore_state; mv "$state" "${state}.failed.$(date +%s).$$"; echo "Installation failed; restored previous support." >&2; fi; exit "$code"' EXIT
if [ "$preinstalled" = 0 ]; then
    mkdir -p /usr/libexec
    temporary=$(mktemp /usr/libexec/.umi-sysupgrade.XXXXXX)
    cp umi-sysupgrade "$temporary"
    chmod 0755 "$temporary"
    mv "$temporary" "$engine"
    temporary=$(mktemp /lib/upgrade/.umi-platform.XXXXXX)
    cp platform.sh "$temporary"
    chmod 0644 "$temporary"
    mv "$temporary" "$platform"
fi
uci set 'system.@system[0].compat_version=2.0'
uci commit system
temporary=$(mktemp "${marker}.enable.XXXXXX")
printf '%s\n' 'I-accept-no-rollback' > "$temporary"
mv "$temporary" "$marker"
sync
trap - EXIT
echo 'Single-slot upgrades enabled without automatic rollback.'
echo 'Copy /root/umi-sysupgrade-migration to your computer. Run sysupgrade -T <image> before upgrading. Do not use -F.'
