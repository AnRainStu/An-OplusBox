"""核心解析器的自检：python -m unittest discover -s tests"""

from __future__ import annotations

import gzip
import json
import lzma
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ans_oplusbox.core import (
    apps,
    arb,
    backup,
    bootimg,
    device,
    flash,
    logs,
    payload,
    tools,
)
from ans_oplusbox.core.files import _parse_ls_line
from ans_oplusbox.core.proc import BoxError, format_command

# ---------- 构造最小 protobuf ----------


def varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def field(number: int, payload: bytes) -> bytes:
    return varint(number << 3 | 2) + varint(len(payload)) + payload


def number_field(number: int, value: int) -> bytes:
    return varint(number << 3) + varint(value)


def extent(start: int, count: int) -> bytes:
    return number_field(1, start) + number_field(2, count)


def operation(kind: int, offset: int, data: bytes, start: int, count: int) -> bytes:
    body = number_field(1, kind) + number_field(2, offset) + number_field(3, len(data))
    body += field(6, extent(start, count))
    return field(8, body)


def partition(name: str, size: int, ops: list[bytes]) -> bytes:
    return field(1, name.encode()) + field(7, number_field(1, size)) + b"".join(ops)


def make_payload(path: Path) -> None:
    first = b"A" * 4096
    second = lzma.compress(b"B" * 4096)
    manifest = field(
        13,
        partition(
            "boot",
            3 * 4096,
            [
                operation(payload.OP_REPLACE, 0, first, 0, 1),
                operation(payload.OP_REPLACE_XZ, len(first), second, 1, 1),
                operation(payload.OP_ZERO, 0, b"", 2, 1),
            ],
        ),
    )
    path.write_bytes(
        b"CrAU"
        + (2).to_bytes(8, "big")
        + len(manifest).to_bytes(8, "big")
        + manifest
        + first
        + second
    )


def make_shifted_payload(path: Path) -> None:
    """签名长度在 manifest 之前（部分 OEM / 自编译 ROM 的布局）。"""
    first = b"C" * 4096
    manifest = field(
        13, partition("boot", 4096, [operation(payload.OP_REPLACE, 0, first, 0, 1)])
    )
    signature = b"\x00" * 267
    path.write_bytes(
        b"CrAU"
        + (2).to_bytes(8, "big")
        + len(manifest).to_bytes(8, "big")
        + len(signature).to_bytes(4, "big")
        + manifest
        + signature
        + first
    )


class PayloadTest(unittest.TestCase):
    def test_unpack_ota_zip_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src = folder / "payload.bin"
            make_payload(src)
            ota = folder / "ota.zip"
            seen = []
            for index, member in enumerate(("payload.bin", "firmware/payload.bin")):
                with self.subTest(member=member):
                    with ZipFile(ota, "w", compression=ZIP_DEFLATED) as archive:
                        archive.write(src, member)

                    seen.clear()
                    outdir = folder / str(index)
                    summary = bootimg.unpack(
                        ota,
                        outdir,
                        log=lambda _: None,
                        progress=lambda done, total, _: seen.append((done, total)),
                    )
                    images = Path(summary["输出"])
                    self.assertEqual(summary["分区"], 1)
                    self.assertEqual(
                        (images / "boot.img").read_bytes(),
                        b"A" * 4096 + b"B" * 4096 + b"\0" * 4096,
                    )
                    self.assertEqual(list(outdir.iterdir()), [images])
                    self.assertIn((1, 3), seen)
                    self.assertEqual(seen[-1], (3, 3))

    def test_parallel_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "payload.bin"
            blocks = {
                name: name.encode().ljust(4096, b"\0") for name in ("a", "b", "c")
            }
            manifest = b"".join(
                field(
                    13,
                    partition(
                        name,
                        4096,
                        [operation(payload.OP_REPLACE, 0, data, 0, 1)],
                    ),
                )
                for name, data in blocks.items()
            )
            body = b"".join(blocks.values())
            src.write_bytes(
                b"CrAU"
                + (2).to_bytes(8, "big")
                + len(manifest).to_bytes(8, "big")
                + manifest
                + body
            )
            seen = []
            files = payload.extract(
                src,
                Path(tmp) / "out",
                log=lambda _: None,
                progress=lambda done, total, label: seen.append((done, total)),
                workers=3,
            )
            self.assertEqual(len(files), 3)
            self.assertEqual(seen[-1][0], seen[-1][1])
            self.assertEqual({p.name for p in files}, {"a.img", "b.img", "c.img"})

    def test_extract_shifted_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "payload.bin"
            make_shifted_payload(src)
            files = payload.extract(src, Path(tmp) / "out", log=lambda _: None)
            self.assertEqual(files[0].read_bytes(), b"C" * 4096)

    def test_extract_replace_and_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "payload.bin"
            make_payload(src)
            logs: list[str] = []
            files = payload.extract(src, Path(tmp) / "out", log=logs.append)
            self.assertEqual([f.name for f in files], ["boot.img"])
            data = files[0].read_bytes()
            self.assertEqual(len(data), 3 * 4096)
            self.assertEqual(data[:4096], b"A" * 4096)
            self.assertEqual(data[4096:8192], b"B" * 4096)
            self.assertEqual(data[8192:], b"\x00" * 4096)


