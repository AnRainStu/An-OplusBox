"""同一坐标系下绘制侧栏图标，避免依赖系统符号字体。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .theme import is_dark

PHONES = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 266">
<defs>
  <linearGradient id="metal">
    <stop stop-color="#555e71"/><stop offset=".04" stop-color="#e5e9f2"/>
    <stop offset=".21" stop-color="#939fac"/><stop offset=".7" stop-color="#f7faff"/>
    <stop offset=".96" stop-color="#a7afbd"/><stop offset="1" stop-color="#4d5561"/>
  </linearGradient>
  <linearGradient id="aluminum" x2=".92" y2=".38">
    <stop stop-color="#e9f3ff"/><stop offset=".62" stop-color="#b3c6df"/><stop offset="1" stop-color="#7188a5"/>
  </linearGradient>
  <radialGradient id="lens">
    <stop stop-color="#05070d"/><stop offset=".4" stop-color="#1a2944"/><stop offset=".55" stop-color="#080b11"/>
    <stop offset=".86" stop-color="#252a33"/><stop offset="1" stop-color="#070809"/>
  </radialGradient>
  <linearGradient id="screen" x1=".15" x2=".86" y2="1">
    <stop stop-color="#07174f"/><stop offset=".3" stop-color="#0d66e8"/><stop offset=".54" stop-color="#7ce5ff"/>
    <stop offset=".72" stop-color="#e6f5ff"/><stop offset="1" stop-color="#487afa"/>
  </linearGradient>
  <linearGradient id="wave" x1=".82" y1=".95" x2=".21" y2=".02">
    <stop stop-color="#09164c"/><stop offset=".57" stop-color="#164ce9"/><stop offset=".85" stop-color="#56b6ff"/>
    <stop offset="1" stop-color="#d1feff"/>
  </linearGradient>
  <radialGradient id="shadow">
    <stop stop-color="#090e22" stop-opacity=".3"/><stop offset="1" stop-color="#090e22" stop-opacity="0"/>
  </radialGradient>
</defs>
<ellipse cx="160" cy="245" rx="145" ry="15" fill="url(#shadow)"/>
<g transform="translate(53 20)">
  <rect width="112" height="223" rx="19" fill="url(#metal)" stroke="#8393a7"/>
  <rect x="3" y="2" width="106" height="219" rx="17" fill="url(#aluminum)" stroke="#dde9f8"/>
  <circle cx="41" cy="41" r="34" fill="url(#metal)" stroke="#a5b6cc"/>
  <circle cx="41" cy="41" r="31" fill="#252931" stroke="#f5f8fe"/>
  <circle cx="29" cy="29" r="10" fill="url(#lens)" stroke="#646870"/>
  <circle cx="53" cy="29" r="10" fill="url(#lens)" stroke="#646870"/>
  <circle cx="29" cy="53" r="10" fill="url(#lens)" stroke="#646870"/>
  <circle cx="53" cy="53" r="5" fill="#faf5eb" stroke="#c4c3bc"/>
  <path d="M43 125l11-20h5l-11 20zm10 0 6-10 6 10z" fill="#8299b5"/>
</g>
<g transform="translate(142 7)">
  <rect x="120" y="51" width="4" height="38" rx="2" fill="url(#metal)"/>
  <rect x="120" y="105" width="4" height="24" rx="2" fill="url(#metal)"/>
  <rect width="122" height="239" rx="21" fill="url(#metal)" stroke="#6e7886"/>
  <rect x="2" y="2" width="118" height="235" rx="19" fill="#090b0f"/>
  <rect x="6" y="6" width="110" height="227" rx="15" fill="url(#screen)"/>
  <path d="M6 76C59 96 104 43 109 9Q116 14 116 22V38C84 115 48 144 6 155Z" fill="url(#wave)"/>
  <path d="M6 181C67 166 80 78 116 72V218Q116 233 101 233H21Q6 233 6 218Z" fill="url(#wave)"/>
  <path d="M6 208C50 218 88 149 116 145V218Q116 233 101 233H21Q6 233 6 218Z" fill="url(#screen)"/>
  <circle cx="61" cy="14" r="3.6" fill="#080c14"/>
  <rect x="42" y="226" width="38" height="2" rx="1" fill="white"/>
</g></svg>"""

PATHS = {
    "主页": "M3 11 12 3l9 8v10h-7v-7h-4v7H3Z",
    "刷机": "M12 2v13m-5-5 5 5 5-5M3 15v6h18v-6",
    "EDL 刷写": "M5 5h14v14H5zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3M9 9h6v6H9z",
    "投屏": "M3 11V4h18v15h-8M3 14a7 7 0 0 1 7 7M3 18a3 3 0 0 1 3 3",
    "Root 修补": "M6 9V5h12v4M12 5v14m-5 0h10M3 13h5m8 0h5",
    "应用管理": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    "文件管理": "M2 5h8l3 3h9v12H2zM2 11h20",
    "数据备份": "M3 8a9 9 0 1 1 0 8M3 3v6h6m3-2v6l4 2",
    "解包镜像": "M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10M8 4.5l9 5",
    "关于": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M11 11h1v6m-2 0h5m-3-11v2",
    "主题": "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0",
    "日志": "M3 4h18v16H3ZM7 9l3 3-3 3m6 0h4",
    "刷新": "M21 11a9 9 0 1 0-2 7M21 4v7h-7",
}


def icon(name):
    result = QIcon()
    for mode, color in (
        (
            QIcon.Mode.Normal,
            "#ffffff" if name == "刷新" else "#64b5ff" if is_dark() else "#0066cc",
        ),
        (QIcon.Mode.Selected, "#ffffff" if is_dark() else "#004b9a"),
    ):
        if name == "logo":
            shape = """<defs><linearGradient id="ice" x2="0.8" y2="1">
            <stop stop-color="#5ac8ff"/><stop offset=".55" stop-color="#007aff"/><stop offset="1" stop-color="#004fc5"/></linearGradient></defs>
            <rect width="24" height="24" rx="6" fill="url(#ice)"/>
            <path fill="white" d="M3 19 11.5 4h3.8L6.8 19zM11 19l4.9-8.5 5 8.5z"/>"""
        else:
            shape = f'<path d="{PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/>'
        svg = QSvgRenderer(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{shape}</svg>'.encode()
        )
        size = 1024 if name == "logo" else 96
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        svg.render(painter)
        painter.end()
        result.addPixmap(pixmap, mode)
    return result
