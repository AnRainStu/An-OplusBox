"""应用入口与主窗口（液态玻璃布局）。"""

from __future__ import annotations

import sys

from PySide6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, __version__
from .core import config
from .ui.about import AboutPage
from .ui.apps import AppsPage
from .ui.base import LogView, bus, busy, button, start_polling, state
from .ui.files import FilesPage
from .ui.flash import FlashPage
from .ui.home import HomePage
from .ui.root import RootPage
from .ui.theme import (
    ANIMATIONS_ENABLED,
    AnimatedStack,
    GlassCard,
    GlassNav,
    GlassRoot,
    GlassSplitter,
    apply_theme,
    is_dark,
    resolve_dark,
)
from .ui.unpack import UnpackPage

PAGES = [
    ("主页", HomePage),
    ("OPlus 刷机", FlashPage),
    ("Root 修补", RootPage),
    ("应用管理", AppsPage),
    ("文件管理", FilesPage),
    ("解包镜像", UnpackPage),
    ("关于", AboutPage),
]

THEME_MODES = ("auto", "light", "dark")
THEME_LABELS = {"auto": "自动", "light": "浅色", "dark": "深色"}
LOG_HEIGHT = 200


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1180, 820)
        self._window_animation = None
        self._log_animation = None
        self._log_visible = True
        self._log_sized = False

        self.nav = GlassNav()
        self.stack = AnimatedStack()
        for label, page_cls in PAGES:
            self.nav.addItem(label)
            self.stack.addWidget(page_cls())
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        title = QLabel(f"<b>{APP_NAME}</b>")
        title.setTextFormat(Qt.TextFormat.RichText)
        title.setContentsMargins(8, 4, 0, 0)
        self.device_chip = QLabel("未连接设备")
        self.device_chip.setObjectName("deviceChip")
        self.device_chip.setContentsMargins(8, 0, 0, 6)

        self.log = LogView()
        self.log.setMinimumHeight(0)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(16)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("pageSubtitle")
        self.progress_label.setVisible(False)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(10)
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.progress_label)

        log_box = QWidget()
        log_layout = QVBoxLayout(log_box)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.setSpacing(6)
        log_layout.addLayout(progress_row)
        log_layout.addWidget(self.log, 1)

        side_content = QVBoxLayout()
        side_content.addWidget(title)
        side_content.addWidget(self.device_chip)
        side_content.addWidget(self.nav, 1)
        side_content.addLayout(self._side_buttons())
        sidebar = GlassCard(content=side_content, interactive=False, shadow=False)
        sidebar.setFixedWidth(214)

        self.log_split = GlassSplitter(Qt.Orientation.Vertical)
        self.log_split.setChildrenCollapsible(True)
        self.log_split.setHandleWidth(10)
        self.log_split.addWidget(self.stack)
        self.log_split.addWidget(log_box)
        self.log_split.setStretchFactor(0, 5)
        self.log_split.setStretchFactor(1, 1)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self.log_split)

        root = GlassRoot()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 16, 16, 10)
        layout.setSpacing(14)
        row = QHBoxLayout()
        row.addWidget(sidebar)
        row.addWidget(right, 1)
        layout.addLayout(row)
        self.setCentralWidget(root)

        QShortcut(QKeySequence.StandardKey.Quit, self, activated=self.close)
        self.statusBar().showMessage("扫描设备…")
        state.changed.connect(self._update_status)
        bus.progress.connect(self._on_progress)
        bus.progress_done.connect(self._hide_progress)
        start_polling(self)
        self._sync_theme_button()

        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(5000)
        self._theme_timer.timeout.connect(self._sync_auto_theme)
        self._theme_timer.start()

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
        for widget in app.allWidgets():
            if isinstance(widget, LogView):
                widget.refresh_palette()
        bus.theme_changed.emit()

    def _toggle_log(self):
        target = 0 if self._log_visible else LOG_HEIGHT
        self._log_visible = not self._log_visible
        self.log_button.setText("日志" if self._log_visible else "日志＋")
        if not ANIMATIONS_ENABLED:
            sizes = self.log_split.sizes()
            total = sum(sizes) or self.log_split.height()
            self.log_split.setSizes([total - target, target])
            return
        if self._log_animation:
            try:
                self._log_animation.stop()
            except RuntimeError:
                pass
        start = self.log.height()
        animation = QVariantAnimation(self)
        animation.setDuration(220)
        animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        animation.setStartValue(start)
        animation.setEndValue(target)
        animation.valueChanged.connect(
            lambda value: self.log.setFixedHeight(int(value))
        )
        animation.finished.connect(lambda: self.log.setFixedHeight(target))
        animation.finished.connect(animation.deleteLater)
        self._log_animation = animation
        animation.start()

    def _apply_default_log_size(self):
        total = self.log_split.height()
        if total > LOG_HEIGHT + 120:
            self.log_split.setSizes([total - LOG_HEIGHT, LOG_HEIGHT])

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
            QTimer.singleShot(1500, self._hide_progress)

    def _hide_progress(self):
        self.progress.setVisible(False)
        self.progress_label.setVisible(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

    def _update_status(self):
        if not state.devices:
            self.statusBar().showMessage("没有检测到设备（USB 调试或 fastboot 模式）")
            self.device_chip.setText("未连接设备")
            return
        current = state.current()
        mode = (
            current.state
            if current.mode == "fastboot" and current.state
            else current.mode
        )
        self.device_chip.setText(f"{current.model or current.serial} · {mode}")
        label = current.label if current else f"{len(state.devices)} 台设备"
        self.statusBar().showMessage(f"设备：{label}")


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("An")
    app.setFont(QFont(app.font().family(), 10))
    apply_theme(app, config.get("theme", "auto"))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
