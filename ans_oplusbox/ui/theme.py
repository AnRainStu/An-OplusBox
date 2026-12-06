"""液态玻璃主题：配色令牌、深色模式、动画与全局 QSS。"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import time

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QLabel,
    QLayout,
    QListWidget,
    QProgressBar,
    QPushButton,
    QSplitter,
    QSplitterHandle,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

ANIMATIONS_ENABLED = os.environ.get("AN_OPLUSBOX_NO_ANIMATION", "").lower() not in {
    "1",
    "true",
    "yes",
}

ACCENT = "#0a84ff"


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
    "bg0": "#edf2fc",
    "bg1": "#e8eefa",
    "bg2": "#f5eefb",
    "window": "#eef2fa",
    "text": "#15171c",
    "muted": "#616b7d",
    "blobs": (
        (110, 168, 255, 120),
        (190, 150, 255, 115),
        (255, 150, 200, 95),
        (110, 220, 205, 95),
    ),
    "card_top": "rgba(255, 255, 255, 205)",
    "card_bottom": "rgba(255, 255, 255, 145)",
    "card_border": "rgba(255, 255, 255, 210)",
    "card_highlight": "rgba(255, 255, 255, 120)",
    "shadow": (28, 44, 82, 55),
    "button_bg": "rgba(255, 255, 255, 0.62)",
    "button_border": "rgba(255, 255, 255, 0.92)",
    "button_hover": "rgba(255, 255, 255, 0.92)",
    "button_pressed": "rgba(222, 233, 250, 0.96)",
    "button_disabled_bg": "rgba(255, 255, 255, 0.28)",
    "button_disabled_text": "rgba(70, 80, 95, 0.42)",
    "glow": (255, 255, 255, 26),
    "input_bg": "rgba(255, 255, 255, 0.72)",
    "input_border": "rgba(255, 255, 255, 0.95)",
    "input_focus_bg": "rgba(255, 255, 255, 0.9)",
    "input_disabled_bg": "rgba(255, 255, 255, 0.35)",
    "list_bg": "rgba(255, 255, 255, 0.44)",
    "list_border": "rgba(255, 255, 255, 0.8)",
    "list_hover": "rgba(255, 255, 255, 0.55)",
    "list_selected": "rgba(10, 132, 255, 0.15)",
    "list_selected_text": "#0b57c2",
    "nav_pill_top": "rgba(255, 255, 255, 236)",
    "nav_pill_bottom": "rgba(255, 255, 255, 214)",
    "nav_pill_border": "rgba(255, 255, 255, 240)",
    "nav_hover": "rgba(255, 255, 255, 90)",
    "nav_text": "#15171c",
    "nav_text_selected": "#15171c",
    "log_bg": "rgba(20, 25, 35, 0.78)",
    "log_text": "#dbe2ee",
    "log_border": "rgba(255, 255, 255, 0.35)",
    "placeholder": "#96a2b6",
    "splitter": "rgba(90, 105, 130, 0.16)",
    "splitter_hover": "rgba(90, 105, 130, 0.34)",
    "scroll": "rgba(90, 105, 130, 0.35)",
    "scroll_hover": "rgba(90, 105, 130, 0.55)",
    "popup_bg": "rgba(252, 253, 255, 0.98)",
    "popup_border": "#d6ddec",
    "tab_bg": "rgba(255, 255, 255, 0.5)",
    "tab_selected": "rgba(255, 255, 255, 0.95)",
    "checkbox_bg": "rgba(255, 255, 255, 0.8)",
    "checkbox_border": "rgba(120, 135, 160, 0.55)",
    "toast_bg": "rgba(255, 255, 255, 0.96)",
    "toast_border": "rgba(120, 140, 170, 0.35)",
    "tooltip_bg": "rgba(255, 255, 255, 0.98)",
    "tooltip_border": "#d6ddec",
    "solid_base": "#ffffff",
    "log_ok": "#2e9e63",
    "log_bad": "#d94a4a",
    "log_warn": "#b07a12",
    "bad_text": "#c62828",
    "warn_text": "#a86400",
    "ok_text": "#1c7d3f",
    "info_text": "#0b57c2",
}

DARK = {
    "dark": "1",
    "bg0": "#0b0f1a",
    "bg1": "#0e1524",
    "bg2": "#171227",
    "window": "#0d1220",
    "text": "#e8edf7",
    "muted": "#9aa7bd",
    "blobs": (
        (58, 110, 220, 95),
        (120, 80, 210, 90),
        (200, 70, 150, 70),
        (40, 160, 150, 70),
    ),
    "card_top": "rgba(255, 255, 255, 0.10)",
    "card_bottom": "rgba(255, 255, 255, 0.05)",
    "card_border": "rgba(255, 255, 255, 0.16)",
    "card_highlight": "rgba(255, 255, 255, 0.06)",
    "shadow": (0, 0, 0, 120),
    "button_bg": "rgba(255, 255, 255, 0.08)",
    "button_border": "rgba(255, 255, 255, 0.14)",
    "button_hover": "rgba(255, 255, 255, 0.16)",
    "button_pressed": "rgba(255, 255, 255, 0.22)",
    "button_disabled_bg": "rgba(255, 255, 255, 0.04)",
    "button_disabled_text": "rgba(220, 230, 245, 0.32)",
    "glow": (255, 255, 255, 22),
    "input_bg": "rgba(255, 255, 255, 0.07)",
    "input_border": "rgba(255, 255, 255, 0.16)",
    "input_focus_bg": "rgba(255, 255, 255, 0.12)",
    "input_disabled_bg": "rgba(255, 255, 255, 0.03)",
    "list_bg": "rgba(255, 255, 255, 0.05)",
    "list_border": "rgba(255, 255, 255, 0.12)",
    "list_hover": "rgba(255, 255, 255, 0.09)",
    "list_selected": "rgba(10, 132, 255, 0.28)",
    "list_selected_text": "#cfe4ff",
    "nav_pill_top": "rgba(255, 255, 255, 0.15)",
    "nav_pill_bottom": "rgba(255, 255, 255, 0.09)",
    "nav_pill_border": "rgba(255, 255, 255, 0.18)",
    "nav_hover": "rgba(255, 255, 255, 0.07)",
    "nav_text": "#c3cddf",
    "nav_text_selected": "#ffffff",
    "log_bg": "rgba(4, 7, 14, 0.72)",
    "log_text": "#c8d3e6",
    "log_border": "rgba(255, 255, 255, 0.12)",
    "placeholder": "#7f8aa0",
    "splitter": "rgba(255, 255, 255, 0.10)",
    "splitter_hover": "rgba(255, 255, 255, 0.22)",
    "scroll": "rgba(190, 205, 230, 0.25)",
    "scroll_hover": "rgba(190, 205, 230, 0.45)",
    "popup_bg": "rgba(24, 30, 44, 0.98)",
    "popup_border": "rgba(255, 255, 255, 0.14)",
    "tab_bg": "rgba(255, 255, 255, 0.06)",
    "tab_selected": "rgba(255, 255, 255, 0.16)",
    "checkbox_bg": "rgba(255, 255, 255, 0.09)",
    "checkbox_border": "rgba(255, 255, 255, 0.28)",
    "toast_bg": "rgba(24, 30, 44, 0.96)",
    "toast_border": "rgba(255, 255, 255, 0.18)",
    "tooltip_bg": "rgba(24, 30, 44, 0.98)",
    "tooltip_border": "rgba(255, 255, 255, 0.14)",
    "solid_base": "#131a29",
    "log_ok": "#7ee2a8",
    "log_bad": "#ff8a8a",
    "log_warn": "#ffbe5c",
    "bad_text": "#ff8a8a",
    "warn_text": "#ffbe5c",
    "ok_text": "#7ee2a8",
    "info_text": "#9ecbff",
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


class GlassRoot(QWidget):
    """窗口根：柔和、缓慢漂移的彩色光斑背景。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("glassRoot")
        self._phase = 0.0
        self._motion_timer = QTimer(self)
        self._motion_timer.setInterval(50)
        self._motion_timer.timeout.connect(self._advance)
        if ANIMATIONS_ENABLED:
            self._motion_timer.start()

    def _advance(self):
        if self.window() and self.window().isMinimized():
            return
        self._phase = (self._phase + 0.018) % math.tau
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if ANIMATIONS_ENABLED:
            self._motion_timer.start()

    def hideEvent(self, event):
        self._motion_timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        base = QLinearGradient(rect.topLeft(), rect.bottomRight())
        base.setColorAt(0.0, color(current["bg0"]))
        base.setColorAt(0.55, color(current["bg1"]))
        base.setColorAt(1.0, color(current["bg2"]))
        painter.fillRect(rect, base)

        phase = self._phase
        centers = [
            (
                0.12 + math.sin(phase * 0.83) * 0.018,
                0.08 + math.cos(phase * 0.71) * 0.024,
            ),
            (
                0.92 + math.cos(phase * 0.57) * 0.022,
                0.12 + math.sin(phase * 0.69) * 0.020,
            ),
            (
                0.75 + math.sin(phase * 0.46) * 0.025,
                0.92 + math.cos(phase * 0.61) * 0.018,
            ),
            (
                0.08 + math.cos(phase * 0.74) * 0.020,
                0.95 + math.sin(phase * 0.52) * 0.022,
            ),
        ]
        size = max(rect.width(), rect.height())
        for (fx, fy), blob in zip(centers, current["blobs"]):
            r, g, b, alpha = blob
            radius = size * 0.34
            center = QPointF(rect.width() * fx, rect.height() * fy)
            grad = QRadialGradient(center, radius)
            grad.setColorAt(0.0, QColor(r, g, b, alpha))
            grad.setColorAt(1.0, QColor(r, g, b, 0))
            painter.setBrush(grad)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(center, radius, radius)


