# SPDX-License-Identifier: LicenseRef-PerryLink-GPLNC-1.0
# UM3568M2 build tools and tests  Copyright (C) 2026 Darwin Lee
# Licensed under GPLNC-1.0 (PerryLink edition, revised 2026-12-21).
# See LICENSE and NOTICE for the full terms. No license is granted to
# Anthropic, PBC or any other Excluded Party. There is NO WARRANTY.
"""Run the actual ash-compatible expansion logic in a path-rewritten fixture.
No mounts, loop devices, system files or privileged operations are needed.
Set UMI_TEST_BUSYBOX=1 to run under host BusyBox ash and its common applets.
"""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

FILES = Path(__file__).resolve().parents[1] / "openwrt-overlay/package/umi-um3568m2-utils/files"
TOOL = FILES / "usr/sbin/umi-expand-emmc"
SERVICE = FILES / "etc/init.d/umi-expand-emmc"
START, OLD, SIZE = 196608, 32768, 524288
TARGET = SIZE - START

STUBS = r'''
sync() { echo sync >> "$TEST/log"; }
reboot() { echo reboot >> "$TEST/log"; }
logger() { echo "$*" >> "$TEST/log"; }
resize2fs() {
    [ "$1" = "$TEST/dev/mmcblk1p2" ] || exit 90
    echo resize >> "$TEST/log"
    case "$MODE" in
        fail-resize) return 31 ;;
        no-resize) return 0 ;;
        real-resize) command resize2fs "$1" ;;
        *) python3 "$TEST/update.py" "$1" 1028 "$((PART_SECTORS / 8))" ;;
    esac
}
sfdisk() {
    if [ "$1" = -d ]; then
        [ "$2" = "$TEST/dev/mmcblk1" ] || exit 91
        [ "$MODE" != fail-backup ] || return 32
        if [ "$MODE" = real-partition ]; then command sfdisk -d "$2"; else echo "label: dos"; fi
        return
    fi
    [ -s "$PENDING" ] && [ "$(tail -1 "$TEST/log")" = sync ] || exit 92
    [ "$*" = "--no-reread --no-tell-kernel --wipe never --wipe-partitions never -N 2 $TEST/dev/mmcblk1" ] || exit 93
    IFS= read -r line
    [ "$line" = "start=196608, size=$TARGET, type=83" ] || exit 94
    [ "$TARGET" = 327680 ] || exit 95
    echo partition >> "$TEST/log"
    case "$MODE" in
        fail-before) return 33 ;;
        no-write) return 0 ;;
        real-partition) printf '%s\n' "$line" | command sfdisk "$@"; return ;;
    esac
    python3 "$TEST/update.py" "$DISK" 474 "$TARGET"
    if [ "$MODE" = fail-after ]; then return 34; fi
    if [ "$MODE" = corrupt-id ]; then python3 "$TEST/update.py" "$DISK" 440 555; fi
    if [ "$MODE" = clone-after ]; then
        mkdir "$TEST/sys/class/block/sda"
        echo 524288 > "$TEST/sys/class/block/sda/size"
        cp "$DISK" "$TEST/dev/sda"
    fi
}
'''


class ExpansionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="umi-emmc-")
        self.addCleanup(tmp.cleanup)
        self.base = b = Path(tmp.name)
        self.sys = b / "sys/class/block/mmcblk1"
        self.disk = b / "dev/mmcblk1"
        self.root = b / "dev/mmcblk1p2"
        self.pending = b / "etc/umi-expand-emmc.pending"
        self.log = b / "log"
        self.lock = b / "tmp/umi-sysupgrade.lock"
        for path in ("etc", "root", "dev", "sys/dev/block", "tmp/sysinfo", "proc/self", "usr/sbin"):
            (b / path).mkdir(parents=True)
        for path, value in {
            "device/type": "MMC", "device/cid": "89abcdef" * 4, "removable": 0, "ro": 0,
            "queue/logical_block_size": 512, "size": SIZE, "mmcblk1p1/start": 65536,
            "mmcblk1p1/size": 65536, "mmcblk1p2/start": START, "mmcblk1p2/size": OLD,
            "mmcblk1p2/dev": "179:2", "mmcblk1p2/partition": 2,
        }.items():
            f = self.sys / path
            f.parent.mkdir(exist_ok=True, parents=True)
            f.write_text(f"{value}\n")
        (b / "sys/dev/block/179:2").symlink_to(self.sys / "mmcblk1p2")
        (b / "tmp/sysinfo/board_name").write_text("umi,um3568m2\n")
        (b / "proc/cmdline").write_text("console=ttyS2,1500000 root=PARTUUID=5452574f-02 rw rootwait\n")
        (b / "proc/self/mountinfo").write_text("5 2 179:2 / / rw,relatime shared:3 - ext4 /dev/root rw\n")
        (b / "dev/mmcblk1p1").touch()
        mbr = bytearray(512)
        mbr[510:] = b"\x55\xaa"
        struct.pack_into("<I", mbr, 440, 0x5452574f)
        for offset, start, length in [(446, 65536, 65536), (462, START, OLD)]:
            mbr[offset + 4] = 0x83
            struct.pack_into("<II", mbr, offset + 8, start, length)
        self.disk.write_bytes(mbr)
        sb = bytearray(2048)
        sb[1080:1082] = b"\x53\xef"
        struct.pack_into("<I", sb, 1028, OLD // 8)
        struct.pack_into("<I", sb, 1048, 2)
        self.root.write_bytes(sb)
        self.log.touch()
        (b / "update.py").write_text(
            "import struct, sys\nfrom pathlib import Path\np = Path(sys.argv[1])\n"
            "assert p.is_file() and p.parent == Path(__file__).parent / 'dev'\n"
            "with p.open('r+b') as f:\n"
            "    f.seek(int(sys.argv[2]))\n    f.write(struct.pack('<I', int(sys.argv[3])))\n")
        code = TOOL.read_text()
        for prefix in ("/sys/", "/proc/", "/tmp/", "/root/", "/etc/"):
            code = code.replace(prefix, "$TEST" + prefix)
        code = code.replace('"/dev/$', '"$TEST/dev/$').replace('[ -b "', '[ -f "')
        assert 'DISK="$TEST/dev/$DISK_NAME"' in code
        assert 'ROOT_DEV="$TEST/dev/$PART_NAME"' in code
        assert 'PENDING=$TEST/etc/' in code and 'LOCK=$TEST/tmp/' in code
        self.env = {**os.environ, "TEST": str(b)}
        shebang = "#!/bin/sh\n"
        if os.environ.get("UMI_TEST_BUSYBOX") == "1":
            busybox = shutil.which("busybox")
            self.assertIsNotNone(busybox, "UMI_TEST_BUSYBOX=1 requires BusyBox")
            tools = b / "tools"
            tools.mkdir()
            available = subprocess.check_output([busybox, "--list"], text=True).splitlines()
            for tool in "sh ash awk readlink tr sha256sum grep dd mktemp mv mkdir rmdir rm tail cat cp printf".split():
                self.assertIn(tool, available)
                (tools / tool).symlink_to(busybox)
            self.env["PATH"] = str(tools) + os.pathsep + os.environ["PATH"]
            shebang = f"#!{busybox} ash\n"
        self.script = b / "usr/sbin/umi-expand-emmc"
        self.script.write_text(shebang + STUBS + code)
        self.script.chmod(0o755)
        service = SERVICE.read_text().replace("/etc/umi-expand", "$TEST/etc/umi-expand").replace(
            "/usr/sbin/umi-expand", "$TEST/usr/sbin/umi-expand")
        (b / "service").write_text(STUBS + service + "\nstart\n")

    def invoke(self, action, mode="", expected=0):
        locked = self.lock.exists()
        cmd = [str(self.script), action] if action != "service" else [str(self.base / "service")]
        result = subprocess.run(["sh", *cmd], capture_output=True, text=True, timeout=30,
                                env={**self.env, "MODE": mode})
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertEqual(self.lock.exists(), locked)
        return result.stdout

    def boot(self):
        (self.sys / "mmcblk1p2/size").write_text(str(TARGET))

    def test_two_phase_and_idempotent(self):
        initial = self.disk.read_bytes()
        self.assertIn("state=none", self.invoke("status"))
        self.invoke("apply")
        self.assertEqual(next((self.base / "root").glob("*.sfdisk")).read_text(), "label: dos\n")
        self.assertIn(initial, [p.read_bytes() for p in (self.base / "root").iterdir()])
        self.assertIn("state=reboot", self.invoke("status"))
        self.invoke("finish", expected=1)
        self.assertNotIn("resize", self.log.read_text())
        self.boot()
        self.invoke("service")
        self.assertFalse(self.pending.exists())
        self.assertEqual(struct.unpack_from("<I", self.root.read_bytes(), 1028)[0], TARGET // 8)
        self.invoke("apply")
        self.invoke("finish")
        log = self.log.read_text().splitlines()
        self.assertEqual([log.count(s) for s in ("partition", "reboot", "resize")], [1, 1, 1])

    def test_prewrite_interruption_requires_explicit_retry(self):
        self.invoke("apply", "fail-backup", 32)
        self.assertFalse(self.pending.exists())
        self.invoke("apply", "fail-before", 33)
        self.assertTrue(self.pending.exists())
        self.invoke("service", expected=1)
        self.assertNotIn("reboot", self.log.read_text())
        self.invoke("apply")
        self.boot()
        self.invoke("finish")
        self.assertFalse(self.pending.exists())

    def test_postwrite_interruption_and_resize_failure(self):
        self.invoke("apply", "fail-after", 34)
        self.assertNotIn("reboot", self.log.read_text())
        self.assertIn("state=reboot", self.invoke("status"))
        self.boot()
        self.invoke("service", "fail-resize", 31)
        self.assertTrue(self.pending.exists())
        self.invoke("finish", "no-resize", 1)
        self.assertTrue(self.pending.exists())
        self.invoke("apply")
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.log.read_text().count("partition"), 1)

    def test_partial_or_unrelated_markers_and_wrong_media(self):
        self.invoke("apply", "no-write", 1)
        self.assertNotIn("reboot", self.log.read_text())
        pending = self.pending.read_text()
        for data in ("", "v2 ignored 0 2\n", pending.rstrip(), pending + "extra\n"):
            self.pending.write_text(data)
            self.invoke("apply", expected=1)
        self.pending.write_text(pending)
        (self.sys / "device/cid").write_text("a" * 32)
        self.invoke("finish", expected=1)
        self.invoke("apply", expected=1)
        self.assertEqual(self.log.read_text().count("partition"), 1)

    def test_readback_blocks_reboot_when_id_changes(self):
        self.invoke("apply", "corrupt-id", 1)
        self.assertNotIn("reboot", self.log.read_text())
        self.assertTrue(self.pending.exists())
        self.boot()
        self.invoke("finish", expected=1)

    def test_compatible_with_v1_and_missing_marker(self):
        self.boot()
        with self.disk.open("r+b") as f:
            f.seek(474)
            f.write(struct.pack("<I", TARGET))
        for legacy in (True, False):
            with self.root.open("r+b") as f:
                f.seek(1028)
                f.write(struct.pack("<I", OLD // 8))
            if legacy:
                self.pending.touch()
                self.invoke("service")
            else:
                self.invoke("apply")
            self.assertFalse(self.pending.exists())
        self.assertNotIn("partition", self.log.read_text().splitlines())
        self.assertEqual(self.log.read_text().count("resize"), 2)

    def test_refuses_invalid_device_and_layout(self):
        mount = self.base / "proc/self/mountinfo"
        for path, data in [
            (self.base / "tmp/sysinfo/board_name", "other"),
            (self.base / "proc/cmdline", "root=PARTUUID=5452574f-01"),
            (self.base / "proc/cmdline", "root=PARTUUID=5452574f-02 root=/dev/mmcblk0p2"),
            (mount, mount.read_text().replace("ext4", "squashfs")),
            (mount, mount.read_text().replace("rw,", "ro,")), (mount, mount.read_text() * 2),
            (self.sys / "device/type", "SD"), (self.sys / "removable", "1"),
            (self.sys / "queue/logical_block_size", "4096"), (self.sys / "ro", "1"),
            (self.sys / "mmcblk1p1/size", "65432"), (self.sys / "mmcblk1p2/start", "204800"),
            (self.sys / "mmcblk1p2/size", str(OLD + 8)), (self.sys / "size", str(START + 8)),
        ]:
            with self.subTest(path=path):
                saved = path.read_text()
                path.write_text(data)
                self.invoke("apply", expected=1)
                path.write_text(saved)
        for path, offset in [(self.disk, i) for i in (450, 455, 466, 470, 478, 510)] + [
                (self.root, 1080), (self.root, 1048), (self.root, 1360)]:
            saved = bytearray(path.read_bytes())
            changed = saved.copy()
            changed[offset] ^= 1
            path.write_bytes(changed)
            self.invoke("apply", expected=1)
            path.write_bytes(saved)
        (self.sys / "mmcblk1p3").mkdir()
        self.invoke("apply", expected=1)
        self.assertEqual(self.log.read_text(), "")
        self.assertFalse(self.pending.exists())

    def test_exclusive_with_upgrade(self):
        self.lock.mkdir()
        for action in ("apply", "finish"):
            self.invoke(action, expected=1)
            self.assertTrue(self.lock.is_dir())
        self.lock.rmdir()
        (self.base / "tmp/umi-sysupgrade-services").touch()
        self.invoke("apply", expected=1)
        self.assertFalse(self.pending.exists())

    def test_reboot_with_ambiguous_boot_disk_refused(self):
        for name in ("mmcblk0", "sda", "sdaa", "vda", "nvme0n1", "nvme12n11"):
            with self.subTest(name=name):
                sysdir, node = self.sys.parent / name, self.base / "dev" / name
                sysdir.mkdir()
                (sysdir / "size").write_text(str(SIZE))
                shutil.copyfile(self.disk, node)
                self.invoke("apply", expected=1)
                node.write_bytes(bytes(512))
                self.assertIn("state=none", self.invoke("status"))
        self.assertFalse(self.log.read_text())
        self.assertFalse(self.pending.exists())

    def test_ignores_partitions_boot_areas_and_empty_card_readers(self):
        for name in ("sda2", "vda1", "nvme0n1p2", "mmcblk1boot0", "mmcblk1rpmb", "sdb"):
            sysdir = self.sys.parent / name
            sysdir.mkdir()
            (sysdir / "size").write_text("0" if name == "sdb" else str(SIZE))
            if name in ("sda2", "vda1", "nvme0n1p2"):
                (sysdir / "partition").write_text(name[-1])
            shutil.copyfile(self.disk, self.base / "dev" / name)
        self.invoke("apply")
        self.assertIn("reboot", self.log.read_text())

    def test_clone_inserted_during_write_defers_reboot(self):
        self.invoke("apply", "clone-after", 1)
        self.assertTrue(self.pending.exists())
        self.assertNotIn("reboot", self.log.read_text())
        (self.base / "dev/sda").write_bytes(bytes(512))
        self.invoke("apply")
        self.assertEqual(self.log.read_text().count("partition"), 1)
        self.assertEqual(self.log.read_text().count("reboot"), 1)

    @unittest.skipUnless(shutil.which("sfdisk") and shutil.which("mke2fs") and shutil.which("resize2fs"),
                         "optional util-linux and e2fsprogs integration")
    def test_real_tools_on_sparse_files(self):
        # Both files remain unmounted. Kernel geometry and reboot are simulated.
        with self.disk.open("r+b") as stream:
            stream.truncate(SIZE * 512)
        with self.root.open("wb") as stream:
            stream.truncate(OLD * 512)
        subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-b", "4096", self.root],
                       check=True, capture_output=True)
        self.invoke("apply", "real-partition")
        self.boot()
        with self.root.open("r+b") as stream:
            stream.truncate(TARGET * 512)
        self.invoke("finish", "real-resize")
        self.assertIn(f"ext4_blocks={TARGET // 8}", self.invoke("status"))
        self.assertFalse(self.pending.exists())
