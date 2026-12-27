"""主页：设备信息、设备选择、快捷操作、投屏。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer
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
from .base import Page, bus, button, group, muted, row, run_bg, state
from .icons import PHONES, icon


class PhonePreview(QWidget):
    def __init__(self):
        super().__init__()
        self.art = QSvgRenderer(PHONES)
        self.art.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        self.setMinimumHeight(84)
        self.setMaximumHeight(224)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            self.art.render(painter)


class HomePage(Page):
    def __init__(self):
        super().__init__()
        self.setObjectName("home")
        self.welcome = QWidget()
        self.welcome.setObjectName("welcome")
        intro = QVBoxLayout(self.welcome)
        intro.setContentsMargins(0, 0, 0, 0)
        intro.setSpacing(8)
        self.connection = QLabel()
        self.connection.setObjectName("connection")
        self.connection.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint = muted("")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        refresh = button("刷新设备", self._refresh_devices, accent=True)
        refresh.setObjectName("connect")
        intro.addStretch(1)
        intro.addWidget(PhonePreview(), 6)
        intro.addWidget(self.connection)
        intro.addWidget(self.hint)
        intro.addSpacing(4)
        intro.addWidget(refresh, 0, Qt.AlignmentFlag.AlignHCenter)
        intro.addStretch(1)
        self.body.addWidget(self.welcome, 1)
        self.info_left = QFormLayout()
        self.info_right = QFormLayout()
        for form in (self.info_left, self.info_right):
            form.setHorizontalSpacing(12)
            form.setVerticalSpacing(5)
        info_row = QHBoxLayout()
        self.preview = PhonePreview()
        info_row.addWidget(self.preview, 1)
        details = QVBoxLayout()
        details.setSpacing(10)
        details.addStretch()
        self.device_name = QLabel()
        self.device_name.setObjectName("pageTitle")
        self.device_name.setTextFormat(Qt.TextFormat.PlainText)
        self.device_name.setWordWrap(True)
        details.addWidget(self.device_name)
        fields = QHBoxLayout()
        fields.addLayout(self.info_left, 1)
        fields.addLayout(self.info_right, 1)
        details.addLayout(fields)
        details.addStretch()
        info_row.addLayout(details, 3)
        self.info_box = group("", info_row)

        self.body.addWidget(self.info_box, 1)
        self.quick = group("快捷操作", self._quick_grid())
        self.body.addWidget(self.quick)
        self.body.addWidget(group("", self._tools_row()))

        state.changed.connect(self.refresh_info)
        self.refresh_info()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.preview.setVisible(self.width() >= 760)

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
        self.tool_hint = muted("")
        layout.addWidget(self.tool_hint, 0, 0)
        layout.setColumnStretch(0, 1)
        layout.addWidget(
            button(
                "安装或更新平台工具",
                self._install_tools,
                flat=True,
                tip="安装或更新 Android SDK Platform-Tools",
            ),
            0,
            1,
        )
        self.wireless = button("无线调试", self._wireless)
        layout.addWidget(self.wireless, 0, 2)
        self.refresh = button("刷新设备", self._refresh_devices, accent=True)
        self.refresh.setIcon(icon("刷新"))
        layout.addWidget(self.refresh, 0, 3)

        self.keys = QWidget()
        key_row = QHBoxLayout(self.keys)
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
        layout.addWidget(self.keys, 1, 0, 1, 4)
        self._update_hint()
        return layout

    # ---------- 动作 ----------

    def _refresh_devices(self):
        run_bg(
            lambda _: dev.all_devices(),
            lambda result: state.apply(result) if self.isEnabled() else None,
        )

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

        run_bg(
            read_slot, on_ok=lambda slot: self._confirm_slot_switch(slot, device.serial)
        )

    def _confirm_slot_switch(self, slot: str, serial: str):
        if not self.isVisible() or not self.isEnabled() or state.serial != serial:
            return
        target = "b" if slot == "a" else "a"
        first = QMessageBox.question(
            self,
            "切换启动槽位",
            f"设备 {serial}，当前槽位 {slot}。\n\n切换会重启手机到 fastboot 并修改活动槽位，继续吗？",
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
        if second != QMessageBox.StandardButton.Yes or state.serial != serial:
            return
        bus.log.emit(f"切换启动槽位 {slot} → {target}，正在进入 fastboot…")
        bus.writing.emit(True)

        def finish(_):
            bus.writing.emit(False)

        run_bg(lambda log: flash.set_active_slot(target, log, serial), finish, finish)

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
            self._refresh_devices()
            self._update_hint()
            bus.progress_done.emit()
            bus.toast.emit("platform-tools 已安装", "ok")

        def failed(message):
            bus.progress_done.emit()
            bus.toast.emit(f"安装 platform-tools 失败：{message}", "bad")

        run_bg(work, on_ok=done, on_fail=failed)

    # ---------- 展示 ----------

    def refresh_info(self):
        device = state.current()
        key = (device.serial, device.state) if device else len(state.devices)
        if key == getattr(self, "_info_key", object()):
            return
        self._info_key = key
        self._clear_info()
        self.welcome.setVisible(not device)
        self.info_box.setVisible(bool(device))
        self.quick.setVisible(bool(device))
        self.refresh.setVisible(bool(device))
        self.quick.setEnabled(
            bool(state.current_adb() or (device and device.mode == "fastboot"))
        )
        self.wireless.setVisible(bool(state.current_adb()))
        self.keys.setVisible(bool(state.current_adb()))
        if not device:
            self.connection.setText("选择目标设备" if state.devices else "连接你的设备")
            self.hint.setText(
                "在侧栏按序列号选择要操作的手机。"
                if state.devices
                else "用 USB 数据线连接手机，开启 USB 调试或进入 Fastboot 模式。"
            )
            self._update_hint()
            return
        self.device_name.setText(device.model or "设备信息")
        self.info_left.addRow(muted("正在读取设备信息…"))
        run_bg(
            lambda log: dev.device_info(device),
            on_ok=lambda info: self._fill_info(info) if key == self._info_key else None,
        )

    def _clear_info(self):
        for form in (self.info_left, self.info_right):
            while form.rowCount():
                form.removeRow(0)

    def _fill_info(self, info: dict):
        self._clear_info()
        for index, (key, value) in enumerate(info.items()):
            form = self.info_left if index % 2 == 0 else self.info_right
            label = QLabel(value or "-")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            name = muted(key)
            name.setWordWrap(False)
            form.addRow(name, label)
        self._update_hint()

    def _update_hint(self):
        missing = []
        if not tools.which("adb"):
            missing.append("adb")
        if not tools.which("fastboot"):
            missing.append("fastboot")
        if not tools.which("scrcpy"):
            missing.append("scrcpy")
        self.tool_hint.setText(
            "缺少：" + "、".join(missing)
            if missing
            else "ADB、Fastboot 和投屏工具已就绪"
        )


class MirrorPage(Page):
    title = "投屏"
    subtitle = "选择已授权的 ADB 设备。画面会在独立窗口中打开，可用鼠标和键盘操作手机。"

    def __init__(self):
        super().__init__()
        self.quality = QComboBox()
        self.quality.addItems(
            ["原始分辨率", "流畅 · 长边 1024 / 30 帧", "高清 · 长边 1920 / 60 帧"]
        )
        self.sound = QCheckBox("转发设备声音")
        self.body.addWidget(group("画面与声音", row(self.quality, self.sound)))
        self.status = muted("连接后点击开始投屏。")
        self.start = button("开始投屏", self.toggle, accent=True)
        self.body.addLayout(row(self.start, self.status))
        self.body.addStretch(1)
        from PySide6.QtCore import QProcess

        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.output)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)

    def output(self):
        bus.log.emit(
            bytes(self.process.readAllStandardOutput()).decode(errors="replace").strip()
        )

    def finished(self, code, *_):
        self.start.setText("开始投屏")
        self.status.setText("投屏已结束。" if not code else "投屏中断，请查看日志。")

    def failed(self, *_):
        self.start.setText("开始投屏")
        self.status.setText(self.process.errorString())

    def toggle(self):
        from PySide6.QtCore import QProcess, QProcessEnvironment

        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.terminate()
            return
        device = state.current_adb()
        path = tools.scrcpy()
        if not device or not path:
            self.status.setText(
                "请选择已授权的 ADB 设备。"
                if not device
                else "缺少 scrcpy，请使用完整免安装包。"
            )
            return
        args = ["-s", device.serial, "--stay-awake"]
        if self.quality.currentIndex():
            size, fps = (1024, 30) if self.quality.currentIndex() == 1 else (1920, 60)
            args.extend([f"--max-size={size}", f"--max-fps={fps}"])
        args.extend(
            ["--audio-codec=aac", "--audio-source=playback"]
            if self.sound.isChecked()
            else ["--no-audio"]
        )
        env = QProcessEnvironment.systemEnvironment()
        adb = tools.which("adb")
        if not adb:
            self.status.setText("缺少 adb，请使用完整免安装包。")
            return
        env.insert("ADB", adb)
        server = Path(path).resolve().with_name("scrcpy-server")
        if server.is_file():
            env.insert("SCRCPY_SERVER_PATH", str(server))
        self.process.setProcessEnvironment(env)
        self.status.setText(f"投屏设备：{device.serial}")
        self.start.setText("停止投屏")
        self.process.start(path, args)