# ---------- 构造最小 boot 镜像 ----------


def cpio_newc(entries: list[tuple[str, bytes, int]]) -> bytes:
    out = bytearray()

    def add(name: bytes, body: bytes, mode: int) -> None:
        header = b"070701"
        for value in (0, mode, 0, 0, 1, 0, len(body), 0, 0, 0, 0, len(name) + 1, 0):
            header += f"{value:08x}".encode()
        out.extend(header + name + b"\x00")
        out.extend(b"\x00" * (-len(out) % 4))
        out.extend(body)
        out.extend(b"\x00" * (-len(out) % 4))

    for name, body, mode in entries:
        add(name.encode(), body, mode)
    add(b"TRAILER!!!", b"", 0)
    return bytes(out)


def make_boot_image(path: Path) -> tuple[bytes, bytes]:
    kernel = b"K" * 100
    archive = cpio_newc([("init", b"hello\n", 0o100755)])
    ramdisk = gzip.compress(archive)
    header = bytearray(4096)
    header[0:8] = b"ANDROID!"
    struct.pack_into("<I", header, 8, len(kernel))
    struct.pack_into("<I", header, 12, len(ramdisk))
    struct.pack_into("<I", header, 16, 12 << 11)
    struct.pack_into("<I", header, 20, 1584)
    struct.pack_into("<I", header, 40, 4)
    header[44 : 44 + 12] = b"console=tty0"
    body = bytearray(header)
    body.extend(kernel)
    body.extend(b"\x00" * (-len(body) % 4096))
    body.extend(ramdisk)
    path.write_bytes(bytes(body))
    return kernel, archive


