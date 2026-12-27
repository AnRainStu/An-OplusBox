import hashlib
import io
import struct
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ans_oplusbox.core import device, edl, flash, rootpatch, super_repair, tools, xiaomi
from ans_oplusbox.core.proc import BoxError
from ans_oplusbox.ui.base import DeviceState


class VisualFlashTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(tools, "TMP_DIR", self.folder))
        self.enterContext(patch.object(tools, "fastboot", return_value="fastboot"))
        self.log = Mock()

    def archive(self, extra=""):
        source = self.folder / "test.tgz"
        script = """fastboot $* getvar product 2>&1 | grep "^product: *polaris"
CURRENT_ANTI_VER=2
fastboot $* erase boot
fastboot $* flash xbl_ab `dirname $0`/images/xbl.img
fastboot $* flash boot `dirname $0`/images/boot.img
fastboot $* reboot
"""
        with tarfile.open(source, "w:gz") as tar:
            for name, data in (
                ("flash_all_except_storage.sh", (script + extra).encode()),
                ("images/boot.img", b"boot"),
                ("images/xbl.img", b"xbl"),
            ):
                item = tarfile.TarInfo("test/" + name)
                item.size = len(data)
                tar.addfile(item, io.BytesIO(data))
        return xiaomi.scan(source)

    def test_visual_selection_order_and_cleanup(self):
        plan = self.archive()
        self.assertEqual((plan.product, plan.anti), ("polaris", 2))

        def record(cmd, **kwargs):
            self.assertEqual(cmd[:4], ["fastboot", "-s", "chosen", "flash"])
            self.assertEqual(Path(cmd[-1]).read_bytes(), b"boot")
            self.assertFalse(Path(cmd[-1]).with_name("xbl.img").exists())

        with (
            patch.object(xiaomi, "check_bootloader", return_value="polaris"),
            patch.object(flash, "getvar", return_value="2"),
            patch.object(xiaomi, "run", side_effect=record) as run,
        ):
            xiaomi.write(plan, {2}, "chosen", False, self.log, self.log, self.log)
            run.assert_called_once()
        self.assertEqual(list(self.folder.resolve().iterdir()), [plan.source])

    def test_product_anti_and_erase_guard(self):
        plan = self.archive()
        for model, anti, selected in (
            ("other", "2", {2}),
            ("polaris", "3", {2}),
            ("polaris", "", {2}),
            ("polaris", "2", {0, 1}),
        ):
            with (
                patch.object(xiaomi, "check_bootloader", return_value=model),
                patch.object(flash, "getvar", return_value=anti),
                patch.object(xiaomi, "run") as run,
                self.assertRaises(BoxError),
            ):
                xiaomi.write(plan, selected, "x", True, self.log, self.log, self.log)
            run.assert_not_called()

    def test_script_does_not_relock_or_wipe(self):
        for line in (
            "fastboot $* flashing lock",
            "fastboot $* erase userdata",
            "fastboot $* flash boot images/../a",
        ):
            with self.assertRaises(BoxError):
                self.archive(line)

    def test_fastboot_failure_stops_before_reboot(self):
        plan = self.archive()
        with (
            patch.object(xiaomi, "check_bootloader", return_value="polaris"),
            patch.object(flash, "getvar", return_value="1"),
            patch.object(xiaomi, "run", side_effect=BoxError("failed")) as run,
            self.assertRaises(BoxError),
        ):
            xiaomi.write(plan, {1, 2}, "x", True, self.log, self.log, self.log)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][4], "xbl_ab")

    def test_bat_external_anti_and_changed_file(self):
        folder = self.folder / "rom"
        images = folder / "images"
        images.mkdir(parents=True)
        (folder / "flash_all_except_storage.bat").write_text(
            '@fastboot %* getvar product | findstr "product: *polaris"\n'
            "fastboot %* getvar anti\n"
            r'fastboot %* flash boot "%~dp0images\boot.img" || exit /B 1'
        )
        image = images / "boot.img"
        image.write_bytes(b"demo")
        with self.assertRaises(BoxError):
            xiaomi.scan(folder)
        (images / "anti_version.txt").write_text("3\n")
        plan = xiaomi.scan(folder)
        self.assertEqual(plan.anti, 3)
        image.write_bytes(b"changed")
        with (
            patch.object(xiaomi, "check_bootloader") as check,
            self.assertRaises(BoxError),
        ):
            xiaomi.write(plan, {0}, "x", False, self.log, self.log, self.log)
        check.assert_not_called()

    def template(self):
        geometry = bytearray(
            struct.pack("<II32sIII", 0x616C4467, 52, b"", 4096, 2, 4096)
        )
        geometry[8:40] = hashlib.sha256(geometry).digest()
        tables = (
            struct.pack("<36s4I", b"system_a", 1, 0, 0, 0)
            + struct.pack("<36sIQ", b"default", 0, 0)
            + struct.pack("<QIIQ36sI", 2048, 1048576, 0, 8388608, b"super", 0)
        )
        header = bytearray(
            struct.pack(
                "<IHHI32sI32s12I",
                0x414C5030,
                10,
                0,
                128,
                b"",
                len(tables),
                hashlib.sha256(tables).digest(),
                0,
                1,
                52,
                52,
                0,
                24,
                52,
                1,
                48,
                100,
                1,
                64,
            )
        )
        header[12:44] = hashlib.sha256(header).digest()
        template = self.folder / "super_meta.img"
        template.write_bytes(geometry.ljust(4096, b"\0") + header + tables)
        return template

    def test_empty_super_copies_and_hashes(self):
        template = self.template()
        definition = self.folder / "super_def.json"
        definition.write_text(
            '{"super_meta":{"path":"super_meta.img"},"super_device":{"total_size":"0x800000"}}'
        )
        plan = super_repair.build(definition)
        self.assertNotIn(b"system_a", plan.image)
        self.assertEqual(len(plan.image), 12288 + 4 * 4096)
        self.assertEqual(plan.image[12288:], plan.image[12288:16384] * 4)
        empty = self.folder / "empty.img"
        empty.write_bytes(plan.image)
        self.assertEqual(super_repair.build(empty), plan)
        template.write_bytes(template.read_bytes()[:-1] + b"x")
        with self.assertRaises(BoxError):
            super_repair.build(definition)

    def test_wrong_super_capacity_never_writes(self):
        plan = super_repair.build(self.template())
        with (
            patch.object(super_repair, "check_bootloader", return_value="demo"),
            patch.object(flash, "getvar", side_effect=["no", "none", "0x1000"]),
            patch.object(super_repair, "run") as run,
            self.assertRaisesRegex(BoxError, "容量"),
        ):
            super_repair.write(plan, "x", "demo", self.log)
        run.assert_not_called()

    def test_super_write_requires_confirmation_and_never_reboots(self):
        plan = super_repair.build(self.template())
        for output in ("Writing 'super' OKAY", "Finished."):
            with (
                patch.object(super_repair, "check_bootloader", return_value="demo"),
                patch.object(
                    flash, "getvar", side_effect=["no", "none", hex(plan.size)]
                ),
                patch.object(super_repair, "run", return_value=output) as run,
            ):
                if "OKAY" in output:
                    super_repair.write(plan, "x", "demo", self.log)
                else:
                    with self.assertRaises(BoxError):
                        super_repair.write(plan, "x", "demo", self.log)
                run.assert_called_once()
                self.assertEqual(
                    run.call_args.args[0][1:5], ["-s", "x", "flash", "super"]
                )

    def regions(self, name="boot.img"):
        (self.folder / "boot.img").write_bytes(bytes(4096))
        xml = self.folder / "rawprogram0.xml"
        xml.write_text(
            f'<data><program filename="gpt_main0.bin" label="PrimaryGPT"/><program label="boot" filename="{name}" start_sector="1024" num_partition_sectors="1" SECTOR_SIZE_IN_BYTES="4096" physical_partition_number="0"/></data>'
        )
        return edl.scan([xml])

    def test_edl_dry_run_and_overlap(self):
        with self.assertRaises(BoxError):
            self.regions("../boot.img")
        (region,) = self.regions()
        loader = self.folder / "prog.elf"
        loader.write_bytes(b"test")
        with (
            patch.object(edl, "_qdl", return_value="qdl"),
            patch.object(edl, "run", return_value='flashed "boot" successfully') as run,
        ):
            edl.write(
                {1: region},
                loader,
                "ufs",
                "",
                self.log,
                self.log,
                self.log,
                preview=True,
            )
            run.assert_called_once()
            self.assertIn("--dry-run", run.call_args.args[0])
            with self.assertRaisesRegex(BoxError, "重叠"):
                edl.write(
                    {1: region, 2: region},
                    loader,
                    "ufs",
                    "x",
                    self.log,
                    self.log,
                    self.log,
                )
            run.assert_called_once()

    def test_edl_serial_and_result(self):
        loader = self.folder / "prog.elf"
        loader.write_bytes(b"test")

        def simulate(cmd, **kwargs):
            if cmd[-1] == "list":
                return "05c6:9008\tABCD\tCOM4\n05c6:900e\tDEAD\n"
            if "--dry-run" in cmd:
                return 'flashed "boot" successfully'
            self.assertIn("--serial=ABCD", cmd)
            kwargs["on_line"]('flashed "boot" successfully (4.0 KiB)')

        with (
            patch.object(edl, "_qdl", return_value="qdl"),
            patch.object(edl, "run", side_effect=simulate),
        ):
            edl.write(
                {3: self.regions()[0]},
                loader,
                "ufs",
                "ABCD",
                self.log,
                self.log,
                self.log,
            )
        self.log.assert_any_call(3, "完成")

    def test_edl_rejects_mismatch_before_usb(self):
        loader = self.folder / "prog.elf"
        loader.write_bytes(b"test")
        (region,) = self.regions()
        with (
            patch.object(edl, "_qdl", return_value="qdl"),
            patch.object(edl, "run", return_value="") as run,
            self.assertRaises(BoxError),
        ):
            edl.write({1: region}, loader, "ufs", "x", self.log, self.log, self.log)
        run.assert_called_once()
        self.assertIn("--dry-run", run.call_args.args[0])

    def test_edl_excludes_boot_lun_and_invalid_xml(self):
        self.regions()
        xml = self.folder / "rawprogram0.xml"
        original = xml.read_text()
        for data in (
            "<data>",
            original.replace('label="boot"', 'label="xbl_a"'),
            original.replace('label="boot"', 'sparse="true" label="boot"'),
        ):
            xml.write_text(data)
            with self.assertRaises(BoxError):
                edl.scan([xml])

    def test_finasu_requires_paired_modules(self):
        folder = self.folder / "FinaSU"
        folder.mkdir()
        ko = folder / "aarch64_android14-6.1_kernelsu.ko"
        ko.write_bytes(b"module")
        image = self.folder / "boot.img"
        image.write_bytes(b"original")
        init = folder / "aarch64_ksuinit"

        def fake(cmd, **kwargs):
            self.assertEqual(cmd[cmd.index("-m") + 1], str(ko))
            self.assertEqual(cmd[cmd.index("--init") + 1], str(init))
            (Path(cmd[-1]) / "new.img").write_bytes(b"patched")

        with (
            patch.object(tools, "_frozen_tool_dirs", return_value=[self.folder]),
            patch.object(tools, "ensure_ksud", return_value="ksud"),
            patch.object(rootpatch, "run", side_effect=fake),
        ):
            with self.assertRaises(BoxError):
                rootpatch.patch(image, self.folder, "FinaSU", kmi="android14-6.1")
            init.write_bytes(b"init")
            result = rootpatch.patch(
                image, self.folder, "FinaSU", kmi="android14-6.1", log=self.log
            )
            self.assertEqual(result.image.read_bytes(), b"patched")
            self.assertEqual(image.read_bytes(), b"original")

    def test_device_disconnect_does_not_retarget(self):
        state = DeviceState()
        a = device.Device("a", "fastboot", "fastboot")
        b = device.Device("b", "adb", "device")
        state.apply([a])
        state.apply([a, b])
        self.assertIsNone(state.current_adb())
        state.apply([b])
        state.apply([b])
        self.assertIsNone(state.current())
