"""界面公共件：日志总线、后台任务、设备状态、页面基类。"""

from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QFontDatabase, QPalette, QTextCharFormat
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..core import device as dev
from ..core.logs import classify
from .theme import GlassCard, current


class Bus(QObject):
    log = Signal(str)
    theme_changed = Signal()
    progress = Signal(int, int, str)
    progress_done = Signal()
    flash_progress = Signal(object, object, str)
    flash_progress_done = Signal(bool)
    writing = Signal(bool)
    toast = Signal(str, str)


bus = Bus()


class _Task(QObject):
    ok = Signal(object)
    fail = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn


class _Runner(QRunnable):
    def __init__(self, task: _Task):
        super().__init__()
        self.task = task

    def run(self):
        try:
            result = self.task.fn(bus.log.emit)
        except Exception as exc:  # noqa: BLE001 - 后台任务的所有异常都要回到界面
            try:
                self.task.fail.emit(str(exc))
            except RuntimeError:  # 窗口已关闭，任务对象已释放
                pass
        else:
            try:
                self.task.ok.emit(result)
            except RuntimeError:
                pass


_pool = QThreadPool.globalInstance()
_pool.setMaxThreadCount(4)
_tasks: set[_Task] = set()
_busy = 0


def busy() -> bool:
    return _busy > 0


def run_bg(fn, on_ok=None, on_fail=None) -> None:
    """在后台线程执行 fn(log)，完成后在界面线程回调。"""
    global _busy
    task = _Task(fn)

    def _ok(result):
        global _busy
        _busy -= 1
        _tasks.discard(task)
        if on_ok:
            on_ok(result)

    def _fail(message):
        global _busy
        _busy -= 1
        _tasks.discard(task)
        bus.log.emit(f"✗ {message}")
        if on_fail:
            on_fail(message)

    task.ok.connect(_ok)
    task.fail.connect(_fail)
    _tasks.add(task)
    _busy += 1
    _pool.start(_Runner(task))


class DeviceState(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.devices: list[dev.Device] = []
        self.serial: str | None = None
        self.last_target: str | None = None

    def current(self) -> dev.Device | None:
        return next((d for d in self.devices if d.serial == self.serial), None)

    def current_adb(self) -> dev.Device | None:
        current = self.current()
        if current and current.mode == "adb" and current.state == "device":
            return current
        return None

    def apply(self, devices) -> None:
        serial = self.serial or self.last_target
        if not serial and len(devices) == 1:
            serial = devices[0].serial
        self.last_target = serial
        if sum(d.serial == serial for d in devices) != 1:
            serial = None
        if (self.devices, self.serial) == (devices, serial):
            return
        self.devices, self.serial = devices, serial
        self.changed.emit()


state = DeviceState()


def start_polling(parent: QObject) -> None:
    timer = QTimer(parent)
    timer.setInterval(4000)

    def tick():
        if getattr(parent, "writing", False):
            return
        run_bg(lambda log: dev.all_devices(), on_ok=_apply)

    def _apply(devices):
        if not getattr(parent, "writing", False):
            state.apply(devices)

    timer.timeout.connect(tick)
    timer.start()
    tick()


class LogView(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.setObjectName("log")
        self.setReadOnly(True)
        self.setMaximumBlockCount(5000)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSizeF(9.5)
        self.setFont(font)
        self.setPlaceholderText("操作日志会显示在这里")
        self.refresh_palette()
        bus.log.connect(self.append_line)

    def append_line(self, text: str):
        level = classify(text)
        cursor = self.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        fmt = QTextCharFormat()
        if level:
            fmt.setForeground(QColor(current[f"log_{level}"]))
        cursor.insertText(text + "\n", fmt)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def refresh_palette(self):
        palette = self.palette()
        palette.setColor(
            QPalette.ColorRole.PlaceholderText, QColor(current["placeholder"])
        )
        self.setPalette(palette)


class Page(QWidget):
    title = ""
    subtitle = ""

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.viewport().setAutoFillBackground(False)
        inner = QWidget()
        inner.setObjectName("page")
        self.body = QVBoxLayout(inner)
        self.body.setContentsMargins(12, 8, 12, 12)
        self.body.setSpacing(12)
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        if self.title:
            heading = QLabel(self.title)
            heading.setObjectName("pageTitle")
            self.body.addWidget(heading)
        if self.subtitle:
            sub = QLabel(self.subtitle)
            sub.setObjectName("pageSubtitle")
            sub.setWordWrap(True)
            self.body.addWidget(sub)


def button(
    text: str, on_click=None, tip: str = "", accent: bool = False, flat: bool = False
) -> QPushButton:
    btn = QPushButton(text)
    if accent:
        btn.setProperty("accent", True)
    if flat:
        btn.setProperty("flat", True)
    if on_click:
        btn.clicked.connect(on_click)
    if tip:
        btn.setToolTip(tip)
    return btn


def row(*widgets, stretch_end: bool = True) -> QHBoxLayout:
    layout = QHBoxLayout()
    for widget in widgets:
        if widget is None:
            layout.addStretch(1)
        else:
            layout.addWidget(widget)
    if stretch_end:
        layout.addStretch(1)
    return layout


def group(title: str, content) -> GlassCard:
    return GlassCard(title, content)


class DeviceCombo(QComboBox):
    """设备下拉：作为 QObject 持有连接，窗口销毁时自动断开。"""

    def __init__(self):
        super().__init__()
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.setMinimumContentsLength(8)
        self.setPlaceholderText("未连接设备")
        self.fill()
        state.changed.connect(self.fill)
        self.currentIndexChanged.connect(self.pick)

    def fill(self):
        current = state.serial
        self.blockSignals(True)
        self.clear()
        self.setPlaceholderText("选择设备" if state.devices else "未连接设备")
        for item in state.devices:
            if sum(d.serial == item.serial for d in state.devices) == 1:
                self.addItem(
                    item.serial
                    if len(state.devices) > 1
                    else item.model or item.serial,
                    item.serial,
                )
                self.setItemData(
                    self.count() - 1, item.label, Qt.ItemDataRole.ToolTipRole
                )
        index = self.findData(current)
        self.setCurrentIndex(index)
        self.setToolTip(state.current().label if state.current() else "选择目标设备")
        self.blockSignals(False)
        self.setEnabled(bool(self.count()))

    def pick(self, index: int):
        if index >= 0 and state.serial != self.itemData(index):
            state.serial = self.itemData(index)
            state.last_target = state.serial
            state.changed.emit()


def device_combo() -> QComboBox:
    return DeviceCombo()


def hline() -> QLabel:
    line = QLabel()
    line.setFixedHeight(1)
    line.setStyleSheet("background: palette(mid);")
    return line


def muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("pageSubtitle")
    label.setWordWrap(True)
    return label


def align_top() -> Qt.AlignmentFlag:
    return Qt.AlignmentFlag.AlignTop
