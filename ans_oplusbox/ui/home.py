"""主页：设备信息、设备选择、快捷操作、投屏。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ..core import device as dev
from ..core import flash, tools
from .base import Page, bus, button, device_combo, group, muted, row, run_bg, state


class HomePage(Page):
    title = "主页"
    subtitle = "选择设备，查看信息，执行快捷操作；投屏使用 scrcpy。"

    def __init__(self):
        super().__init__()
        self.info_left = QFormLayout()
        self.info_right = QFormLayout()
        info_row = QHBoxLayout()
        info_row.addLayout(self.info_left, 1)
        info_row.addLayout(self.info_right, 1)
        self.info_box = group("设备信息", info_row)

        self.body.addWidget(group("设备", self._device_row()))
        self.body.addWidget(self.info_box)
        self.body.addWidget(group("快捷操作", self._quick_grid()))
        self.body.addWidget(group("工具", self._tools_row()))
        self.body.addStretch(1)

        state.changed.connect(self.refresh_info)
        self.refresh_info()

    def _device_row(self):
        layout = QVBoxLayout()
        combo = device_combo()
        layout.addLayout(
            row(QLabel("当前设备"), combo, button("刷新", self._refresh_devices))
        )
        return layout

    def _quick_grid(self):
        grid = QGridLayout()
        actions = [
            ("重启系统", "system"),
            ("重启到 Bootloader", "bootloader"),
            ("重启到 Recovery", "recovery"),
            ("重启到 FastbootD", "fastboot"),
            ("重启到 EDL", "edl"),
            ("关机", "shutdown"),
        ]
        for index, (label, target) in enumerate(actions):
            grid.addWidget(
                button(label, lambda _=False, t=target: self._reboot(t)),
                index // 3,
                index % 3,
            )
        grid.addWidget(button("切换启动槽位", self._switch_slot), 2, 0, 1, 3)
        return grid

    def _tools_row(self):
        layout = QGridLayout()
        layout.addWidget(
            button("安装 / 更新 platform-tools", self._install_tools), 0, 0
        )
        layout.addWidget(button("无线调试", self._wireless), 0, 1)
        layout.addWidget(button("投屏（scrcpy）", self._scrcpy, accent=True), 0, 2)

        keys = QWidget()
        key_row = QHBoxLayout(keys)
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.setSpacing(6)
        for label, name, tip in (
            ("电源", "power", "短按电源键（息屏 / 亮屏）"),
            ("音量 +", "volume_up", "音量加"),
            ("音量 −", "volume_down", "音量减"),
        ):
            key_row.addWidget(
                button(label, lambda _=False, n=name: self._key(n), tip=tip)
            )
        layout.addWidget(keys, 1, 2)

        self.quality = QComboBox()
        self.quality.addItems(
            ["投屏画质：默认", "投屏画质：流畅 1024p30", "投屏画质：高清 1080p60"]
        )
        self.sound = QCheckBox("投屏带声音")
        layout.addWidget(self.quality, 1, 0)
        layout.addWidget(self.sound, 1, 1)
        self.tool_hint = muted("")
        layout.addWidget(self.tool_hint, 2, 0, 1, 3)
        self._update_hint()
        return layout

    # ---------- 动作 ----------

    def _refresh_devices(self):
        state.refresh()

    def _reboot(self, target: str):
        device = state.current()
        if not device:
            return
        run_bg(lambda log: dev.reboot(device, target, log))

    def _key(self, name: str):
        device = state.current()
        if not device:
            return
        run_bg(lambda log: dev.key(device, name, log))

    def _switch_slot(self):
        device = state.current()
        if not device:
            return

        def read_slot(log):
            slot = dev.slot_of(device)
            if slot not in ("a", "b"):
                raise RuntimeError("读不到当前槽位（只有 A/B 分区设备才有）")
            return slot

        run_bg(read_slot, on_ok=self._confirm_slot_switch)

    def _confirm_slot_switch(self, slot: str):
        target = "b" if slot == "a" else "a"
        first = QMessageBox.question(
            self,
            "切换启动槽位",
            f"当前槽位 {slot}。\n\n切换会重启手机到 fastboot 并修改活动槽位，继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if first != QMessageBox.StandardButton.Yes:
            return
        second = QMessageBox.warning(
            self,
            "再次确认",
            f"即将把启动槽位从 {slot} 切到 {target}。\n\n"
            f"如果 {target} 槽位没有完整可启动系统，手机会无法开机。确定切换？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if second != QMessageBox.StandardButton.Yes:
            return
        bus.log.emit(f"切换启动槽位 {slot} → {target}，正在进入 fastboot…")
        run_bg(lambda log: flash.set_active_slot(target, log))

    def _wireless(self):
        device = state.current_adb()
        if not device:
            return
        run_bg(lambda log: dev.wireless_connect(device, log))

    def _install_tools(self):
        bus.progress.emit(0, 0, "下载 platform-tools")

        def work(log):
            tools.install_platform_tools(log)

        def done(_):
            state.refresh()
            self._update_hint()
            bus.progress_done.emit()
            bus.toast.emit("platform-tools 已安装", "ok")

        def failed(message):
            bus.progress_done.emit()
            bus.toast.emit(f"安装 platform-tools 失败：{message}", "bad")

        run_bg(work, on_ok=done, on_fail=failed)

    def _scrcpy(self):
        device = state.current_adb()
        if not device:
            bus.log.emit("✗ 没有 ADB 设备，无法投屏")
            return
        path = tools.scrcpy()
        if path:
            self._launch_scrcpy(path, device.serial)
            return
        bus.log.emit("未安装 scrcpy，正在自动下载（首次约 17 MB）…")
        bus.progress.emit(0, 0, "下载 scrcpy")

        def installed(path):
            bus.progress_done.emit()
            bus.toast.emit("scrcpy 已安装，正在启动投屏", "ok")
            self._launch_scrcpy(path, device.serial)

        def failed(message):
            bus.progress_done.emit()
            bus.log.emit(f"✗ scrcpy 安装失败：{message}")
            bus.toast.emit(f"scrcpy 安装失败：{message}", "bad")

        run_bg(tools.ensure_scrcpy, on_ok=installed, on_fail=failed)

    def _launch_scrcpy(self, path: str, serial: str):
        cmd = [path, "-s", serial, "--stay-awake"]
        quality = self.quality.currentIndex()
        if quality == 1:
            cmd += ["--max-size=1024", "--max-fps=30"]
        elif quality == 2:
            cmd += ["--max-size=1920", "--max-fps=60"]
        if self.sound.isChecked():
            cmd += ["--audio-codec=aac", "--audio-source=playback"]
        env = os.environ.copy()
        env["ADB"] = tools.adb()
        env["PATH"] = os.pathsep.join(
            [str(Path(tools.adb()).parent), env.get("PATH", "")]
        )
        try:
            subprocess.Popen(cmd, env=env)
        except OSError as exc:
            bus.log.emit(f"✗ scrcpy 启动失败：{exc}")
            return
        bus.log.emit("$ " + " ".join(cmd))
        self._update_hint()

    # ---------- 展示 ----------

    def refresh_info(self):
        device = state.current()
        key = (device.serial, device.state) if device else None
        if key == getattr(self, "_info_key", object()):
            return
        self._info_key = key
        self._clear_info()
        if not device:
            self.info_left.addRow(
                muted("没有设备。请连接手机并打开 USB 调试，或在 fastboot 模式下连接。")
            )
            self._update_hint()
            return
        self.info_left.addRow(QLabel(f"读取 {device.serial} …"))
        run_bg(
            lambda log: dev.device_info(device),
            on_ok=lambda info: self._fill_info(info),
        )

    def _clear_info(self):
        for form in (self.info_left, self.info_right):
            while form.rowCount():
                form.removeRow(0)

    def _fill_info(self, info: dict):
        self._clear_info()
        for index, (key, value) in enumerate(info.items()):
            form = self.info_left if index % 2 == 0 else self.info_right
            form.addRow(QLabel(f"{key}："), QLabel(value or "-"))
        self._update_hint()

    def _update_hint(self):
        missing = []
        if not tools.which("adb"):
            missing.append("adb")
        if not tools.which("fastboot"):
            missing.append("fastboot")
        if not tools.which("scrcpy"):
            missing.append("scrcpy（点投屏自动安装）")
        self.tool_hint.setText(
            "缺少：" + "、".join(missing) if missing else "工具就绪。"
        )
