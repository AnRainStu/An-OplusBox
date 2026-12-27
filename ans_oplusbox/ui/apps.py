"""应用管理页。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
)

from ..core import apps, config
from .base import Page, button, group, muted, run_bg, state

VIEWS = [
    ("应用（有桌面图标）", "user"),
    ("仅第三方", "third"),
    ("系统应用", "system"),
    ("全部", "all"),
]


class AppsPage(Page):
    title = "应用管理"
    subtitle = "默认只显示有桌面入口的应用；底层包、overlay 默认隐藏，可随时取消。"

    def __init__(self):
        super().__init__()
        self.all_packages: list[str] = []
        self.disabled: set[str] = set()
        self._loaded = False
        self._last_serial = None

        self.search = QLineEdit()
        self.search.setPlaceholderText("过滤包名…")
        self.view = QComboBox()
        for label, value in VIEWS:
            self.view.addItem(label, value)
        index = self.view.findData(config.get("apps_view", "user"))
        self.view.setCurrentIndex(max(index, 0))

        self.hide_internal = QCheckBox("隐藏底层包")
        self.hide_internal.setChecked(bool(config.get("apps_hide_internal", True)))
        self.frozen = QCheckBox("只看已冻结")

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.view)
        top.addWidget(self.hide_internal)
        top.addWidget(self.frozen)
        top.addWidget(button("刷新", self.reload))
        self.body.addWidget(group("列表", top))

        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.body.addWidget(self.list, 1)

        self.status = muted("连接设备后点刷新。")
        actions = QHBoxLayout()
        for label, handler in [
            ("冻结", self._freeze),
            ("解冻", self._unfreeze),
            ("清除数据", self._clear),
            ("卸载", self._uninstall),
            ("提取 APK", self._extract),
            ("安装 APK", self._install),
        ]:
            actions.addWidget(button(label, handler))
        actions.addWidget(self.status, 1)
        self.body.addLayout(actions)

        self.search.textChanged.connect(self._fill)
        self.frozen.toggled.connect(self._fill)
        self.hide_internal.toggled.connect(self._toggle_internal)
        self.view.currentIndexChanged.connect(self._view_changed)
        state.changed.connect(self._on_devices)

    def _toggle_internal(self, checked: bool):
        config.set("apps_hide_internal", checked)
        self._fill()

    def _view_changed(self, _index: int):
        config.set("apps_view", self.view.currentData())
        self.reload()

    def _on_devices(self):
        device = state.current_adb()
        serial = device.serial if device else None
        if serial != self._last_serial:
            self._last_serial = serial
            self.all_packages.clear()
            self.list.clear()
            if self._loaded or self.isVisible():
                self.reload()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._loaded:
            self.reload()

    def reload(self):
        device = state.current_adb()
        if not device:
            self.status.setText("没有 ADB 设备。")
            return
        mode = self.view.currentData()
        self.status.setText("读取应用列表…")

        def work(log):
            return apps.list_packages(device.serial, mode), apps.disabled_packages(
                device.serial
            )

        run_bg(
            work,
            on_ok=lambda data: (
                self._loaded_data(data) if state.current_adb() == device else None
            ),
        )

    def _loaded_data(self, result):
        self.all_packages, self.disabled = result
        self._loaded = True
        self._fill()

    def _fill(self):
        needle = self.search.text().strip().lower()
        hide = self.hide_internal.isChecked()
        self.list.clear()
        shown = 0
        for package in self.all_packages:
            if needle and needle not in package.lower():
                continue
            if hide and apps.is_internal(package):
                continue
            if self.frozen.isChecked() and package not in self.disabled:
                continue
            mark = "○ " if package in self.disabled else "● "
            self.list.addItem(QListWidgetItem(mark + package))
            shown += 1

        if not self.all_packages:
            self.status.setText("这个视图下没有应用，换一个视图看看。")
        else:
            self.status.setText(
                f"显示 {shown} / {len(self.all_packages)} 个，已冻结 {len(self.disabled)} 个。"
            )

    def _selected(self) -> list[str]:
        return [item.text()[2:] for item in self.list.selectedItems()]

    def _each(self, fn):
        device = state.current_adb()
        packages = self._selected()
        if not device or not packages:
            self.status.setText("先选择应用。")
            return
        run_bg(
            lambda log: [fn(device.serial, package, log) for package in packages],
            on_ok=lambda _: self.reload(),
        )

    def _freeze(self):
        self._each(lambda serial, package, log: apps.freeze(serial, package, True, log))

    def _unfreeze(self):
        self._each(
            lambda serial, package, log: apps.freeze(serial, package, False, log)
        )

    def _clear(self):
        self._each(apps.clear_data)

    def _uninstall(self):
        self._each(apps.uninstall)

    def _extract(self):
        device = state.current_adb()
        packages = self._selected()
        if not device or not packages:
            self.status.setText("先选择应用。")
            return
        dest = QFileDialog.getExistingDirectory(
            self, "提取到", config.get("apk_dir", str(Path.home()))
        )
        if not dest:
            return
        config.set("apk_dir", dest)
        run_bg(
            lambda log: [
                str(apps.extract_apk(device.serial, package, Path(dest), log))
                for package in packages
            ],
            on_ok=lambda paths: self.status.setText(f"已提取：{paths[-1]}"),
        )

    def _install(self):
        device = state.current_adb()
        if not device:
            self.status.setText("没有 ADB 设备。")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 APK", str(Path.home()), "APK (*.apk)"
        )
        if not path:
            return
        run_bg(
            lambda log: apps.install(device.serial, Path(path), log),
            on_ok=lambda _: self.status.setText("已安装。"),
        )
