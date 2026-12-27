"""文件管理页：本地 + 设备双栏（ADB），以及 MTP 已挂载卷。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import files
from .base import Page, button, muted, run_bg, state


class Browser(QWidget):
    """单栏浏览：本地或设备。"""

    def __init__(self, title: str, device_mode: bool, start: str):
        super().__init__()
        self.device_mode = device_mode
        self.title = title
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        header = QLabel(title)
        header.setObjectName("cardTitle")
        layout.addWidget(header)

        bar = QHBoxLayout()
        self.path = QLineEdit(start)
        bar.addWidget(self.path, 1)
        bar.addWidget(button("上级", self._up, flat=True))
        layout.addLayout(bar)

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._open)
        layout.addWidget(self.list, 1)

        self.status = muted("")
        layout.addWidget(self.status)
        self.path.returnPressed.connect(self.reload)

    def current_path(self) -> str:
        return self.path.text().strip()

    def selected(self) -> list[str]:
        return [
            item.data(Qt.ItemDataRole.UserRole) for item in self.list.selectedItems()
        ]

    def reload(self):
        path = self.current_path()
        if self.device_mode:
            device = state.current_adb()
            if not device:
                self.status.setText("没有 ADB 设备。")
                return
            self.status.setText("读取中…")
            run_bg(
                lambda log: files.listdir(device.serial, path),
                on_ok=lambda data: (
                    self._filled(data)
                    if state.current_adb() == device and path == self.current_path()
                    else None
                ),
                on_fail=lambda message: self.status.setText(message),
            )
        else:
            try:
                self._filled(files.local_listdir(Path(path)))
            except Exception as exc:  # noqa: BLE001 - 路径错误直接显示
                self.status.setText(str(exc))

    def _filled(self, entries):
        self.list.clear()
        for entry in entries:
            prefix = "▸ " if entry.is_dir else "   "
            suffix = "" if entry.is_dir else f"   {entry.size}"
            item = QListWidgetItem(f"{prefix}{entry.name}{suffix}")
            item.setData(Qt.ItemDataRole.UserRole, entry.name)
            item.setData(Qt.ItemDataRole.UserRole + 1, entry.is_dir)
            if not entry.is_dir:
                item.setToolTip(entry.size)
            self.list.addItem(item)
        self.status.setText(f"{len(entries)} 项")

    def _open(self, item: QListWidgetItem):
        if not item.data(Qt.ItemDataRole.UserRole + 1):
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        base = self.current_path().rstrip("/")
        self.path.setText(f"{base}/{name}")
        self.reload()

    def _up(self):
        base = self.current_path().rstrip("/")
        if base in ("", "/") or (not self.device_mode and base == str(Path.home())):
            return
        self.path.setText(base.rsplit("/", 1)[0] or "/")
        self.reload()


class AdbTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setSpacing(10)

        self.local = Browser("本地", False, str(Path.home()))
        self.device = Browser("设备", True, "/sdcard")

        middle = QVBoxLayout()
        middle.setSpacing(6)
        middle.addWidget(
            button(
                "上传 →", lambda: self._push(), tip="把本地选中的项目推到设备当前目录"
            )
        )
        middle.addWidget(
            button(
                "← 下载", lambda: self._pull(), tip="把设备选中的项目拉到本地当前目录"
            )
        )
        middle.addWidget(button("刷新", self._reload_both, flat=True))
        middle.addWidget(button("新建文件夹", self._mkdir, flat=True))
        middle.addWidget(button("删除", self._remove, flat=True))
        middle.addStretch(1)

        layout.addWidget(self.local, 1)
        layout.addLayout(middle)
        layout.addWidget(self.device, 1)
        self._last_serial = None
        state.changed.connect(self._on_devices)
        self._reload_both()

    def _on_devices(self):
        device = state.current_adb()
        serial = device.serial if device else None
        if serial != self._last_serial:
            self._last_serial = serial
            self.device.list.clear()
            self.device.path.setText("/sdcard")
            self.device.reload()

    def _reload_both(self):
        self.local.reload()
        self.device.reload()

    def _push(self):
        device = state.current_adb()
        names = self.local.selected()
        if not device or not names:
            self.device.status.setText("先在左侧选择要上传的文件。")
            return
        target = self.device.current_path()
        base = Path(self.local.current_path())

        def work(log):
            for name in names:
                source = base / name
                files.push(device.serial, source, target, log)

        run_bg(work, on_ok=lambda _: self.device.reload())

    def _pull(self):
        device = state.current_adb()
        names = self.device.selected()
        if not device or not names:
            self.device.status.setText("先在右侧选择要下载的文件。")
            return
        source = self.device.current_path().rstrip("/")
        target = Path(self.local.current_path())

        def work(log):
            for name in names:
                files.pull(device.serial, f"{source}/{name}", target / name, log)

        run_bg(work, on_ok=lambda _: self.local.reload())

    def _mkdir(self):
        device = state.current_adb()
        if not device:
            self.device.status.setText("没有 ADB 设备。")
            return
        name, ok = QInputDialog.getText(self, "新建文件夹", "名称")
        if not ok or not name:
            return
        path = f"{self.device.current_path().rstrip('/')}/{name}"
        run_bg(
            lambda log: files.mkdir(device.serial, path),
            on_ok=lambda _: self.device.reload(),
        )

    def _remove(self):
        device = state.current_adb()
        names = self.device.selected()
        if not device or not names:
            self.device.status.setText("先在右侧选择要删除的项目。")
            return
        base = self.device.current_path().rstrip("/")

        def work(log):
            for name in names:
                files.remove(device.serial, f"{base}/{name}")

        run_bg(work, on_ok=lambda _: self.device.reload())


class MtpTab(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.addWidget(
            muted(
                "这里列出系统已经挂载的 MTP / 外接卷。没有的话：Linux 用文件管理器挂载手机，"
                "macOS 需要 Android File Transfer，Windows 直接用资源管理器打开手机；"
                "或者直接用 ADB 模式。"
            )
        )
        self.list = QListWidget()
        layout.addWidget(self.list, 1)
        bar = QHBoxLayout()
        bar.addWidget(button("刷新", self.reload))
        bar.addWidget(button("用文件管理器打开", self._open))
        bar.addStretch(1)
        layout.addLayout(bar)
        self.reload()

    def reload(self):
        self.list.clear()
        for mount in files.mtp_mounts():
            self.list.addItem(QListWidgetItem(str(mount)))

    def _open(self):
        item = self.list.currentItem()
        if item:
            files.open_in_manager(Path(item.text()))


class FilesPage(Page):
    title = "文件管理"
    subtitle = (
        "左边本地、右边设备，选中后直接上传或下载；MTP 模式只浏览系统已挂载的卷。"
    )

    def __init__(self):
        super().__init__()
        tabs = QTabWidget()
        self.adb = AdbTab()
        tabs.addTab(self.adb, "ADB")
        tabs.addTab(MtpTab(), "MTP")
        self.body.addWidget(tabs, 1)
