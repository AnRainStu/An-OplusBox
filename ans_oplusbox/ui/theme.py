"""桌面主题：配色令牌、深色模式、动画与全局 QSS。"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QLabel,
    QLayout,
    QListWidget,
    QProgressBar,
    QSplitter,
    QSplitterHandle,
    QStackedWidget,
    QVBoxLayout,
)

ANIMATIONS_ENABLED = os.environ.get("AN_OPLUSBOX_NO_ANIMATION", "").lower() not in {
    "1",
    "true",
    "yes",
}

ACCENT = "#365f94"


class FlashProgressBar(QProgressBar):
    def __init__(self):
        super().__init__()
        self.flashing = False
        self._shown_value = 0.0
        self._fill = QVariantAnimation(self)
        self._fill.setDuration(220)
        self._fill.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fill.valueChanged.connect(self._draw_value)
        self._sheen = QVariantAnimation(self)
        self._sheen.setDuration(1600)
        self._sheen.setLoopCount(-1)
        self._sheen.setStartValue(0.0)
        self._sheen.setEndValue(1.0)
        self._sheen.valueChanged.connect(lambda _: self.update())
        self.valueChanged.connect(self._animate_value)

    def set_flashing(self, flashing: bool):
        self.flashing = flashing
        if not flashing:
            self._fill.stop()
            self._sheen.stop()
            self._shown_value = 0.0
        elif self.isVisible() and ANIMATIONS_ENABLED:
            self._sheen.start()
        self.update()

    def _draw_value(self, value: float):
        self._shown_value = value
        self.update()

    def _animate_value(self, value: int):
        if not self.flashing:
            return
        target = value / self.maximum()
        if not ANIMATIONS_ENABLED:
            self._draw_value(target)
            return
        self._fill.stop()
        self._fill.setStartValue(self._shown_value)
        self._fill.setEndValue(target)
        self._fill.start()

    def showEvent(self, event):
        super().showEvent(event)
        if self.flashing and ANIMATIONS_ENABLED:
            self._sheen.start()

    def hideEvent(self, event):
        self._sheen.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        if not self.flashing:
            super().paintEvent(event)
            return
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2
        dark = is_dark()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor("#4a3d61" if dark else "#d8c9ef"))
            painter.setBrush(QColor("#251e36" if dark else "#f1eaf9"))
            painter.drawRoundedRect(rect, radius, radius)
            track = QPainterPath()
            track.addRoundedRect(rect, radius, radius)
            painter.setClipPath(track)
            painter.setPen(Qt.PenStyle.NoPen)
            fill = QRectF(rect)
            fill.setWidth(rect.width() * self._shown_value)
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0.0, QColor("#7442d6"))
            gradient.setColorAt(1.0, QColor("#b37cf6"))
            painter.setBrush(gradient)
            painter.drawRoundedRect(fill, radius, radius)
            if ANIMATIONS_ENABLED:
                glow = QColor(210, 154, 255, 140)
                clear = QColor(210, 154, 255, 0)
                span = max(rect.width() * 0.22, 30)
                phase = self._sheen.currentValue() or 0.0
                x = rect.left() - span + (rect.width() + span) * phase
                beam = QLinearGradient(x, 0, x + span, 0)
                beam.setColorAt(0.0, clear)
                beam.setColorAt(0.65, glow)
                beam.setColorAt(1.0, clear)
                painter.fillRect(rect, beam)


LIGHT = {
    "dark": "0",
    "window": "#e1ebf6",
    "text": "#132c50",
    "muted": "#3c5778",
    "panel": "rgba(243,249,255,0.86)",
    "edge": "rgba(255,255,255,0.86)",
    "nav_fill": "rgba(250,253,255,0.91)",
    "focus": "#21518b",
    "button_bg": "rgba(255, 255, 255, 0.62)",
    "button_border": "rgba(85,126,174,0.31)",
    "button_hover": "#fafdff",
    "button_pressed": "#cedff5",
    "button_disabled_bg": "rgba(255, 255, 255, 0.28)",
    "button_disabled_text": "rgba(70, 80, 95, 0.42)",
    "input_bg": "rgba(255, 255, 255, 0.72)",
    "input_border": "#a7bdd5",
    "input_focus_bg": "rgba(255, 255, 255, 0.9)",
    "input_disabled_bg": "rgba(255, 255, 255, 0.35)",
    "list_bg": "rgba(255, 255, 255, 0.44)",
    "list_border": "rgba(85,126,174,0.26)",
    "list_hover": "#e3effb",
    "list_selected": "#c8def7",
    "list_selected_text": "#112f54",
    "nav_hover": "rgba(255, 255, 255, 90)",
    "nav_text": "#29496e",
    "nav_text_selected": "#123966",
    "log_bg": "rgba(20,43,75,0.89)",
    "log_text": "#eaf4ff",
    "log_border": "rgba(255, 255, 255, 0.35)",
    "placeholder": "#526989",
    "splitter": "rgba(90, 105, 130, 0.16)",
    "splitter_hover": "rgba(90, 105, 130, 0.34)",
    "scroll": "rgba(90, 105, 130, 0.35)",
    "scroll_hover": "rgba(90, 105, 130, 0.55)",
    "popup_bg": "rgba(252, 253, 255, 0.98)",
    "popup_border": "#d6ddec",
    "tab_bg": "rgba(255, 255, 255, 0.5)",
    "checkbox_bg": "rgba(255, 255, 255, 0.8)",
    "checkbox_border": "rgba(120, 135, 160, 0.55)",
    "toast_bg": "rgba(255, 255, 255, 0.96)",
    "toast_border": "rgba(120, 140, 170, 0.35)",
    "tooltip_bg": "rgba(255, 255, 255, 0.98)",
    "tooltip_border": "#d6ddec",
    "solid_base": "#ffffff",
    "log_ok": "#7ee2a8",
    "log_bad": "#ff8a8a",
    "log_warn": "#ffbe5c",
    "bad_text": "#c62828",
    "warn_text": "#a86400",
    "ok_text": "#1c7d3f",
    "info_text": "#0b57c2",
    "rail": "rgba(226,238,251,0.82)",
}

DARK = {
    "dark": "1",
    "window": "#122748",
    "text": "#f1f7ff",
    "muted": "#bfd2ed",
    "panel": "rgba(16,35,67,0.88)",
    "edge": "rgba(198,224,255,0.26)",
    "nav_fill": "rgba(105,154,215,0.42)",
    "focus": "#aedaff",
    "button_bg": "rgba(255, 255, 255, 0.08)",
    "button_border": "rgba(255, 255, 255, 0.14)",
    "button_hover": "rgba(255, 255, 255, 0.16)",
    "button_pressed": "rgba(255, 255, 255, 0.22)",
    "button_disabled_bg": "rgba(255, 255, 255, 0.04)",
    "button_disabled_text": "rgba(220, 230, 245, 0.32)",
    "input_bg": "rgba(255, 255, 255, 0.07)",
    "input_border": "rgba(255, 255, 255, 0.16)",
    "input_focus_bg": "rgba(255, 255, 255, 0.12)",
    "input_disabled_bg": "rgba(255, 255, 255, 0.03)",
    "list_bg": "rgba(255, 255, 255, 0.05)",
    "list_border": "rgba(255, 255, 255, 0.12)",
    "list_hover": "rgba(255, 255, 255, 0.09)",
    "list_selected": "#34577e",
    "list_selected_text": "#f1f8ff",
    "nav_hover": "rgba(255, 255, 255, 0.07)",
    "nav_text": "#d4e5fa",
    "nav_text_selected": "#ffffff",
    "log_bg": "rgba(8,20,43,0.84)",
    "log_text": "#c8d3e6",
    "log_border": "rgba(255, 255, 255, 0.12)",
    "placeholder": "#aec4df",
    "splitter": "rgba(255, 255, 255, 0.10)",
    "splitter_hover": "rgba(255, 255, 255, 0.22)",
    "scroll": "rgba(190, 205, 230, 0.25)",
    "scroll_hover": "rgba(190, 205, 230, 0.45)",
    "popup_bg": "#1b3356",
    "popup_border": "rgba(255, 255, 255, 0.14)",
    "tab_bg": "rgba(23, 49, 88, 0.86)",
    "checkbox_bg": "rgba(255, 255, 255, 0.09)",
    "checkbox_border": "rgba(255, 255, 255, 0.28)",
    "toast_bg": "rgba(24, 30, 44, 0.96)",
    "toast_border": "rgba(255, 255, 255, 0.18)",
    "tooltip_bg": "rgba(24, 30, 44, 0.98)",
    "tooltip_border": "rgba(255, 255, 255, 0.14)",
    "solid_base": "#172d50",
    "log_ok": "#7ee2a8",
    "log_bad": "#ff8a8a",
    "log_warn": "#ffbe5c",
    "bad_text": "#ff8a8a",
    "warn_text": "#ffbe5c",
    "ok_text": "#7ee2a8",
    "info_text": "#9ecbff",
    "rail": "rgba(17,39,74,0.81)",
}

_RGBA = re.compile(r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)\s*\)")


def _alpha_int(match) -> str:
    alpha = float(match.group(4))
    value = round(alpha * 255) if alpha <= 1 else int(alpha)
    return f"rgba({match.group(1)}, {match.group(2)}, {match.group(3)}, {value})"


def color(value: str) -> QColor:
    """QColor 不认 rgba() 字符串，这里统一解析。"""
    match = _RGBA.fullmatch(value.strip()) if isinstance(value, str) else None
    if match:
        return QColor(
            int(match.group(1)),
            int(match.group(2)),
            int(match.group(3)),
            int(match.group(4)),
        )
    return QColor(value)


def _normalize(palette: dict) -> dict:
    fixed = {}
    for key, value in palette.items():
        if isinstance(value, str) and value.startswith("rgba("):
            value = _RGBA.sub(_alpha_int, value)
        fixed[key] = value
    return fixed


LIGHT = _normalize(LIGHT)
DARK = _normalize(DARK)

current: dict = dict(LIGHT)


def theme_mode() -> str:
    return current["dark"]


def is_dark() -> bool:
    return current["dark"] == "1"


def _stop(animation) -> None:
    """动画对象可能已被 deleteLater 回收。"""
    try:
        animation.stop()
    except RuntimeError:
        pass


class GlassCard(QFrame):
    def __init__(self, title=None, content=None, parent=None):
        super().__init__(parent)
        self.setObjectName("section")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(10, 8, 10, 8)
        self.body.setSpacing(7)
        if title:
            label = QLabel(title)
            label.setObjectName("cardTitle")
            self.body.addWidget(label)
        if content is not None:
            if isinstance(content, QLayout):
                self.body.addLayout(content)
            else:
                self.body.addWidget(content)


class _PillHandle(QSplitterHandle):
    """可拖动的分隔条：居中的小胶囊，hover 时加深。"""

    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.setCursor(Qt.CursorShape.SplitVCursor)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = self.underMouse()
        radius = 2.5
        width, height = 56, 5
        rect = QRectF(
            (self.width() - width) / 2,
            (self.height() - height) / 2,
            width,
            height,
        )
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.fillPath(
            path, color(current["splitter_hover" if hover else "splitter"])
        )


class GlassSplitter(QSplitter):
    def createHandle(self):
        return _PillHandle(self.orientation(), self)


class AnimatedStack(QStackedWidget):
    """页面切换时淡入，替代瞬间闪切。"""

    def _clear_effect(self, effect):
        if self.graphicsEffect() is effect:
            self.setGraphicsEffect(None)

    def setCurrentIndex(self, index: int):
        if index == self.currentIndex():
            return
        super().setCurrentIndex(index)
        if not ANIMATIONS_ENABLED:
            return
        effect = QGraphicsOpacityEffect(self)
        effect.setOpacity(0.72)
        self.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(210)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.setStartValue(0.72)
        animation.setEndValue(1.0)
        animation.finished.connect(lambda: self._clear_effect(effect))
        animation.finished.connect(animation.deleteLater)
        animation.start()


class GlassNav(QListWidget):
    """侧栏导航：选中块跟随选中项平滑滑动。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("nav")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self._pill = 0.0
        self._hover_row = -1
        self._pill_animation = None
        self.currentRowChanged.connect(self._slide_to)

    def _slide_to(self, row: int):
        if row < 0:
            return
        target = float(row)
        if not ANIMATIONS_ENABLED:
            self._pill = target
            self.viewport().update()
            return
        if self._pill_animation:
            _stop(self._pill_animation)
        animation = QVariantAnimation(self)
        animation.setDuration(155)
        animation.setStartValue(self._pill)
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutQuart)
        animation.valueChanged.connect(self._set_pill)
        animation.finished.connect(animation.deleteLater)
        self._pill_animation = animation
        animation.start()

    def _set_pill(self, value):
        self._pill = float(value)
        self.viewport().update()

    def _row_rect(self, row: int) -> QRectF:
        item = self.item(row)
        if item is None:
            return QRectF()
        return QRectF(self.visualItemRect(item))

    def _pill_rect(self) -> QRectF:
        low = max(0, min(int(self._pill), self.count() - 1))
        high = max(0, min(low + 1, self.count() - 1))
        first, second = self._row_rect(low), self._row_rect(high)
        if first.isNull():
            return QRectF()
        blend = self._pill - low
        return QRectF(
            first.x(),
            first.y() + (second.y() - first.y()) * blend,
            first.width(),
            first.height() + (second.height() - first.height()) * blend,
        )

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if self._hover_row >= 0:
            painter.setBrush(color(current["nav_hover"]))
            painter.drawRoundedRect(
                self._row_rect(self._hover_row).adjusted(1, 1, -1, -1), 12, 12
            )
        painter.setBrush(color(current["nav_fill"]))
        painter.setPen(color(current["edge"]))
        painter.drawRoundedRect(self._pill_rect().adjusted(1, 1, -1, -1), 12, 12)
        painter.end()
        super().paintEvent(event)

    def mouseMoveEvent(self, event):
        row = self.indexAt(event.position().toPoint()).row()
        if row != self._hover_row:
            self._hover_row = row
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover_row = -1
        self.viewport().update()
        super().leaveEvent(event)


