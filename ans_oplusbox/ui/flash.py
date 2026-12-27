"""OPlus 线刷页。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QTabWidget,
    QVBoxLayout,
)

from ..core import arb, bootimg, config, flash
from .base import Page, bus, button, group, muted, run_bg, state
from .theme import current
from .visual import SuperPage, XiaomiPage


class FlashPage(QTabWidget):
    def __init__(self):
        super().__init__()
        self.addTab(OPlusPage(), "OPlus 线刷")
        self.addTab(XiaomiPage(), "小米可视刷写")
        self.addTab(SuperPage(), "Super 真死修复")


class OPlusPage(Page):
    def __init__(self):
        super().__init__()
        self.start = button("开始刷写", self._start, accent=True)
        self.start.setEnabled(False)
        self.status = muted("准备就绪。")
        controls = QHBoxLayout()
        controls.addWidget(self.start)
        controls.addWidget(self.status, 1)
        options_button = button("刷写选项 / ARB")
        options_button.setCheckable(True)
        controls.addWidget(options_button)

        self.folder = QLineEdit(config.get("flash_folder", ""))
        self.folder.setPlaceholderText("包含 boot.img / system.img / … 的目录")
        browse = button("选择目录", self._pick_folder)
        unpack_btn = button("从 OTA / payload 解包…", self._unpack_ota)
        source = QHBoxLayout()
        source.addWidget(self.folder)
        source.addWidget(browse)
        source.addWidget(unpack_btn)
        self.body.addLayout(source)

        self.images = QListWidget()
        self.images.setMinimumHeight(156)
        self.body.addLayout(self._images_box(), 1)
        self.body.addLayout(controls)

        self.slot = QComboBox()
        self.slot.addItems(["自动（当前槽位）", "a", "b"])
        self.rebuild = QCheckBox("强力线刷 · 重建后写入 A 槽")
        self.wipe = QCheckBox("清除数据（userdata / metadata）")
        self.ab_flash = QCheckBox("AB 通刷 · 逻辑分区写入另一槽")
        self.reboot = QCheckBox("刷完自动重启")
        self.reboot.setChecked(True)
        slot_row = QHBoxLayout()
        slot_row.addWidget(QLabel("槽位"))
        slot_row.addWidget(self.slot)
        slot_row.addStretch(1)
        options = QVBoxLayout()
        options.addLayout(slot_row)
        options.addWidget(self.rebuild)
        options.addWidget(self.wipe)
        options.addWidget(self.ab_flash)
        options.addWidget(self.reboot)
        options_card = group("选项", options)

        arb_row = QHBoxLayout()
        self.arb_mode = QComboBox()
        self.arb_mode.addItems(
            ["对比：设备 + 镜像目录", "仅当前设备（需要 ROOT）", "仅固件镜像目录"]
        )
        self.arb_button = button("检测 ARB", self._check_arb, accent=True)
        arb_row.addWidget(self.arb_mode, 1)
        arb_row.addWidget(self.arb_button)
        self.arb_result = QLabel(
            "未检测。ARB 是芯片里的一次性熔断计数，固件低于设备计数就会变砖。"
        )
        self.arb_result.setWordWrap(True)
        self.arb_result.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        arb_box = QVBoxLayout()
        arb_box.addLayout(arb_row)
        arb_box.addWidget(self.arb_result)
        arb_card = group("ARB 熔断检测", arb_box)

        self.options = QHBoxLayout()
        self.options.addWidget(options_card, 1)
        self.options.addWidget(arb_card, 1)
        self.body.addLayout(self.options)
        for card in (options_card, arb_card):
            card.hide()
            options_button.toggled.connect(card.setVisible)

        self.folder.textChanged.connect(self._scan)
        self.images.itemChanged.connect(lambda _item: self._update_selection_label())
        self.ab_flash.toggled.connect(self._update_flash_mode)
        self.rebuild.toggled.connect(self._update_flash_mode)
        self._arb_last = None
        bus.theme_changed.connect(self._render_arb)
        if self.folder.text():
            self._scan()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.options.setDirection(
            self.options.Direction.TopToBottom
            if self.width() < 690
            else self.options.Direction.LeftToRight
        )

    def _update_flash_mode(self):
        self.slot.setEnabled(
            not (self.rebuild.isChecked() or self.ab_flash.isChecked())
        )
        self.rebuild.setEnabled(not self.ab_flash.isChecked())
        self.ab_flash.setEnabled(not self.rebuild.isChecked())

    def _images_box(self):
        layout = QVBoxLayout()
        tools_row = QHBoxLayout()
        self.selected_label = muted("未选择镜像目录。")
        tools_row.addWidget(self.selected_label, 1)
        tools_row.addWidget(button("全选", lambda: self._check_all(True), flat=True))
        tools_row.addWidget(button("全不选", lambda: self._check_all(False), flat=True))
        tools_row.addWidget(button("反选", self._invert_selection, flat=True))
        layout.addLayout(tools_row)
        layout.addWidget(self.images)
        return layout

    def _check_all(self, checked: bool):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for index in range(self.images.count()):
            self.images.item(index).setCheckState(state)

    def _invert_selection(self):
        for index in range(self.images.count()):
            item = self.images.item(index)
            item.setCheckState(
                Qt.CheckState.Unchecked
                if item.checkState() == Qt.CheckState.Checked
                else Qt.CheckState.Checked
            )

    def _selected_images(self) -> set[str]:
        return {
            self.images.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.images.count())
            if self.images.item(index).checkState() == Qt.CheckState.Checked
        }

    def _update_selection_label(self):
        selected = len(self._selected_images())
        self.start.setEnabled(bool(selected) and self.images.isEnabled())
        self.selected_label.setText(
            f"已选 {selected} / {self.images.count()} 个镜像。"
            if self.images.count()
            else "未选择镜像目录。"
        )

    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "选择镜像目录", self.folder.text() or str(Path.home())
        )
        if folder:
            self.folder.setText(folder)

    def _scan(self):
        folder = Path(self.folder.text()).expanduser()
        self.images.clear()
        if not self.folder.text().strip() or not folder.is_dir():
            self._update_selection_label()
            self.status.setText("请选择镜像目录。")
            return
        images = flash.find_images(folder)
        for name, path in images.items():
            kind = "逻辑" if flash.is_logical(name) else "物理"
            item = QListWidgetItem(
                f"{name:<20} {path.stat().st_size / 1048576:>8.1f} MB   {kind}"
            )
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.images.addItem(item)
        self._update_selection_label()
        self.status.setText(
            f"发现 {len(images)} 个镜像。" if images else "目录里没有 .img。"
        )

    def _unpack_ota(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 OTA zip 或 payload.bin", str(Path.home()), "固件 (*.zip *.bin)"
        )
        if not path:
            return
        outdir = QFileDialog.getExistingDirectory(
            self, "解包到（需要几十 GB 空间）", str(Path.home())
        )
        if not outdir:
            return
        self.status.setText("解包中…")
        bus.progress.emit(0, 0, f"解包 {Path(path).name}")

        def work(log):
            summary = bootimg.unpack(
                Path(path), Path(outdir), log, progress=bus.progress.emit
            )
            return Path(summary.get("输出", outdir))

        def failed(message):
            self.status.setText(f"解包失败：{message}")
            bus.progress_done.emit()
            bus.toast.emit(f"解包失败：{message}", "bad")

        run_bg(work, on_ok=self._unpacked, on_fail=failed)

    def _unpacked(self, folder: Path):
        self.folder.setText(str(folder))
        self._scan()
        self.status.setText(f"解包完成：{folder}")
        bus.progress_done.emit()
        bus.toast.emit(f"OTA 解包完成：{folder.name}", "ok")

    def _check_arb(self):
        mode = self.arb_mode.currentIndex()
        folder = Path(self.folder.text()).expanduser()
        device = state.current_adb()
        self.arb_button.setEnabled(False)
        self.arb_result.setText("检测中…")

        def work(log):
            result = {"firmware": [], "device": None, "errors": []}
            if mode in (0, 2):
                try:
                    result["firmware"] = arb.firmware_images(folder)
                except Exception as exc:  # noqa: BLE001 - 结果里展示原因
                    result["errors"].append(f"固件：{exc}")
            if mode in (0, 1):
                if device is None:
                    result["errors"].append(
                        "设备：没有 ADB 设备（Fastboot 模式读不了 xbl_config）"
                    )
                else:
                    try:
                        result["device"] = arb.detect_device(device.serial, log)
                    except Exception as exc:  # noqa: BLE001
                        result["errors"].append(f"设备：{exc}")
            return result

        run_bg(work, on_ok=self._arb_done, on_fail=self._arb_failed)

    def _arb_done(self, result: dict):
        self._arb_last = result
        self._render_arb()
        self.arb_button.setEnabled(True)

    def _render_arb(self):
        result = self._arb_last
        if not result:
            return
        colors = {
            "error": current["bad_text"],
            "warning": current["warn_text"],
            "success": current["ok_text"],
            "info": current["info_text"],
        }
        lines = []
        device = result["device"]
        if device:
            lines.append(f"<b>设备</b>（{device.source}）：{device.text}")
        for info in result["firmware"]:
            lines.append(f"<b>固件</b>（{info.source}）：{info.text}")
        for info in result["firmware"]:
            if device:
                level, text = arb.compare(info, device)
                lines.append(f"<span style='color:{colors[level]}'>{text}</span>")
            elif info.fused:
                lines.append(
                    f"<span style='color:{colors['warning']}'>固件本身带熔断要求 ARB {info.index}，"
                    "刷前请确认设备当前熔断等级。</span>"
                )
        if device and not result["firmware"]:
            lines.append(
                f"<span style='color:{colors['info']}'>设备当前熔断等级 {device.index}；"
                "选择镜像目录后可对比是否会触发熔断。</span>"
            )
        if not lines:
            lines.append("没有可显示的结果。")
        for error in result["errors"]:
            lines.append(f"<span style='color:{colors['warning']}'>⚠ {error}</span>")
        self.arb_result.setText("<br>".join(lines))

    def _arb_failed(self, message: str):
        self.arb_result.setText(
            f"<span style='color:{current['bad_text']}'>检测失败：{message}</span>"
        )
        self.arb_button.setEnabled(True)

    def _start(self):
        folder = Path(self.folder.text()).expanduser()
        if not self.folder.text().strip() or not folder.is_dir():
            self.status.setText("先选择镜像目录。")
            return
        serial = state.serial
        if not serial:
            self.status.setText("请先选择目标设备。")
            return
        self.start.setEnabled(False)
        self.status.setText("检查固件 ARB…")
        self.images.setEnabled(False)

        def failed(error):
            self.images.setEnabled(True)
            self._update_selection_label()
            self.status.setText(f"无法检查固件 ARB：{error}")

        run_bg(
            lambda log: self._firmware_arb(folder),
            on_ok=lambda fused: self._confirm_flash(folder, fused, serial),
            on_fail=failed,
        )

    @staticmethod
    def _firmware_arb(folder: Path) -> list:
        if not any(folder.glob("xbl_config*.img")):
            return []
        return [info for info in arb.firmware_images(folder) if info.fused]

    def _confirm_flash(self, folder: Path, fused: list, serial: str):
        self.images.setEnabled(True)
        if not self.isVisible() or not self.isEnabled() or serial != state.serial:
            self.start.setEnabled(True)
            self.status.setText("设备或页面已切换，请重新确认。")
            return
        if fused:
            detail = "\n".join(f"{info.source}：ARB {info.index}" for info in fused)
            answer = QMessageBox.warning(
                self,
                "ARB 熔断提醒",
                f"这个固件自带熔断要求：\n{detail}\n\n"
                "如果低于设备当前熔断等级，刷入会无法开机。\n继续刷写吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.start.setEnabled(True)
                self.status.setText("已取消刷写。")
                return
        self._run_flash(folder, serial)

    def _run_flash(self, folder: Path, serial: str):
        if serial != state.serial or folder != Path(self.folder.text()).expanduser():
            self.start.setEnabled(True)
            self.status.setText("请核对当前设备和固件目录后重试。")
            return
        slot = self.slot.currentText() if self.slot.currentIndex() > 0 else "auto"
        other_slot = self.ab_flash.isChecked()
        rebuild = self.rebuild.isChecked()
        wipe = self.wipe.isChecked()
        reboot = self.reboot.isChecked()
        selected = self._selected_images()
        if not selected:
            self.start.setEnabled(True)
            self.status.setText("先勾选要刷的分区。")
            return
        if rebuild or other_slot:
            target = "另一槽" if other_slot else "A 槽"
            mode = "AB 通刷" if other_slot else "强力线刷"
            answer = QMessageBox.warning(
                self,
                mode,
                f"{mode}会删除 A、B 两槽中所选镜像对应的逻辑分区，只在{target}重建并刷入。"
                "设备上残留、本次不刷入的 my_* 和 mi_ext* 逻辑分区也会一起删除，"
                "否则 super 可能没有空间给类原生 ROM。"
                "另一份系统可能无法启动；中途失败时不会自动重启。\n\n"
                "请确认机型、刷机包和所选分区均正确。继续吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.start.setEnabled(True)
                self.status.setText("已取消刷写。")
                return
        if (
            QMessageBox.warning(
                self,
                "确认刷写目标",
                f"设备：{serial}\n目录：{folder}\n分区：{', '.join(sorted(selected))}\n槽位：{target if rebuild or other_slot else slot}，完成后{'重启' if reboot else '不重启'}。\n{'将清除全部用户数据' if wipe or selected.intersection({'userdata', 'metadata'}) else '请确认已备份重要数据'}。继续刷写？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
            or serial != state.serial
        ):
            self.start.setEnabled(True)
            self.status.setText("已取消刷写。")
            return
        bus.writing.emit(True)
        self.start.setEnabled(False)
        self.status.setText("刷写中…")
        bus.flash_progress.emit(0, 0, "准备 FastbootD 刷写")

        def work(log):
            flash.flash_folder(
                folder,
                slot_mode=slot,
                wipe_data=wipe,
                rebuild_logical=rebuild,
                other_slot=other_slot,
                reboot_after=reboot,
                only=selected,
                serial=serial,
                log=log,
                progress=bus.flash_progress.emit,
            )

        def done(_):
            bus.writing.emit(False)
            self.start.setEnabled(True)
            self.status.setText("刷写完成。")
            bus.flash_progress_done.emit(True)
            bus.toast.emit("刷写完成，设备正在重启" if reboot else "刷写完成", "ok")

        def failed(message):
            bus.writing.emit(False)
            self.start.setEnabled(True)
            self.status.setText(f"失败：{message}")
            bus.flash_progress_done.emit(False)
            bus.toast.emit(f"刷写失败：{message}", "bad")

        run_bg(work, on_ok=done, on_fail=failed)
