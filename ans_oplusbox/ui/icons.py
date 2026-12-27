"""同一坐标系下绘制侧栏图标，避免依赖系统符号字体。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .theme import is_dark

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
    "主题": "M12 2C9 7 5 10 5 14a7 7 0 0 0 14 0C19 10 15 7 12 2ZM9 14q0 3 3 3",
    "日志": "M3 4h18v16H3ZM7 9l3 3-3 3m6 0h4",
    "刷新": "M21 11a9 9 0 1 0-2 7M21 4v7h-7",
}


def icon(name):
    result = QIcon()
    for mode, color in (
        (
            QIcon.Mode.Normal,
            "#ffffff" if name == "刷新" else "#c7ddff" if is_dark() else "#426589",
        ),
        (QIcon.Mode.Selected, "#ffffff" if is_dark() else "#16447b"),
    ):
        if name == "logo":
            shape = """<defs><linearGradient id="ice" x2="0.8" y2="1">
            <stop stop-color="#94c4eb"/><stop offset="1" stop-color="#254775"/></linearGradient></defs>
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