def _qss(t: dict, check: str, arrow: str) -> str:
    return f"""
QWidget {{ color: {t["text"]}; }}
QFrame#sidebar, QFrame#logBox, QFrame#section, QFrame#surface {{
    background: {t["panel"]}; border: 1px solid {t["edge"]}; border-radius: 16px;
}}
QFrame#sidebar, QFrame#logBox {{ background: {t["rail"]}; }}
QFrame#surface QFrame#section {{ background: transparent; border: none; }}
QLabel#brand, QLabel#wordmark {{ font-family: "Baskerville", "Georgia", "Liberation Serif", "DejaVu Serif"; font-weight: 400; }}
QLabel#brand {{ font-size: 21px; letter-spacing: 1px; }}
QLabel#wordmark {{ font-size: 34px; letter-spacing: 6px; }}
QLabel#connection {{ font-size: 16px; letter-spacing: 2px; }}
QWidget#home QLabel#pageSubtitle {{ color: {t["text"]}; }}
QHeaderView::section {{ background: {t["rail"]}; color: {t["muted"]}; padding: 6px; border: none; }}
QTableWidget::item:selected {{ background: {t["list_selected"]}; color: {t["list_selected_text"]}; }}
QPushButton:focus, QListWidget:focus, QTableWidget:focus {{ border-color: {ACCENT}; }}
QMainWindow {{ background: {t["window"]}; }}
QDialog, QMessageBox {{ background: {t["window"]}; }}
#glassRoot, #page, QStackedWidget, QStackedWidget > QWidget, QSplitter {{ background: transparent; }}
QScrollArea, QScrollArea > QWidget > QWidget, QScrollArea > QWidget {{ background: transparent; border: none; }}
QLabel#pageTitle {{ font-size: 22px; font-weight: 500; letter-spacing: 1px; }}
QLabel#pageSubtitle {{ color: {t["muted"]}; }}
QLabel#cardTitle {{ color: {t["text"]}; font-size: 14px; font-weight: 500; letter-spacing: 1px; }}
QLabel#deviceChip {{ color: {t["muted"]}; font-size: 11px; }}

QPushButton {{
    background: {t["button_bg"]};
    border: 1px solid {t["button_border"]};
    border-radius: 10px;
    padding: 5px 10px;
    color: {t["text"]};
}}
QPushButton:hover {{ background: {t["button_hover"]}; }}
QPushButton:pressed, QPushButton:checked {{ background: {t["button_pressed"]}; }}
QPushButton:disabled {{ color: {t["button_disabled_text"]}; background: {t["button_disabled_bg"]};
                        border-color: {t["button_border"]}; }}
QPushButton[accent="true"] {{ background: {ACCENT}; color: white; border: 1px solid rgba(255, 255, 255, 0.55); }}
QPushButton[accent="true"]:hover {{ background: #294e80; }}
QPushButton[accent="true"]:pressed {{ background: #163860; }}
QPushButton[accent="true"]:disabled {{ background: {t["button_pressed"]}; color: {t["muted"]}; }}
QPushButton[flat="true"] {{ background: transparent; border: 1px solid transparent; padding: 3px 7px; color: {t["muted"]}; }}
QPushButton[flat="true"]:hover {{ color: {t["text"]}; background: {t["list_hover"]}; }}

QLineEdit, QComboBox, QSpinBox, QAbstractSpinBox {{
    background: {t["input_bg"]};
    border: 1px solid {t["input_border"]};
    border-radius: 10px;
    padding: 5px 22px 5px 9px;
    selection-background-color: {ACCENT};
    selection-color: white;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1px solid {t["focus"]};
                                                    background: {t["input_focus_bg"]}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {t["button_disabled_text"]};
                                                             background: {t["input_disabled_bg"]}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{
    background: {t["popup_bg"]};
    border: 1px solid {t["popup_border"]};
    border-radius: 9px;
    padding: 4px;
    selection-background-color: {t["list_selected"]};
    selection-color: {t["text"]};
    outline: 0;
}}

QListWidget, QTreeWidget, QTableWidget {{
    background: {t["list_bg"]};
    border: 1px solid {t["list_border"]};
    border-radius: 12px;
    padding: 4px;
    outline: 0;
}}
QListWidget::item, QTreeWidget::item {{ padding: 4px 8px; border-radius: 3px; }}
QListWidget::item:hover, QTreeWidget::item:hover {{ background: {t["list_hover"]}; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: {t["list_selected"]};
                                                          color: {t["list_selected_text"]}; }}
QTableWidget::indicator, QListWidget::indicator {{ width: 16px; height: 16px; border-radius: 3px;
                          border: 1px solid {t["checkbox_border"]}; background: {t["checkbox_bg"]}; }}
QListWidget::indicator:hover {{ border-color: {t["focus"]}; }}
QTableWidget::indicator:checked, QListWidget::indicator:checked {{ background: {ACCENT}; border: 1px solid {ACCENT};
                                  image: url("{check}"); }}

QListWidget#nav {{ background: transparent; border: none; padding: 2px; }}
QListWidget#nav::item {{ padding: 0px 8px; border-radius: 0px; margin: 0; font-weight: 500;
                         color: {t["nav_text"]}; background: transparent; }}
QListWidget#nav::item:hover {{ background: transparent; }}
QListWidget#nav::item:selected {{ background: transparent; color: {t["nav_text_selected"]}; font-weight: 600; }}
QPushButton:focus, QPushButton[flat="true"]:focus, QPushButton[accent="true"]:focus,
QListWidget:focus, QTableWidget:focus {{ border-color: {t["focus"]}; }}

QPlainTextEdit#log {{
    background: {t["log_bg"]};
    color: {t["log_text"]};
    border: 1px solid {t["log_border"]};
    border-radius: 10px;
    padding: 8px;
    selection-background-color: #426498;
    selection-color: white;
}}

QTabWidget::pane {{ border: none; background: transparent; }}
QTabBar::tab {{ background: {t["tab_bg"]}; border: 1px solid {t["button_border"]};
                padding: 6px 12px; border-radius: 11px; margin-right: 6px; color: {t["text"]}; }}
QTabBar::tab:hover {{ background: {t["popup_bg"]}; }}
QTabBar::tab:selected {{ background: {ACCENT}; color: white; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 17px; height: 17px; border-radius: 3px;
                        border: 1px solid {t["checkbox_border"]}; background: {t["checkbox_bg"]}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border: 1px solid {ACCENT}; image: url("{check}"); }}
QCheckBox::indicator:disabled {{ background: {t["input_disabled_bg"]}; }}

QScrollBar:vertical {{ background: transparent; width: 9px; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: {t["scroll"]}; border-radius: 3px; min-height: 26px; }}
QScrollBar::handle:vertical:hover {{ background: {t["scroll_hover"]}; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 2px 4px; }}
QScrollBar::handle:horizontal {{ background: {t["scroll"]}; border-radius: 3px; min-width: 26px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}

QProgressBar {{
    background: {t["list_bg"]};
    border: 1px solid {t["list_border"]};
    border-radius: 3px;
    height: 18px;
    text-align: center;
    color: {t["muted"]};
    font-size: 11px;
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; margin: 1px; }}

QStatusBar {{ background: transparent; color: {t["muted"]}; }}
QToolTip {{ background: {t["tooltip_bg"]}; color: {t["text"]}; border: 1px solid {t["tooltip_border"]};
            border-radius: 3px; padding: 6px 8px; }}

QLabel#toast {{
    background: {t["toast_bg"]};
    color: {t["text"]};
    border: 1px solid {t["toast_border"]};
    border-radius: 3px;
    padding: 10px 16px;
    font-size: 13px;
}}
QLabel#toast[level="ok"] {{ border-color: {t["log_ok"]}; }}
QLabel#toast[level="bad"] {{ border-color: {t["log_bad"]}; }}
QLabel#toast[level="warn"] {{ border-color: {t["log_warn"]}; }}
QLabel#logHeader {{ color: {t["text"]}; font-size: 12px; letter-spacing: 1px; }}

QComboBox::down-arrow {{ image: url("{arrow}"); width: 14px; height: 14px; }}
"""