class GlassCard(QFrame):
    """半透明玻璃卡片：渐变填充、白色高光边、投影与悬浮高光。"""

    def __init__(
        self,
        title: str | None = None,
        content=None,
        parent=None,
        interactive: bool = True,
        shadow: bool = True,
    ):
        super().__init__(parent)
        self.setObjectName("glassCard")
        self._interactive = interactive
        self._shadow = None
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(14, 11, 14, 13)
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

        self._hover_level = 0.0
        self._filtered = set()
        self._hover_animation = None
        if shadow:
            self._shadow = QGraphicsDropShadowEffect(self)
            self._shadow.setBlurRadius(32)
            self._shadow.setOffset(0, 10)
            self._shadow.setColor(QColor(*current["shadow"]))
            self.setGraphicsEffect(self._shadow)
        if interactive:
            self._install_hover_filters()

    def _install_hover_filters(self):
        for widget in [self, *self.findChildren(QWidget)]:
            if widget not in self._filtered:
                widget.installEventFilter(self)
                self._filtered.add(widget)

    def showEvent(self, event):
        super().showEvent(event)
        self._install_hover_filters()

    def _set_hover_level(self, value):
        # 只改填充亮度：动画投影会让整块卡片看起来在“抖”
        self._hover_level = float(value)
        self.update()

    def _animate_hover(self, target: float):
        if not self._interactive:
            return
        if not ANIMATIONS_ENABLED:
            self._set_hover_level(target)
            return
        if abs(self._hover_level - target) < 0.01:
            return
        if self._hover_animation:
            _stop(self._hover_animation)
        animation = QVariantAnimation(self)
        animation.setDuration(190)
        animation.setStartValue(self._hover_level)
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(self._set_hover_level)
        animation.finished.connect(animation.deleteLater)
        self._hover_animation = animation
        animation.start()

    def _sync_hover(self):
        cursor = self.mapFromGlobal(QCursor.pos())
        self._animate_hover(1.0 if self.rect().contains(cursor) else 0.0)

    def eventFilter(self, watched, event):
        if not self._interactive:
            return super().eventFilter(watched, event)
        if event.type() == QEvent.Type.Enter:
            self._animate_hover(1.0)
        elif event.type() == QEvent.Type.Leave:
            QTimer.singleShot(0, self._sync_hover)
        return super().eventFilter(watched, event)

    def enterEvent(self, event):
        if self._interactive:
            self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._interactive:
            QTimer.singleShot(0, self._sync_hover)
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 18, 18)

        hover = self._hover_level
        top = color(current["card_top"])
        bottom = color(current["card_bottom"])
        top.setAlpha(min(255, top.alpha() + int(14 * hover)))
        bottom.setAlpha(min(255, bottom.alpha() + int(18 * hover)))
        fill = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        fill.setColorAt(0.0, top)
        fill.setColorAt(1.0, bottom)
        painter.fillPath(path, fill)

        sheen = QLinearGradient(
            rect.topLeft(), QPointF(rect.right(), rect.top() + rect.height() * 0.45)
        )
        sheen.setColorAt(0.0, color(current["card_highlight"]))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillPath(path, sheen)

        painter.setPen(QPen(color(current["card_border"]), 1.2))
        painter.drawPath(path)


