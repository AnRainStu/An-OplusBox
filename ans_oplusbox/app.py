"""应用入口与桌面工作区。"""

from __future__ import annotations

import sys

from PySide6.QtCore import (
    QByteArray,
    QEasingCurve,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, __version__
from .core import config
from .core.files import human_size
from .core.notify import notify
from .ui.about import AboutPage
from .ui.apps import AppsPage
from .ui.backup import BackupPage
from .ui.base import LogView, bus, busy, button, device_combo, start_polling, state
from .ui.files import FilesPage
from .ui.flash import FlashPage
from .ui.home import HomePage, MirrorPage
from .ui.icons import icon
from .ui.root import RootPage
from .ui.theme import (
    ANIMATIONS_ENABLED,
    AnimatedStack,
    FlashProgressBar,
    GlassCard,
    GlassNav,
    GlassSplitter,
    apply_theme,
    is_dark,
    resolve_dark,
)
from .ui.unpack import UnpackPage
from .ui.visual import EdlPage

PAGES = [
    ("主页", HomePage),
    ("刷机", FlashPage),
    ("EDL 刷写", EdlPage),
    ("投屏", MirrorPage),
    ("Root 修补", RootPage),
    ("应用管理", AppsPage),
    ("文件管理", FilesPage),
    ("数据备份", BackupPage),
    ("解包镜像", UnpackPage),
    ("关于", AboutPage),
]

THEME_MODES = ("auto", "light", "dark")
THEME_LABELS = {"auto": "自动", "light": "浅色", "dark": "深色"}
LOG_HEIGHT = 200


class Toast(QLabel):
    """右下角浮层：任务完成/失败的即时提示。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setWordWrap(True)
        self.setMinimumWidth(280)
        self.setMaximumWidth(430)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setVisible(False)
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._fade_out)
        self._animation = None

    def show_message(self, text: str, level: str = "ok"):
        self.setProperty("level", level)
        self.style().unpolish(self)
        self.style().polish(self)
        self.setText(text if len(text) <= 160 else text[:159] + "…")
        self.adjustSize()
        self._place()
        self.raise_()
        self.setVisible(True)
        self._fade_to(1.0, 160)
        self._hide_timer.start(4200)

    def _place(self):
        parent = self.parentWidget()
        if parent is None:
            return
        margin = 22
        self.move(
            max(margin, parent.width() - self.width() - margin),
            max(margin, parent.height() - self.height() - margin - 18),
        )

    def _fade_to(self, target: float, duration: int):
        if self._animation:
            try:
                self._animation.stop()
            except RuntimeError:
                pass
        animation = QPropertyAnimation(self._effect, b"opacity", self)
        animation.setDuration(duration)
        animation.setStartValue(self._effect.opacity())
        animation.setEndValue(target)
        animation.finished.connect(animation.deleteLater)
        self._animation = animation
        animation.start()

    def _fade_out(self):
        self._fade_to(0.0, 220)
        QTimer.singleShot(240, self.hide)


class MainWindow(QMainWindow):
    def __init__(self, *, poll=True):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(
            QSize(1180, 820).boundedTo(
                self.screen().availableGeometry().size() - QSize(32, 64)
            )
        )
        self.writing = False
        self.setWindowIcon(icon("logo"))
        saved_geometry = config.get("window_geometry")
        if saved_geometry:
            try:
                self.restoreGeometry(QByteArray.fromBase64(saved_geometry.encode()))
            except (ValueError, TypeError):
                pass
        self._window_animation = None
        self._log_animation = None
        self._log_visible = True
        self._log_sized = False

        self.nav = GlassNav()
        self.nav.setIconSize(QSize(18, 18))
        self.stack = AnimatedStack()
        for label, page_cls in PAGES:
            self.nav.addItem(label)
            self.stack.addWidget(page_cls())
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        title = QLabel("OPlusBox")
        title.setObjectName("brand")
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(28, 28))
        brand = QHBoxLayout()
        brand.setContentsMargins(6, 4, 0, 6)
        brand.setSpacing(8)
        brand.addWidget(mark)
        brand.addWidget(title, 1)
        self.device_chip = QLabel("未连接设备")
        self.device_chip.setObjectName("deviceChip")
        self.device_chip.setWordWrap(True)
        self.device_chip.setTextFormat(Qt.TextFormat.PlainText)
        self.device_chip.hide()

        self.log = LogView()
        self.log.setMinimumHeight(0)
        self.progress = FlashProgressBar()
        self.progress.setFixedHeight(16)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("pageSubtitle")
        self.progress_label.setVisible(False)

        self._progress_timer = QTimer(self)
        self._progress_timer.setSingleShot(True)
        self._progress_timer.timeout.connect(self._hide_progress)

        log_header = QHBoxLayout()
        log_title = QLabel("操作日志")
        log_title.setObjectName("logHeader")
        log_header.addWidget(log_title)
        log_header.addStretch(1)
        log_header.addWidget(
            button("复制", self._copy_log, flat=True, tip="复制全部日志")
        )
        log_header.addWidget(button("清空", self._clear_log, flat=True, tip="清空日志"))

        log_box = QFrame()
        log_box.setObjectName("logBox")
        log_layout = QVBoxLayout(log_box)
        log_layout.setContentsMargins(16, 3, 12, 6)
        log_layout.setSpacing(3)
        log_layout.addLayout(log_header)
        log_layout.addWidget(self.progress_label)
        log_layout.addWidget(self.progress)
        log_layout.addWidget(self.log, 1)

        side_content = QVBoxLayout()
        side_content.setSpacing(6)
        side_content.addLayout(brand)
        self.selector = device_combo()
        self.selector.setAccessibleName("当前设备")
        side_content.addWidget(self.selector)
        side_content.addWidget(self.device_chip)
        side_content.addWidget(self.nav, 1)
        side_content.addLayout(self._side_buttons())
        self.sidebar = GlassCard(content=side_content)
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(202)
        bus.theme_changed.connect(self._sync_icons)
        self._sync_icons()

        self.log_split = GlassSplitter(Qt.Orientation.Vertical)
        self.log_split.setChildrenCollapsible(True)
        self.log_split.setHandleWidth(10)
        self.log_split.addWidget(self.stack)
        self.log_split.addWidget(log_box)
        self.log_split.setStretchFactor(0, 5)
        self.log_split.setStretchFactor(1, 1)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.log_split, 1)
        self.setCentralWidget(root)
        self.nav.setFocus()

        QShortcut(QKeySequence.StandardKey.Quit, self, activated=self.close)
        self._update_status()
        self.stack.currentChanged.connect(self._update_status)
        state.changed.connect(self._update_status)
        bus.progress.connect(self._on_progress)
        bus.progress_done.connect(self._hide_regular_progress)
        bus.flash_progress.connect(self._on_flash_progress)
        bus.flash_progress_done.connect(self._on_flash_progress_done)
        bus.writing.connect(self._lock_write)
        bus.toast.connect(self._show_toast)
        self.toast = Toast(self.centralWidget())
        if poll:
            start_polling(self)
        self._sync_theme_button()

        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(5000)
        self._theme_timer.timeout.connect(self._sync_auto_theme)
        self._theme_timer.start()

    def _lock_write(self, active):
        self.writing = active
        self.nav.setEnabled(not active)
        self.selector.setEnabled(not active and bool(self.selector.count()))
        self.stack.setEnabled(not active)

    def _sync_icons(self):
        for i, (label, _) in enumerate(PAGES):
            self.nav.item(i).setIcon(icon(label))
        self.theme_button.setIcon(icon("主题"))
        self.log_button.setIcon(icon("日志"))

    def _side_buttons(self):
        layout = QVBoxLayout()
        layout.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.theme_button = button(
            "自动", self._cycle_theme, tip="主题：跟随系统 / 浅色 / 深色", flat=True
        )
        self.log_button = button(
            "日志", self._toggle_log, tip="展开或收起底部日志", flat=True
        )
        row.addWidget(self.theme_button)
        row.addWidget(self.log_button)
        layout.addLayout(row)
        layout.addWidget(button("退出", self.close, tip="退出 An's OPlusBox (Ctrl+Q)"))
        return layout

    def _current_mode(self) -> str:
        mode = config.get("theme", "auto")
        return mode if mode in THEME_MODES else "auto"

    def _sync_theme_button(self):
        mode = self._current_mode()
        self.theme_button.setText(THEME_LABELS[mode])
        if mode == "auto":
            self.theme_button.setToolTip(
                f"主题：跟随系统（当前{'深色' if is_dark() else '浅色'}）"
            )
        else:
            self.theme_button.setToolTip(f"主题：{THEME_LABELS[mode]}（点击切换）")

    def _sync_auto_theme(self):
        if self._current_mode() != "auto":
            return
        app = QApplication.instance()
        if app is None or resolve_dark(app, "auto") == is_dark():
            return
        self._apply_theme()
        self._sync_theme_button()

    def _cycle_theme(self):
        mode = self._current_mode()
        nxt = THEME_MODES[(THEME_MODES.index(mode) + 1) % len(THEME_MODES)]
        config.set("theme", nxt)
        self._apply_theme()
        self._sync_theme_button()

    def _apply_theme(self):
        app = QApplication.instance()
        if app is None:
            return
        apply_theme(app, self._current_mode())
        bus.theme_changed.emit()

    def _toggle_log(self):
        total = sum(self.log_split.sizes()) or self.log_split.height()
        target = 0 if self._log_visible else min(LOG_HEIGHT, total // 5)
        self._log_visible = not self._log_visible
        self.log_button.setText("日志" if self._log_visible else "日志＋")
        if not ANIMATIONS_ENABLED:
            self.log_split.setSizes([total - target, target])
            return
        if self._log_animation:
            try:
                self._log_animation.stop()
            except RuntimeError:
                pass
        start = self.log_split.sizes()[1]
        animation = QVariantAnimation(self)
        animation.setDuration(220)
        animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        animation.setStartValue(start)
        animation.setEndValue(target)
        animation.valueChanged.connect(
            lambda value: self.log_split.setSizes([total - int(value), int(value)])
        )
        animation.finished.connect(animation.deleteLater)
        self._log_animation = animation
        animation.start()

    def _apply_default_log_size(self):
        total = self.log_split.height()
        saved = config.get("log_sizes")
        if isinstance(saved, list) and len(saved) == 2 and sum(saved) > 100:
            self.log_split.setSizes([int(saved[0]), int(saved[1])])
            self._log_visible = bool(saved[1])
            return
        height = min(LOG_HEIGHT, total // 5)
        self.log_split.setSizes([total - height, height])

    def showEvent(self, event):
        super().showEvent(event)
        if not self._log_sized:
            self._log_sized = True
            QTimer.singleShot(0, self._apply_default_log_size)
        if self._window_animation or not self.windowHandle() or not ANIMATIONS_ENABLED:
            return
        self.setWindowOpacity(0.86)
        animation = QPropertyAnimation(self, b"windowOpacity", self)
        animation.setDuration(280)
        animation.setStartValue(0.86)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda: self.setWindowOpacity(1.0))
        animation.finished.connect(animation.deleteLater)
        self._window_animation = animation
        animation.start()

    def closeEvent(self, event):
        if self.writing:
            event.ignore()
            bus.toast.emit("操作进行中，完成后再退出。", "warn")
            return
        try:
            config.set(
                "window_geometry", bytes(self.saveGeometry().toBase64()).decode()
            )
            config.set("log_sizes", [int(size) for size in self.log_split.sizes()])
        except Exception as exc:  # noqa: BLE001 - 关闭时保存失败不影响退出
            print(f"保存窗口状态失败：{exc}")
        if busy():
            answer = QMessageBox.question(
                self,
                "退出",
                "还有刷机 / 修补任务在运行，退出会中断它。确定退出吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        event.accept()

    def _on_progress(self, current: int, total: int, label: str):
        if self.progress.flashing:
            return
        self._progress_timer.stop()
        self.progress.setVisible(True)
        self.progress_label.setVisible(True)
        text = label if len(label) <= 30 else label[:29] + "…"
        self.progress_label.setText(f"{text}  {current}/{total}" if total > 0 else text)
        if total <= 0:
            self.progress.setRange(0, 0)
            return
        self.progress.setRange(0, total)
        self.progress.setValue(current)
        if current >= total:
            self._progress_timer.start(1500)

    def _on_flash_progress(self, current: int, total: int, label: str):
        self._progress_timer.stop()
        if not self.progress.flashing or total <= 0:
            self.progress.set_flashing(False)
            self.progress.setRange(0, 10000)
            self.progress.setValue(0)
            self.progress.set_flashing(True)
        details = ""
        if total > 0:
            value = min(10000, current * 10000 // total)
            self.progress.setValue(value)
            details = f"  ·  {value // 10 / 10:.1f}%  ·  {human_size(current)} / {human_size(total)}"
        text = label if len(label) <= 36 else label[:35] + "…"
        self.progress_label.setText(text + details)
        self.progress_label.setToolTip(label)
        self.progress_label.show()
        self.progress.show()

    def _on_flash_progress_done(self, success: bool):
        if success:
            self._progress_timer.start(700)
        else:
            self._hide_progress()

    def _hide_regular_progress(self):
        if not self.progress.flashing:
            self._hide_progress()

    def _hide_progress(self):
        self._progress_timer.stop()
        self.progress.setVisible(False)
        self.progress_label.setVisible(False)
        self.progress_label.setToolTip("")
        self.progress.set_flashing(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

    def _copy_log(self):
        QGuiApplication.clipboard().setText(self.log.toPlainText())

    def _clear_log(self):
        self.log.clear()

    def _show_toast(self, text: str, level: str = "ok"):
        self.toast.show_message(text, level)
        if not self.isActiveWindow():
            notify(APP_NAME, text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "sidebar"):
            self.sidebar.setFixedWidth(176 if self.width() < 980 else 202)
            height = max(
                36 if self.height() >= 640 else 32, self.fontMetrics().height() + 12
            )
            if self.nav.item(0).sizeHint().height() != height:
                for i in range(self.nav.count()):
                    self.nav.item(i).setSizeHint(QSize(124, height))
        if hasattr(self, "toast"):
            self.toast._place()

    def _update_status(self):
        edl = isinstance(self.stack.currentWidget(), EdlPage)
        self.selector.setVisible(not edl)
        if edl:
            self.device_chip.setText("9008 · 在右侧选择设备")
            self.device_chip.show()
            self.statusBar().showMessage(
                "EDL 使用独立的 9008 序列号。ADB 与 Fastboot 设备不会参与写入。"
            )
            return
        self.device_chip.setVisible(bool(state.devices))
        if not state.current():
            self.statusBar().showMessage("没有检测到设备（USB 调试或 fastboot 模式）")
            self.device_chip.setText(
                "请选择目标设备" if state.devices else "未连接设备"
            )
            if state.devices:
                self.statusBar().showMessage(
                    f"{len(state.devices)} 台设备 · 请在侧栏选择目标"
                )
            return
        current = state.current()
        mode = (
            current.state
            if current.mode == "fastboot" and current.state
            else current.mode
        )
        detail = (
            current.serial
            if self.selector.currentText() != current.serial
            else current.model
        )
        self.device_chip.setText(f"{detail} · {mode}" if detail else mode)
        label = current.label if current else f"{len(state.devices)} 台设备"
        self.statusBar().showMessage(f"设备：{label}")


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("An")
    apply_theme(app, config.get("theme", "auto"))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