def _write_assets(t: dict) -> tuple[str, str]:
    """生成复选框对勾和下拉箭头，QSS 只能引用图片。"""
    from ..core import tools

    folder = tools.data_dir() / "theme"
    folder.mkdir(parents=True, exist_ok=True)
    check_path = folder / "check.png"
    arrow_path = folder / f"chevron-{'dark' if t['dark'] == '1' else 'light'}.png"

    if not check_path.exists():
        image = QImage(18, 18, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(
            QPen(
                QColor(255, 255, 255),
                2.2,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
            )
        )
        painter.drawPolyline([QPointF(4, 9.5), QPointF(7.6, 13), QPointF(14, 5.5)])
        painter.end()
        image.save(str(check_path))

    image = QImage(14, 14, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(
        QPen(color(t["muted"]), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    )
    painter.drawPolyline([QPointF(3, 5.5), QPointF(7, 9.5), QPointF(11, 5.5)])
    painter.end()
    image.save(str(arrow_path))
    return check_path.as_posix(), arrow_path.as_posix()


_probe_cache: tuple[float, bool | None] | None = None


def _run(args: list[str], timeout: float = 2.0) -> str:
    try:
        proc = subprocess.run(
            args, check=False, capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout.strip()


def _portal_dark() -> bool | None:
    """XDG portal 的 color-scheme：0 跟随、1 深色、2 浅色。"""
    out = _run(
        [
            "gdbus",
            "call",
            "--session",
            "--dest",
            "org.freedesktop.portal.Desktop",
            "--object-path",
            "/org/freedesktop/portal/desktop",
            "--method",
            "org.freedesktop.portal.Settings.Read",
            "org.freedesktop.appearance",
            "color-scheme",
        ]
    )
    match = re.search(r"uint32\s+(\d+)", out)
    if not match:
        return None
    return {"1": True, "2": False}.get(match.group(1))


def _linux_system_dark() -> bool | None:
    """niri / sway 这类没有 Qt platform theme 的环境靠这些兜底。"""
    portal = _portal_dark()
    if portal is not None:
        return portal

    if shutil.which("gsettings"):
        scheme = _run(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"]
        )
        if "prefer-dark" in scheme:
            return True
        if "prefer-light" in scheme:
            return False
        gtk_theme = _run(
            ["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"]
        )
        if "dark" in gtk_theme.lower():
            return True

    if "dark" in os.environ.get("GTK_THEME", "").lower():
        return True
    return None


def _windows_system_dark() -> bool | None:
    """Windows 10/11：AppsUseLightTheme=0 表示深色。"""
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
    except OSError:
        return None
    return not value


def system_dark() -> bool | None:
    """系统是否深色，带 10 秒缓存，避免轮询频繁起子进程。"""
    global _probe_cache
    now = time.monotonic()
    if _probe_cache and now - _probe_cache[0] < 10:
        return _probe_cache[1]
    if os.name == "nt":
        value = _windows_system_dark()
    elif sys.platform.startswith("linux"):
        value = _linux_system_dark()
    else:
        value = None
    _probe_cache = (now, value)
    return value


def resolve_dark(app, mode: str) -> bool:
    if mode == "dark":
        return True
    if mode == "light":
        return False
    scheme = app.styleHints().colorScheme()
    if scheme == Qt.ColorScheme.Dark:
        return True
    if scheme == Qt.ColorScheme.Light:
        return False
    detected = system_dark()
    return bool(detected)


def apply_theme(app, mode: str = "auto") -> bool:
    """切换主题；返回是否深色。mode: auto / light / dark。"""
    dark = resolve_dark(app, mode)
    current.clear()
    current.update(DARK if dark else LIGHT)

    check, arrow = _write_assets(current)
    if sys.platform not in ("win32", "darwin"):
        app.setStyle("Fusion")
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Window, color(current["window"]))
    palette.setColor(QPalette.ColorRole.WindowText, color(current["text"]))
    palette.setColor(QPalette.ColorRole.Base, color(current["solid_base"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, color(current["window"]))
    palette.setColor(QPalette.ColorRole.Text, color(current["text"]))
    palette.setColor(QPalette.ColorRole.Button, color(current["window"]))
    palette.setColor(QPalette.ColorRole.ButtonText, color(current["text"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, color(current["placeholder"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, color(current["tooltip_bg"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, color(current["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.Link, QColor(current["focus"]))
    palette.setColor(QPalette.ColorRole.LinkVisited, QColor(current["focus"]))
    app.setPalette(palette)
    app.setStyleSheet(_qss(current, check, arrow))

    for window in app.topLevelWidgets():
        window.update()
    return dark
