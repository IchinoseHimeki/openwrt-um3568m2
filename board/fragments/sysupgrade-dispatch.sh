# BEGIN UMI SYSUPGRADE V1
# Requires scripts/install_sysupgrade.py; generic functions are renamed, not deleted.
if [ "$(board_name)" = "umi,um3568m2" ]; then
    RAMFS_COPY_BIN="$RAMFS_COPY_BIN bash tar gzip sha256sum stat head od cmp e2fsck resize2fs df wc tr mktemp readlink ln dd debugfs fdtget"
    RAMFS_COPY_DATA="$RAMFS_COPY_DATA /usr/libexec/umi-sysupgrade /etc/umi-sysupgrade-experimental /etc/umi-expand-emmc.pending /etc/e2fsck.conf"
fi

platform_pre_upgrade() {
    if [ "$(board_name)" = "umi,um3568m2" ]; then
        if /usr/libexec/umi-sysupgrade capture-services > /tmp/umi-sysupgrade-services; then
            # Retain the selected upgrade path across pivot_root even if the
            # board_name lookup fails in RAM. The updater rechecks the board.
            export UMI_RAM_UPGRADE=1
            return 0
        fi
        echo 'UMI: cannot capture service state; refusing to proceed.' >&2
        while :; do sleep 60; done
    elif type rockchip_platform_pre_upgrade >/dev/null 2>&1; then
        rockchip_platform_pre_upgrade "$@"
    fi
}

platform_check_image() {
    if [ "$(board_name)" = "umi,um3568m2" ]; then
        /usr/libexec/umi-sysupgrade check "$1" || return 74
    else
        rockchip_platform_check_image "$@"
    fi
}

umi_upgrade_selected() {
    [ "${UMI_RAM_UPGRADE:-0}" = 1 ] || [ -e /tmp/umi-sysupgrade-services ] || [ "$(board_name)" = "umi,um3568m2" ]
}

platform_do_upgrade() {
    if umi_upgrade_selected; then
        [ "$(board_name)" = "umi,um3568m2" ] && /usr/libexec/umi-sysupgrade write "$1" && return 0
        echo 'UMI upgrade failed. No automatic reboot. Recover using console/Maskrom.' >&2
        # do_stage2 ignores a nonzero platform return and reboots regardless.
        # Do not return to it after a failed write. External watchdogs may still reset.
        while :; do sleep 60; done
    else
        rockchip_platform_do_upgrade "$@"
    fi
}

platform_copy_config() {
    if ! umi_upgrade_selected; then
        rockchip_platform_copy_config "$@"
    fi
    # UMI places sysupgrade.tgz on p2 for the normal preinit restore.
}
# END UMI SYSUPGRADE V1
