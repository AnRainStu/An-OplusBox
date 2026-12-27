"""关于页。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel

from .. import APP_NAME, __version__
from ..core import config, files, tools
from .base import Page, bus, button, group, run_bg


class AboutPage(Page):
    title = "关于"
    subtitle = ""

    def __init__(self):
        super().__init__()
        text = QLabel(
            f"<h3>{APP_NAME} {__version__}</h3>"
            "<p>支持 OPlus 线刷、小米可视刷写、Super 元数据修复和高通 EDL 选区写入。新刷写功能处于预览阶段。</p>"
            "<p>功能与交互参考 <a href='https://github.com/Smart-Paocai/VioletToolBox'>紫罗兰工具箱 VioletToolBox</a>"
            "（GPL-3.0 开源工具）。本项目为独立 Python 实现，不包含其代码。</p>"
            "<p>License: GPL-3.0-only</p>"
            "<p>投屏使用 scrcpy，EDL 使用 Qualcomm QDL。脱机修补使用 ksud，FinaSU 需手动匹配 ARM64 KMI。</p>"
        )
        text.setWordWrap(True)
        text.setOpenExternalLinks(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.body.addWidget(group("An's OPlusBox", text))

        paths = QLabel(
            f"数据目录：{tools.data_dir()}<br>"
            f"工具目录：{tools.BIN_DIR}<br>"
            f"adb：{tools.which('adb') or '未找到'}<br>"
            f"fastboot：{tools.which('fastboot') or '未找到'}<br>"
            f"scrcpy：{tools.which('scrcpy') or '未找到'}<br>"
            f"QDL：{tools.which('qdl') or '未找到'}<br>"
            f"ksud：{tools.which('ksud') or '未找到'}"
        )
        paths.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        paths.setWordWrap(True)
        self.body.addWidget(group("工具", paths))

        row = QHBoxLayout()
        row.addWidget(
            button(
                "安装 / 更新 platform-tools",
                lambda: self._install(tools.install_platform_tools, "platform-tools"),
            )
        )
        row.addWidget(
            button("打开数据目录", lambda: files.open_in_manager(tools.data_dir()))
        )
        row.addWidget(button("清空保存的路径", self._reset))
        row.addStretch(1)
        self.body.addLayout(row)
        self.body.addStretch(1)

    def _install(self, action, label: str):
        bus.progress.emit(0, 0, f"安装 {label}")
        run_bg(
            action,
            on_ok=lambda _: (
                bus.progress_done.emit(),
                bus.toast.emit(f"{label} 已安装", "ok"),
            ),
            on_fail=lambda message: (
                bus.progress_done.emit(),
                bus.toast.emit(f"{label} 失败：{message}", "bad"),
            ),
        )

    def _reset(self):
        for key in (
            "flash_folder",
            "root_image",
            "root_ko",
            "root_outdir",
            "unpack_source",
            "unpack_outdir",
            "apk_dir",
        ):
            config.set(key, "")
