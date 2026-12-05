"""核心解析器的自检：python -m unittest discover -s tests"""

from __future__ import annotations

import gzip
import lzma
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ans_oplusbox.core import apps, arb, bootimg, device, flash, payload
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


class FlashPlanTest(unittest.TestCase):
    def test_plan_slots_and_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            images = {}
            for name in ("boot", "system", "vendor"):
                path = Path(tmp) / f"{name}.img"
                path.write_bytes(b"\x00" * 4096)
                images[name] = path
            steps = flash.build_plan(images, "b", wipe_data=True, rebuild_logical=True)
            descs = [s.desc for s in steps]
            self.assertEqual(descs[0], "清除数据（userdata / metadata）")
            self.assertTrue(any("boot" in d and "→" not in d for d in descs))
            self.assertTrue(
                any("delete-logical-partition" in " ".join(s.args) for s in steps)
            )
            self.assertEqual(
                [s.args[-2:] for s in steps if s.args[0] == "flash"],
                [
                    ["boot", str(images["boot"])],
                    ["system_b", str(images["system"])],
                    ["vendor_b", str(images["vendor"])],
                ],
            )
            self.assertTrue(
                all(
                    s.fastbootd
                    for s in steps
                    if "system" in " ".join(s.args) or "vendor" in " ".join(s.args)
                )
            )

    def test_split_fastbootd_and_late(self):
        with tempfile.TemporaryDirectory() as tmp:
            images = {}
            for name in ("modem", "boot", "system", "vendor"):
                path = Path(tmp) / f"{name}.img"
                path.write_bytes(b"\x00" * 4096)
                images[name] = path
            steps = flash.build_plan(images, "a", rebuild_logical=True)
            fastbootd, late = flash.split_steps(steps)
            self.assertTrue(fastbootd and late)
            self.assertTrue(all(step.fastbootd for step in fastbootd))
            self.assertTrue(all(not step.fastbootd for step in late))
            self.assertTrue(any("system" in " ".join(step.args) for step in fastbootd))
            self.assertTrue(any("boot" in " ".join(step.args) for step in fastbootd))
            self.assertTrue(any("modem" in " ".join(step.args) for step in late))

    def test_only_requires_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "boot.img").write_bytes(b"\x00" * 4096)
            with self.assertRaises(BoxError) as ctx:
                flash.flash_folder(Path(tmp), only=set(), log=lambda _: None)
            self.assertIn("勾选", str(ctx.exception))

    def test_other_slot_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "boot.img"
            image.write_bytes(b"\x00" * 4096)
            steps = flash.build_plan({"boot": image}, "a", other_slot=True)
            self.assertEqual(steps[-1].args[:2], ["--slot", "other"])


if __name__ == "__main__":
    unittest.main()
