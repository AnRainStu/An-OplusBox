"""数据备份页（Beta）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
)

from ..core import apps, backup, config
from ..core.proc import BoxError
from .base import Page, bus, button, muted, run_bg, state

VIEWS = [
    ("用户应用（有桌面图标）", "user"),
    ("仅第三方", "third"),
    ("全部", "all"),
]


class BackupPage(Page):
    def __init__(self):
        super().__init__()
        self.packages: list[str] = []
        self._selected: set[str] = set()
        self._filling = False
        self._loaded = False
        self._last_serial = None
        title = QLabel("数据备份")
        title.setObjectName("pageTitle")
        header = QHBoxLayout()
        header.addWidget(title)
        header.addWidget(muted("Beta · 需要 Root。备份含未加密的 APK 和应用数据。"), 1)
        self.body.addLayout(header)

        self.search = QLineEdit()
        self.search.setPlaceholderText("过滤包名…")
        self.view = QComboBox()
        for label, value in VIEWS:
            self.view.addItem(label, value)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.view)
        top.addWidget(button("读取列表", self.reload))
        self.body.addLayout(top)

        self.list = QListWidget()
        self.list.setMinimumHeight(100)
        self.body.addWidget(self.list, 1)
        tools_row = QHBoxLayout()
        self.selected_label = muted("未读取应用列表。")
        tools_row.addWidget(self.selected_label, 1)
        tools_row.addWidget(button("全选", lambda: self._check_all(True), flat=True))
        tools_row.addWidget(button("全不选", lambda: self._check_all(False), flat=True))
        self.body.addLayout(tools_row)

        self.outdir = QLineEdit(
            config.get("backup_outdir", str(Path.home() / "OPlusBox-Backup"))
        )
        out = QHBoxLayout()
        out.addWidget(self.outdir, 1)
        out.addWidget(button("备份目录", self._pick_outdir))
        self.body.addLayout(out)

        self.start = button("开始备份", self._start, accent=True)
        self.restore_btn = button("从备份还原…", self._restore)
        self.status = muted("连接设备后读取列表。")
        controls = QHBoxLayout()
        controls.addWidget(self.start)
        controls.addWidget(self.restore_btn)
        controls.addWidget(self.status, 1)
        self.body.addLayout(controls)

        self.search.textChanged.connect(self._fill)
        self.view.currentIndexChanged.connect(self._view_changed)
        self.list.itemChanged.connect(self._sync_selection)
        state.changed.connect(self._on_devices)

    def _view_changed(self, _index: int):
        self.reload()

    def _on_devices(self):
        device = state.current_adb()
        serial = device.serial if device else None
        if serial != self._last_serial:
            self._last_serial = serial
            self.packages.clear()
            self._selected.clear()
            self._fill()
            if self._loaded or self.isVisible():
                self.reload()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._loaded:
            self.reload()

    def _pick_outdir(self):
        path = QFileDialog.getExistingDirectory(
            self, "备份保存到", self.outdir.text() or str(Path.home())
        )
        if path:
            self.outdir.setText(path)

    def reload(self):
        device = state.current_adb()
        if not device:
            self.status.setText("没有 ADB 设备。")
            return
        mode = self.view.currentData()
        self.status.setText("读取应用列表…")
        run_bg(
            lambda _log: apps.list_packages(device.serial, mode),
            on_ok=lambda data: (
                self._loaded_data(data) if state.current_adb() == device else None
            ),
        )

    def _loaded_data(self, packages: list[str]):
        self._loaded = True
        self.packages = packages
        self._selected &= set(packages)
        self._fill()
        self.status.setText(
            f"发现 {len(packages)} 个应用。" if packages else "没有可备份的应用。"
        )

    def _checked(self) -> set[str]:
        return {
            self.list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.list.count())
            if self.list.item(index).checkState() == Qt.CheckState.Checked
        }

    def _fill(self):
        keyword = self.search.text().strip().lower()
        self._filling = True
        self.list.clear()
        for package in self.packages:
            if keyword and keyword not in package.lower():
                continue
            item = QListWidgetItem(package)
            item.setData(Qt.ItemDataRole.UserRole, package)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked
                if package in self._selected
                else Qt.CheckState.Unchecked
            )
            self.list.addItem(item)
        self._filling = False
        self._update_label()

    def _sync_selection(self, _item):
        if self._filling:
            return
        visible = {
            self.list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.list.count())
        }
        self._selected = (self._selected - visible) | self._checked()
        self._update_label()

    def _check_all(self, checked: bool):
        visible = {
            self.list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.list.count())
        }
        if checked:
            self._selected |= visible
        else:
            self._selected -= visible
        self._filling = True
        for index in range(self.list.count()):
            self.list.item(index).setCheckState(
                Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            )
        self._filling = False
        self._update_label()

    def _update_label(self):
        self.selected_label.setText(
            f"已选 {len(self._selected)} / {len(self.packages)} 个应用。"
            if self.packages
            else "未读取应用列表。"
        )

    def _start(self):
        device = state.current_adb()
        if not device:
            self.status.setText("先连接设备。")
            return
        selected = sorted(self._selected)
        if not selected:
            self.status.setText("先勾选要备份的应用。")
            return
        outdir = Path(self.outdir.text()).expanduser()
        try:
            outdir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.status.setText(f"无法创建目录：{exc}")
            return
        config.set("backup_outdir", str(outdir))
        bus.writing.emit(True)
        self.start.setEnabled(False)
        self.status.setText("备份中…")
        bus.progress.emit(0, 0, "检查 Root…")

        def work(log):
            return backup.backup(
                device.serial,
                selected,
                outdir,
                log=log,
                progress=lambda i, t, label: bus.progress.emit(i, t, label),
            )

        def done(folder: Path):
            bus.writing.emit(False)
            self.start.setEnabled(True)
            bus.progress_done.emit()
            self.status.setText(f"备份完成：{folder}")
            bus.toast.emit(f"备份完成：{folder.name}", "ok")

        def failed(message: str):
            bus.writing.emit(False)
            self.start.setEnabled(True)
            bus.progress_done.emit()
            self.status.setText(f"失败：{message}")
            bus.toast.emit(f"备份失败：{message}", "bad")

        run_bg(work, on_ok=done, on_fail=failed)

    def _restore(self):
        device = state.current_adb()
        if not device:
            self.status.setText("先连接设备。")
            return
        folder = QFileDialog.getExistingDirectory(
            self, "选择备份目录", self.outdir.text() or str(Path.home())
        )
        if not folder:
            return
        try:
            manifest = backup.list_backup(Path(folder))
        except BoxError as exc:
            self.status.setText(f"无法读取备份：{exc}")
            return
        packages = [entry["package"] for entry in manifest["apps"]]
        preview = "、".join(packages[:4]) + ("…" if len(packages) > 4 else "")
        answer = QMessageBox.warning(
            self,
            "还原备份",
            f"将把 {len(packages)} 个应用的数据写回设备 {device.serial}：{preview}\n\n"
            "会覆盖这些应用当前的数据并强制停止它们；建议先备份当前数据。\n继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes or state.current_adb() != device:
            self.status.setText("已取消还原。")
            return
        self.start.setEnabled(False)
        bus.writing.emit(True)
        self.restore_btn.setEnabled(False)
        self.status.setText("还原中…")
        bus.progress.emit(0, 0, "检查 Root…")

        def work(log):
            return backup.restore(
                device.serial,
                Path(folder),
                log=log,
                progress=lambda i, t, label: bus.progress.emit(i, t, label),
            )

        def done(restored: list[str]):
            bus.writing.emit(False)
            self.start.setEnabled(True)
            self.restore_btn.setEnabled(True)
            bus.progress_done.emit()
            self.status.setText(f"还原完成：{len(restored)} 个应用，重启后生效。")
            bus.toast.emit(f"还原完成：{len(restored)} 个应用", "ok")

        def failed(message: str):
            bus.writing.emit(False)
            self.start.setEnabled(True)
            self.restore_btn.setEnabled(True)
            bus.progress_done.emit()
            self.status.setText(f"失败：{message}")
            bus.toast.emit(f"还原失败：{message}", "bad")

        run_bg(work, on_ok=done, on_fail=failed)
