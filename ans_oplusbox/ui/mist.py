"""离线绘制雨窗背景。静态纹理只在切换明暗主题时重建。"""

from random import Random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QRadialGradient
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from .theme import is_dark

_WING = """
<path fill="url(#wing)" d="M1 2C14 -4 38 -5 47 9Q51 17 42 20Q46 28 37 29Q37 37 28 34Q23 42 16 33Q7 33 1 2Z"/>
<path fill="url(#wing)" d="M1 8C0 -18 20 -54 59 -61C66 -62 62 -53 59 -48C56 -40 59 -31 52 -23Q54 -14 47 -10Q46 -3 39 -2Q28 6 1 8Z"/>
<g fill="none" stroke="#d6ebff" stroke-width=".6" opacity=".65">
<path d="M2 6Q15 -29 56 -56M2 6Q25 -18 50 -22M2 6Q24 -6 45 -9M2 6Q25 4 39 -1M2 6Q31 -1 44 11M2 6Q30 13 39 26M2 6L27 32M2 6L17 32"/>
<path d="M8 -18Q24 -36 33 -33L27 -14L23 -6M33 -33L54 -37M23 9Q24 19 17 19"/>
</g>
<g fill="#e6f5ff" opacity=".78">
<ellipse cx="51" cy="-45" rx="3" ry="1.4" transform="rotate(-35 51 -45)"/>
<circle cx="49" cy="-33" r="1.7"/><circle cx="45" cy="-25" r="1.5"/>
<circle cx="40" cy="-16" r="1.3"/><circle cx="36" cy="-8" r="1"/>
<circle cx="39" cy="11" r="1.7"/><circle cx="34" cy="21" r="1.6"/>
<circle cx="26" cy="26" r="1.4"/><circle cx="18" cy="28" r="1"/>
</g>"""


def _butterfly(dark):
    inner, edge = ("#d6f1ff", "#426da5") if dark else ("#a9d8ef", "#234c80")
    return QSvgRenderer(
        f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="-65 -65 130 110">
        <defs><radialGradient id="wing" cx="10%" cy="60%" r="86%">
        <stop stop-color="{edge}"/><stop offset=".47" stop-color="{inner}"/>
        <stop offset=".84" stop-color="{edge}"/></radialGradient></defs>
        {_WING}<g transform="scale(-1 1)">{_WING}</g>
        <ellipse cx="0" cy="6" rx="2.3" ry="17" fill="{edge}"/>
        <path d="M0 -9Q2 -21 12 -28M0 -9Q-2 -21 -12 -28" fill="none" stroke="{edge}"/>
    </svg>""".encode()
    )


def _rain_window(dark):
    sky = QPixmap(1800, 1150)
    sky.fill(QColor("#102348" if dark else "#91aac9"))
    rng = Random(29)
    with QPainter(sky) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)

        def haze(x, y, radius, tint, opacity):
            glow = QRadialGradient(x, y, radius)
            c = QColor(tint)
            c.setAlpha(opacity)
            glow.setColorAt(0, c)
            c.setAlpha(0)
            glow.setColorAt(1, c)
            p.setBrush(glow)
            p.drawEllipse(QPointF(x, y), radius, radius)

        haze(740, 200, 1300, "#396097" if dark else "#f9fcff", 255)
        haze(1380, 230, 580, "#92c9fb" if dark else "#f6fdff", 235)
        haze(140, 860, 750, "#284571" if dark else "#b0c1e2", 220)
        for _ in range(130):
            haze(
                rng.randrange(1800),
                rng.randrange(1150),
                rng.randrange(70, 360),
                rng.choice(("#8ccaff", "#535d9b", "#ffffff")),
                rng.randint(4, 32),
            )
        for _ in range(200):
            x, y = rng.randrange(1800), rng.randrange(1150)
            if x > 1020 or y > 470 or x < 340:
                haze(x, y, rng.randrange(3, 52), "#eefaff", rng.randint(20, 108))

        haze(585, 412, 530, "#102449" if dark else "#f4faff", 186)
        wing = _butterfly(dark)
        for x, y, size, angle, alpha in (
            (1630, 165, 103, 19, 0.38),
            (1070, 206, 78, -34, 0.48),
            (1140, 487, 143, 14, 0.44),
            (1380, 333, 334, -17, 0.92),
            (160, 895, 286, 23, 0.28),
            (1620, 915, 215, -31, 0.26),
        ):
            p.save()
            p.translate(x, y)
            p.rotate(angle)
            p.setOpacity(alpha)
            wing.render(p, QRectF(-size / 2, -size * 0.42, size, size * 0.84))
            p.restore()

        for _ in range(2600):
            x, y = rng.randrange(1800), rng.randrange(1150)
            if 340 < x < 970 and y < 510:
                continue
            r = 0.5 + rng.random() ** 5 * 4
            p.setBrush(QColor(21, 52, 92, 43))
            p.drawEllipse(QPointF(x, y), r, r * 1.26)
            p.setBrush(QColor(237, 252, 255, 155))
            p.drawEllipse(QPointF(x - r * 0.24, y - r * 0.45), r * 0.38, r * 0.4)
            p.drawEllipse(QPointF(x + r * 0.12, y + r * 0.85), r * 0.61, r * 0.23)
    return sky


class MistWindow(QWidget):
    _dark = None

    def paintEvent(self, event):
        if self._dark != is_dark():
            self._dark = is_dark()
            self._sky = _rain_window(self._dark)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(self.rect(), self._sky)