class AnimatedButton(QPushButton):
    """按钮 hover 时叠一层柔光，过渡不生硬。"""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self._glow = 0.0
        self._animation = None

    def _animate_glow(self, target: float):
        if not ANIMATIONS_ENABLED:
            self._glow = target
            self.update()
            return
        if abs(self._glow - target) < 0.01:
            return
        animation = QVariantAnimation(self)
        animation.setDuration(160)
        animation.setStartValue(self._glow)
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(self._set_glow)
        animation.finished.connect(animation.deleteLater)
        if self._animation:
            _stop(self._animation)
        self._animation = animation
        animation.start()

    def _set_glow(self, value):
        self._glow = float(value)
        self.update()

    def enterEvent(self, event):
        self._animate_glow(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._animate_glow(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._glow <= 0.01:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 9, 9)
        r, g, b, alpha = current["glow"]
        painter.fillPath(path, QColor(r, g, b, int(alpha * self._glow)))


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
    """侧栏导航：白色滑块跟随选中项平滑滑动。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("nav")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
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
        animation.setDuration(290)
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

        hover_rect = (
            self._row_rect(self._hover_row) if self._hover_row >= 0 else QRectF()
        )
        if not hover_rect.isNull() and self._hover_row != round(self._pill):
            path = QPainterPath()
            path.addRoundedRect(hover_rect.adjusted(0, 1, 0, -1), 10, 10)
            painter.fillPath(path, color(current["nav_hover"]))

        pill = self._pill_rect()
        if not pill.isNull():
            adjusted = pill.adjusted(0, 1, 0, -1)
            path = QPainterPath()
            path.addRoundedRect(adjusted, 10, 10)
            gradient = QLinearGradient(adjusted.topLeft(), adjusted.bottomLeft())
            gradient.setColorAt(0.0, color(current["nav_pill_top"]))
            gradient.setColorAt(1.0, color(current["nav_pill_bottom"]))
            painter.fillPath(path, gradient)
            painter.setPen(QPen(color(current["nav_pill_border"]), 1.0))
            painter.drawPath(path)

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
* {{
    font-family: "SF Pro Text", "SF Pro Display", "PingFang SC", "Noto Sans CJK SC",
                 "Noto Sans SC", "Source Han Sans SC", "Microsoft YaHei", sans-serif;
}}
QWidget {{ color: {t["text"]}; font-size: 13px; }}
QMainWindow {{ background: {t["window"]}; }}
QDialog, QMessageBox {{ background: {t["window"]}; }}
#glassRoot, #page, QStackedWidget, QStackedWidget > QWidget, QSplitter {{ background: transparent; }}
QScrollArea, QScrollArea > QWidget > QWidget, QScrollArea > QWidget {{ background: transparent; border: none; }}
QLabel#pageTitle {{ font-size: 25px; font-weight: 600; letter-spacing: -0.3px; }}
QLabel#pageSubtitle {{ color: {t["muted"]}; }}
QLabel#cardTitle {{ color: {t["muted"]}; font-size: 12px; font-weight: 600; }}
QLabel#deviceChip {{ color: {t["muted"]}; font-size: 11px; }}

QPushButton {{
    background: {t["button_bg"]};
    border: 1px solid {t["button_border"]};
    border-radius: 10px;
    padding: 7px 14px;
    color: {t["text"]};
}}
QPushButton:hover {{ background: {t["button_hover"]}; }}
QPushButton:pressed {{ background: {t["button_pressed"]}; }}
QPushButton:disabled {{ color: {t["button_disabled_text"]}; background: {t["button_disabled_bg"]};
                        border-color: {t["button_border"]}; }}
QPushButton[accent="true"] {{ background: {ACCENT}; color: white; border: 1px solid rgba(255, 255, 255, 0.55); }}
QPushButton[accent="true"]:hover {{ background: #2f96ff; }}
QPushButton[accent="true"]:pressed {{ background: #0670d8; }}
QPushButton[accent="true"]:disabled {{ background: rgba(10, 132, 255, 0.35); color: rgba(255, 255, 255, 0.7); }}
QPushButton[flat="true"] {{ background: transparent; border: none; padding: 4px 8px; color: {t["muted"]}; }}
QPushButton[flat="true"]:hover {{ color: {t["text"]}; background: {t["list_hover"]}; }}

QLineEdit, QComboBox, QSpinBox, QAbstractSpinBox {{
    background: {t["input_bg"]};
    border: 1px solid {t["input_border"]};
    border-radius: 9px;
    padding: 6px 10px;
    selection-background-color: {ACCENT};
    selection-color: white;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1px solid rgba(10, 132, 255, 0.65);
                                                    background: {t["input_focus_bg"]}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {t["button_disabled_text"]};
                                                             background: {t["input_disabled_bg"]}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{
    background: {t["popup_bg"]};
    border: 1px solid {t["popup_border"]};
    border-radius: 10px;
    padding: 4px;
    selection-background-color: {t["list_selected"]};
    selection-color: {t["text"]};
    outline: 0;
}}

QListWidget, QTreeWidget, QTableWidget {{
    background: {t["list_bg"]};
    border: 1px solid {t["list_border"]};
    border-radius: 12px;
    padding: 6px;
    outline: 0;
}}
QListWidget::item, QTreeWidget::item {{ padding: 7px 10px; border-radius: 8px; }}
QListWidget::item:hover, QTreeWidget::item:hover {{ background: {t["list_hover"]}; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: {t["list_selected"]};
                                                          color: {t["list_selected_text"]}; }}
QListWidget::indicator {{ width: 16px; height: 16px; border-radius: 5px;
                          border: 1px solid {t["checkbox_border"]}; background: {t["checkbox_bg"]}; }}
QListWidget::indicator:hover {{ border-color: rgba(10, 132, 255, 0.6); }}
QListWidget::indicator:checked {{ background: {ACCENT}; border: 1px solid {ACCENT};
                                  image: url("{check}"); }}

QListWidget#nav {{ background: transparent; border: none; padding: 2px; }}
QListWidget#nav::item {{ padding: 9px 12px; border-radius: 10px; margin: 2px 3px; font-weight: 500;
                         color: {t["nav_text"]}; background: transparent; }}
QListWidget#nav::item:hover {{ background: transparent; }}
QListWidget#nav::item:selected {{ background: transparent; color: {t["nav_text_selected"]}; font-weight: 600; }}

QPlainTextEdit#log {{
    background: {t["log_bg"]};
    color: {t["log_text"]};
    border: 1px solid {t["log_border"]};
    border-radius: 12px;
    padding: 8px;
    selection-background-color: rgba(10, 132, 255, 0.55);
}}

QTabWidget::pane {{ border: none; background: transparent; }}
QTabBar::tab {{ background: {t["tab_bg"]}; border: 1px solid {t["button_border"]};
                padding: 6px 18px; border-radius: 9px; margin-right: 6px; color: {t["muted"]}; }}
QTabBar::tab:selected {{ background: {t["tab_selected"]}; color: {t["text"]}; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 17px; height: 17px; border-radius: 5px;
                        border: 1px solid {t["checkbox_border"]}; background: {t["checkbox_bg"]}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border: 1px solid {ACCENT}; image: url("{check}"); }}
QCheckBox::indicator:disabled {{ background: {t["input_disabled_bg"]}; }}

QScrollBar:vertical {{ background: transparent; width: 9px; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: {t["scroll"]}; border-radius: 4px; min-height: 26px; }}
QScrollBar::handle:vertical:hover {{ background: {t["scroll_hover"]}; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 2px 4px; }}
QScrollBar::handle:horizontal {{ background: {t["scroll"]}; border-radius: 4px; min-width: 26px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}

QProgressBar {{
    background: {t["list_bg"]};
    border: 1px solid {t["list_border"]};
    border-radius: 8px;
    height: 18px;
    text-align: center;
    color: {t["muted"]};
    font-size: 11px;
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 7px; margin: 1px; }}

QStatusBar {{ background: transparent; color: {t["muted"]}; }}
QToolTip {{ background: {t["tooltip_bg"]}; color: {t["text"]}; border: 1px solid {t["tooltip_border"]};
            border-radius: 8px; padding: 6px 8px; }}

QLabel#toast {{
    background: {t["toast_bg"]};
    color: {t["text"]};
    border: 1px solid {t["toast_border"]};
    border-radius: 12px;
    padding: 10px 16px;
    font-size: 13px;
}}
QLabel#toast[level="ok"] {{ border-color: {t["log_ok"]}; }}
QLabel#toast[level="bad"] {{ border-color: {t["log_bad"]}; }}
QLabel#toast[level="warn"] {{ border-color: {t["log_warn"]}; }}
QLabel#logHeader {{ color: {t["muted"]}; font-size: 11px; }}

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
    elif os.name == "posix":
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
    palette.setColor(QPalette.ColorRole.Link, QColor(ACCENT))
    palette.setColor(QPalette.ColorRole.LinkVisited, QColor(ACCENT))
    app.setPalette(palette)
    app.setStyleSheet(_qss(current, check, arrow))

    for widget in app.allWidgets():
        widget.update()
    return dark