class BootImageTest(unittest.TestCase):
    def test_unpack_v4(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "init_boot.img"
            kernel, archive = make_boot_image(image)
            summary = bootimg.unpack(image, Path(tmp) / "out", log=lambda _: None)
            self.assertIn("v4", summary["格式"])
            self.assertEqual((Path(tmp) / "out" / "kernel").read_bytes(), kernel)
            self.assertEqual((Path(tmp) / "out" / "ramdisk.cpio").read_bytes(), archive)
            self.assertEqual(
                (Path(tmp) / "out" / "ramdisk" / "init").read_bytes(), b"hello\n"
            )
            self.assertEqual(summary["cmdline"], "console=tty0")


def make_xbl_config(major: int = 1, minor: int = 0, index: int = 3) -> bytes:
    """最小 xbl_config：ELF64 + 一个 PT_NULL HASH 段 + OEM Metadata。"""
    segment = bytearray(0x400)
    header = 0x100
    struct.pack_into("<5I", segment, header, 1, 16, 8, 12, 64)
    struct.pack_into("<3I", segment, header + 36 + 16 + 8, major, minor, index)

    elfinfo = bytearray(64)
    elfinfo[:4] = b"\x7fELF"
    elfinfo[4], elfinfo[5] = 2, 1
    struct.pack_into("<Q", elfinfo, 0x20, 64)
    struct.pack_into("<H", elfinfo, 0x36, 56)
    struct.pack_into("<H", elfinfo, 0x38, 2)

    load = struct.pack("<IIQQQQQQ", 1, 4, 0, 0, 0, 0, 0, 0)
    null = struct.pack("<IIQQQQQQ", 0, 0, 0x1000, 0, 0, len(segment), 0, 0)
    body = bytes(elfinfo) + load + null
    return body.ljust(0x1000, b"\x00") + bytes(segment)


class ArbTest(unittest.TestCase):
    def test_parse_and_compare(self):
        info = arb.parse_xbl_config(make_xbl_config(1, 0, 3), "xbl_config_a")
        self.assertEqual((info.major, info.minor, info.index), (1, 0, 3))
        self.assertTrue(info.fused)

        device = arb.ArbInfo(1, 0, 2)
        self.assertEqual(arb.compare(arb.ArbInfo(1, 0, 1), device)[0], "error")
        self.assertEqual(arb.compare(arb.ArbInfo(1, 0, 2), device)[0], "success")
        self.assertEqual(arb.compare(arb.ArbInfo(1, 0, 4), device)[0], "warning")

    def test_rejects_non_xbl(self):
        with self.assertRaises(BoxError):
            arb.parse_xbl_config(b"not an elf" * 20)


class CommandFormatTest(unittest.TestCase):
    def test_strips_binary_path(self):
        self.assertEqual(
            format_command(
                ["/home/u/bin/fastboot", "-s", "abc", "flash", "boot", "/tmp/a b.img"]
            ),
            'fastboot -s abc flash boot "/tmp/a b.img"',
        )


class KeycodeTest(unittest.TestCase):
    def test_keycodes(self):
        self.assertEqual(
            device.KEYCODES, {"power": 26, "volume_up": 24, "volume_down": 25}
        )


class AppFilterTest(unittest.TestCase):
    def test_internal_packages(self):
        for package in (
            "android",
            "android.overlay.common",
            "com.android.internal.telephony",
            "com.android.server.telecom",
            "com.google.android.overlay.gms",
            "com.oplus.overlay_theme",
            "vendor.qti.hardware",
            "com.qualcomm.qti.services",
            "com.android.systemui.auto_generated_rro_vendor__",
        ):
            self.assertTrue(apps.is_internal(package), package)
        for package in (
            "com.android.settings",
            "com.android.chrome",
            "com.oplus.camera",
            "com.google.android.apps.photos",
        ):
            self.assertFalse(apps.is_internal(package), package)


class LsParseTest(unittest.TestCase):
    def test_columns(self):
        iso = _parse_ls_line(
            "drwxrws--- 2 u0_a292 media_rw 3452 2026-11-27 13:45 Android"
        )
        self.assertEqual((iso.name, iso.is_dir, iso.size), ("Android", True, "3452"))

        legacy = _parse_ls_line("-rw-r--r-- 1 root root 1024 Nov 27 13:45 my file.txt")
        self.assertEqual(legacy.name, "my file.txt")
        self.assertFalse(legacy.is_dir)

        link = _parse_ls_line(
            "lrw-r--r-- 1 root root 21 2009-01-01 08:00 /sdcard -> /storage/self/primary"
        )
        self.assertEqual(link.name, "/sdcard")

        self.assertIsNone(_parse_ls_line("total 42"))


class BackupTest(unittest.TestCase):
    def test_backup_writes_manifest_and_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            progress = []

            def fake_stream(_serial, _remote, target, _log):
                target.write_bytes(b"x" * 16)
                return ""

            with (
                patch.object(backup, "root_available", return_value=True),
                patch.object(
                    backup,
                    "_device_info",
                    return_value={"serial": "t", "model": "PKX110", "android": "17"},
                ),
                patch.object(
                    backup,
                    "package_info",
                    return_value={"version_name": "1.0", "version_code": 1},
                ),
                patch.object(backup.apps, "extract_apk", return_value=Path(tmp)),
                patch.object(
                    backup,
                    "_exists",
                    side_effect=lambda _, path: path.endswith("/data/data/pkg"),
                ),
                patch.object(backup, "_stream", side_effect=fake_stream),
            ):
                folder = backup.backup(
                    "t",
                    ["pkg"],
                    Path(tmp),
                    log=lambda _: None,
                    progress=lambda i, t, _label: progress.append((i, t)),
                )

            manifest = json.loads((folder / "manifest.json").read_text())
            self.assertTrue(folder.name.startswith("OPlusBox-PKX110-"))
            self.assertTrue(manifest["beta"])
            self.assertEqual(manifest["restore"], "supported")
            self.assertEqual(manifest["apps"][0]["archives"], {"data": "data.tar.gz"})
            self.assertTrue((folder / "apps" / "pkg" / "data.tar.gz").is_file())
            self.assertEqual(progress[-1], (1, 1))

    def test_backup_needs_selection_and_root(self):
        with self.assertRaises(BoxError):
            backup.backup("t", [], Path("/tmp"))
        with (
            patch.object(backup, "root_available", return_value=False),
            self.assertRaises(BoxError),
        ):
            backup.backup("t", ["pkg"], Path("/tmp"))

    def test_restore_writes_archives_and_skips_missing_apps(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            appdir = folder / "apps" / "pkg"
            (appdir / "apk").mkdir(parents=True)
            (appdir / "apk" / "pkg.apk").write_bytes(b"apk")
            (appdir / "data.tar.gz").write_bytes(b"archive")
            (folder / "manifest.json").write_text(
                json.dumps(
                    {
                        "format": 1,
                        "restore": "supported",
                        "apps": [
                            {
                                "package": "pkg",
                                "archives": {"data": "data.tar.gz"},
                            },
                            {"package": "gone", "archives": {}},
                        ],
                    }
                )
            )
            streams = []
            with (
                patch.object(backup, "root_available", return_value=True),
                patch.object(backup, "_install_apks", return_value=True),
                patch.object(
                    backup.apps,
                    "apk_paths",
                    side_effect=lambda _serial, package: (
                        ["/data/app/pkg/base.apk"] if package == "pkg" else []
                    ),
                ),
                patch.object(
                    backup,
                    "_restore_stream",
                    side_effect=lambda _s, archive, remote, _log: streams.append(
                        (archive.name, remote)
                    ),
                ),
                patch.object(backup, "_su", return_value="") as su,
                patch.object(backup.dev, "adb", return_value=""),
            ):
                restored = backup.restore("t", folder, log=lambda _: None)

            self.assertEqual(restored, ["pkg"])
            self.assertEqual(streams, [("data.tar.gz", "/data/data/pkg")])
            self.assertTrue(
                any("restorecon" in call.args[1] for call in su.call_args_list)
            )

    def test_list_backup_rejects_plain_folders(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(BoxError):
            backup.list_backup(Path(tmp))


class FrozenToolsTest(unittest.TestCase):
    def test_bundled_platform_tools_take_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "AnsOPlusBox"
            exe.write_text("")
            adb = Path(tmp) / "platform-tools" / "adb"
            adb.parent.mkdir()
            adb.write_text("")
            adb.chmod(0o755)
            with (
                patch.object(tools.sys, "frozen", True, create=True),
                patch.object(tools.sys, "executable", str(exe)),
                patch.object(tools.sys, "platform", "linux"),
                patch.object(tools, "BIN_DIR", Path(tmp) / "bin"),
            ):
                self.assertEqual(tools.which("adb"), str(adb))


class AppsInstallTest(unittest.TestCase):
    def test_pm_install_first_then_cleanup(self):
        calls = []

        def fake_adb(*args, **kwargs):
            calls.append((args, kwargs.get("timeout")))
            if args[0] == "shell" and args[1] == "pm":
                return "Success\n"
            return ""

        with patch.object(apps.dev, "adb", side_effect=fake_adb):
            apps.install("t", Path("/tmp/app.apk"), log=lambda _: None)

        names = [call[0] for call in calls]
        self.assertEqual(names[0][:2], ("push", "/tmp/app.apk"))
        self.assertEqual(names[1][:3], ("shell", "pm", "install"))
        self.assertEqual(names[2][:3], ("shell", "rm", "-f"))
        self.assertTrue(all(timeout for _, timeout in calls[:2]))

    def test_pm_failure_falls_back_to_adb_install(self):
        calls = []

        def fake_adb(*args, **_kwargs):
            calls.append(args)
            if args[0] == "shell" and args[1] == "pm":
                return "Failure [INSTALL_FAILED_VERSION_DOWNGRADE]"
            if args[0] == "install":
                raise BoxError("命令超时：adb install")
            return ""

        with (
            patch.object(apps.dev, "adb", side_effect=fake_adb),
            self.assertRaisesRegex(BoxError, "命令超时"),
        ):
            apps.install("t", Path("/tmp/app.apk"), log=lambda _: None)
        self.assertEqual(
            [call[0] for call in calls], ["push", "shell", "shell", "install"]
        )

    def test_pm_restriction_error_is_explained(self):
        def fake_adb(*args, **_kwargs):
            if args[0] == "shell" and args[1] == "pm":
                return "Failure [INSTALL_FAILED_USER_RESTRICTED]"
            if args[0] == "install":
                raise BoxError("命令超时")
            return ""

        with (
            patch.object(apps.dev, "adb", side_effect=fake_adb),
            self.assertRaisesRegex(BoxError, "USB 安装"),
        ):
            apps.install("t", Path("/tmp/app.apk"), log=lambda _: None)


class ManagerApkTest(unittest.TestCase):
    def test_prefers_arm64_release_and_reuses_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            release = {
                "tag_name": "v1",
                "assets": [
                    {"name": "app-universal-release.apk", "browser_download_url": "u"},
                    {"name": "app-arm64-v8a-debug.apk", "browser_download_url": "d"},
                    {"name": "app-arm64-v8a-release.apk", "browser_download_url": "a"},
                    {"name": "app-x86_64-release.apk", "browser_download_url": "x"},
                ],
            }

            def fake_download(_url, dest, _log):
                dest.write_bytes(b"PK\x03\x04data")

            with (
                patch.object(tools, "BIN_DIR", Path(tmp)),
                patch.object(tools, "github_latest", return_value=release),
                patch.object(tools, "download", side_effect=fake_download) as download,
            ):
                first = tools.manager_apk("KernelSU", log=lambda _: None)
                second = tools.manager_apk("KernelSU", log=lambda _: None)

            self.assertEqual(first, second)
            self.assertEqual(first.name, "KernelSU-v1.apk")
            download.assert_called_once()
            self.assertEqual(download.call_args.args[0], "a")

    def test_rejects_non_apk_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            release = {
                "tag_name": "v1",
                "assets": [
                    {"name": "app-arm64-release.apk", "browser_download_url": "u"}
                ],
            }

            def fake_download(_url, dest, _log):
                dest.write_bytes(b"<html>blocked</html>")

            with (
                patch.object(tools, "BIN_DIR", Path(tmp)),
                patch.object(tools, "github_latest", return_value=release),
                patch.object(tools, "download", side_effect=fake_download),
                self.assertRaises(RuntimeError),
            ):
                tools.manager_apk("KernelSU", log=lambda _: None)

    def test_resukisu_uses_its_release_repo(self):
        self.assertEqual(tools.MANAGER_REPOS["ReSukiSU"], "cctv18/ReSukiSU_CI")


class LogClassifyTest(unittest.TestCase):
    def test_super_probe_failure_is_a_warning(self):
        self.assertEqual(
            logs.classify(
                "Fetching super (offset=0, size=100000)  FAILED (fetch:super:0x0:0x100000 request failed)"
            ),
            "warn",
        )
        self.assertEqual(
            logs.classify("Failed to fetch first 1048576 bytes of super partition"),
            "warn",
        )
        self.assertEqual(
            logs.classify("✗ fastboot 执行失败（1）：Writing failed"), "bad"
        )
        self.assertEqual(logs.classify("Finished. Total time: 6.148s"), "ok")
        self.assertEqual(
            logs.classify(
                "  ⚠ Bootloader 不实现 is-logical 探测，上面的 super fetch 不可用属正常，"
                "不影响本次分区写入。"
            ),
            "warn",
        )


class PlatformToolsTest(unittest.TestCase):
    def test_windows_assets_and_ksud_tag(self):
        with (
            patch.object(tools.sys, "platform", "win32"),
            patch.object(tools.platform, "machine", return_value="AMD64"),
        ):
            self.assertTrue(
                tools.platform_tools_url().endswith("platform-tools-latest-windows.zip")
            )
            self.assertEqual(tools._scrcpy_asset(), "win64")
            self.assertEqual(tools.ksud_host_tag(), "x86_64-pc-windows-gnu")

        with (
            patch.object(tools.sys, "platform", "win32"),
            patch.object(tools.platform, "machine", return_value="ARM64"),
        ):
            self.assertEqual(tools._scrcpy_asset(), "winarm64")
            with self.assertRaises(RuntimeError):
                tools.ksud_host_tag()


class FlashPlanTest(unittest.TestCase):
    def test_plan_slots_and_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            images = {}
            for name in ("boot", "product", "system", "modem"):
                path = Path(tmp) / f"{name}.img"
                path.write_bytes(b"\x00" * 4096)
                images[name] = path
            steps = flash.build_plan(
                images,
                "b",
                wipe_data=True,
                rebuild_logical=True,
                cows=("system_b-cow",),
            )
            self.assertEqual(
                [step.args for step in steps],
                [
                    ["delete-logical-partition", "system_b-cow"],
                    ["--slot", "a", "flash", "boot", str(images["boot"])],
                    ["set_active", "a"],
                    ["delete-logical-partition", "product_a"],
                    ["delete-logical-partition", "system_a"],
                    ["delete-logical-partition", "product_b"],
                    ["delete-logical-partition", "system_b"],
                    ["create-logical-partition", "product_a", "40"],
                    ["create-logical-partition", "system_a", "40"],
                    ["resize-logical-partition", "product_a", "4096"],
                    ["resize-logical-partition", "system_a", "4096"],
                    ["flash", "product_a", str(images["product"])],
                    ["flash", "system_a", str(images["system"])],
                    ["flash", "modem_a", str(images["modem"])],
                    ["flash", "modem_b", str(images["modem"])],
                    ["-w"],
                ],
            )
            self.assertEqual(
                [s.args[1] for s in steps if not s.fastbootd], ["modem_a", "modem_b"]
            )
            from_a = flash.build_plan(images, "a", rebuild_logical=True)
            self.assertEqual(
                [s.args[:2] for s in from_a[:8]], [s.args[:2] for s in steps[3:11]]
            )
            self.assertEqual(from_a[8].args[:4], ["--slot", "a", "flash", "boot"])

    def test_normal_plan_keeps_logical_partitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            images = {}
            for name, size in (
                ("modem", 4),
                ("system", 3),
                ("boot", 2),
                ("modemst1", 1),
            ):
                path = Path(tmp) / f"{name}.img"
                path.write_bytes(b"\x00" * size)
                images[name] = path
            steps = flash.build_plan(images, "a")
            self.assertEqual([step.image_bytes for step in steps], [1, 2, 3, 4, 4])
            self.assertEqual(
                [(step.args[-3], step.args[-2], step.fastbootd) for step in steps],
                [
                    ("flash", "modemst1", True),
                    ("flash", "boot", True),
                    ("flash", "system_a", True),
                    ("flash", "modem_a", False),
                    ("flash", "modem_b", False),
                ],
            )

    def test_only_requires_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "boot.img").write_bytes(b"\x00" * 4096)
            with self.assertRaises(BoxError) as ctx:
                flash.flash_folder(Path(tmp), only=set(), log=lambda _: None)
            self.assertIn("勾选", str(ctx.exception))

    def test_ab_plan_flashes_physical_then_rebuilds_logical_on_other_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            images = {}
            for name in ("boot", "product"):
                image = Path(tmp) / f"{name}.img"
                image.write_bytes(b"\0" * 4096)
                images[name] = image
            steps = flash.build_plan(images, "a", other_slot=True, slotted={"boot"})
            self.assertEqual(
                [s.args[:2] for s in steps],
                [
                    ["flash", "boot_a"],
                    ["flash", "boot_b"],
                    ["set_active", "b"],
                    ["delete-logical-partition", "product_a"],
                    ["delete-logical-partition", "product_b"],
                    ["create-logical-partition", "product_b"],
                    ["resize-logical-partition", "product_b"],
                    ["flash", "product_b"],
                ],
            )
            self.assertEqual(steps[-3].args[-1], "0")

    def test_sparse_image_resizes_to_expanded_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "product.img"
            image.write_bytes(
                struct.pack("<I4H4I", 0xED26FF3A, 1, 0, 28, 12, 4096, 1024, 1, 0)
                + struct.pack("<HHII", 0xCAC3, 0, 1024, 12)
            )
            steps = flash.build_plan({"product": image}, "a", rebuild_logical=True)
            self.assertEqual(
                steps[-2].args, ["resize-logical-partition", "product_a", "4194304"]
            )
            self.assertEqual(steps[-1].image_bytes, 40)

    def test_sparse_progress_requires_a_successful_write(self):
        updates = []
        size = 6 * 1024**3
        step = flash.Step("刷入 product", [], image_bytes=size)
        parse = flash._sparse_progress(
            step, 1024, size + 1024, lambda count, *_: updates.append(count)
        )
        parse("Sending sparse 'product_a' 1/3 (500 KB) OKAY [0.5s]")
        self.assertEqual(updates, [])
        parse("Writing 'product_a' OKAY [0.5s]")
        parse("Sending sparse 'product_a' 2/3 (500 KB) OKAY [0.5s]")
        parse("Writing 'product_a' FAILED (remote: 'No such file or directory')")
        self.assertEqual(updates, [1024 + size // 3])

    def test_rebuild_frees_unused_oplus_placeholders(self):
        with tempfile.TemporaryDirectory() as tmp:
            images = {}
            for name in ("boot", "product", "my_manifest"):
                path = Path(tmp) / f"{name}.img"
                path.write_bytes(b"\0" * 4096)
                images[name] = path
            steps = flash.build_plan(
                images,
                "a",
                rebuild_logical=True,
                device_logical={
                    "my_bigball_a",
                    "my_bigball_b",
                    "my_manifest_a",
                    "my_manifest_b",
                },
            )
            args = [step.args for step in steps]
            deletes = [arg[1] for arg in args if arg[0] == "delete-logical-partition"]
            self.assertIn("my_bigball_a", deletes)
            self.assertIn("my_bigball_b", deletes)
            self.assertEqual(deletes.count("my_manifest_a"), 1)
            self.assertEqual(deletes.count("my_manifest_b"), 1)
            first_create = next(
                i for i, arg in enumerate(args) if arg[0] == "create-logical-partition"
            )
            self.assertTrue(
                all(arg[0] != "delete-logical-partition" for arg in args[first_create:])
            )

    def test_flash_failure_does_not_continue_or_reboot(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "product.img").touch()
            (folder / "modem.img").touch()
            connected = device.Device("test", "fastboot", "fastbootd")
            with (
                patch.object(flash.dev, "fastboot_devices", return_value=[connected]),
                patch.object(
                    flash.dev,
                    "fastboot_getvars",
                    return_value={"partition-size:product_a": "0x1000"},
                ),
                patch.object(flash, "to_fastbootd", return_value="test"),
                patch.object(
                    flash,
                    "getvar",
                    side_effect=lambda _, key: {
                        "current-slot": "a",
                        "snapshot-update-status": "none",
                    }.get(key, ""),
                ),
                patch.object(flash.tools, "fastboot", return_value="mock-fastboot"),
                patch.object(
                    flash, "run", side_effect=BoxError("Not enough space")
                ) as run,
                patch.object(flash, "to_bootloader") as bootloader,
                self.assertRaisesRegex(BoxError, "Not enough space"),
            ):
                flash.flash_folder(folder, log=lambda _: None)
            bootloader.assert_not_called()
            run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
