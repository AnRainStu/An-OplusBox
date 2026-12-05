"""解包镜像页。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit

from ..core import bootimg, config, files, tools
from .base import Page, bus, button, group, muted, run_bg


class UnpackPage(Page):
    title = "解包镜像"
    subtitle = "boot / init_boot / vendor_boot 解出内核、ramdisk 与 cpio 文件；payload.bin 按分区解出 .img。"

    def __init__(self):
        super().__init__()
        self.source = QLineEdit(config.get("unpack_source", ""))
        self.source.setPlaceholderText("*.img / payload.bin / OTA zip")
        source_row = QHBoxLayout()
        source_row.addWidget(self.source)
        source_row.addWidget(button("选择文件", self._pick_source))
        self.body.addWidget(group("输入", source_row))

        self.outdir = QLineEdit(
            config.get("unpack_outdir", str(tools.data_dir() / "unpacked"))
        )
        out_row = QHBoxLayout()
        out_row.addWidget(self.outdir)
        out_row.addWidget(button("选择目录", self._pick_outdir))
        out_row.addWidget(
            button("打开目录", lambda: files.open_in_manager(Path(self.outdir.text())))
        )
        self.body.addWidget(group("输出", out_row))

        self.form = QFormLayout()
        self.body.addWidget(group("结果", self.form))

        self.names = QLineEdit(config.get("unpack_names", ""))
        self.names.setPlaceholderText("只解指定分区：boot,vendor_boot（留空=全部）")
        self.body.addWidget(group("范围", self.names))

        self.start = button("开始解包", self._start, accent=True)
        self.status = muted("")
        controls = QHBoxLayout()
        controls.addWidget(self.start)
        controls.addWidget(self.status, 1)
        self.body.addLayout(controls)
        self.body.addStretch(1)

    def _pick_source(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择镜像", str(Path.home()), "固件 (*.img *.bin *.zip);;所有文件 (*)"
        )
        if path:
            self.source.setText(path)

    def _pick_outdir(self):
        path = QFileDialog.getExistingDirectory(
            self, "输出目录", self.outdir.text() or str(Path.home())
        )
        if path:
            self.outdir.setText(path)

    def _start(self):
        source = Path(self.source.text()).expanduser()
        outdir = Path(self.outdir.text()).expanduser()
        if not source.is_file():
            self.status.setText("请选择存在的文件。")
            return
        config.set("unpack_source", str(source))
        config.set("unpack_outdir", str(outdir))
        config.set("unpack_names", self.names.text().strip())
        names = {
            item.strip() for item in self.names.text().split(",") if item.strip()
        } or None
        self.start.setEnabled(False)
        self.status.setText("解包中…")
        bus.progress.emit(0, 0, f"解包 {source.name}")
        while self.form.rowCount():
            self.form.removeRow(0)

        run_bg(
            lambda log: bootimg.unpack(
                source,
                outdir,
                log,
                names,
                progress=lambda i, t, label: bus.progress.emit(i, t, label),
            ),
            on_ok=self._done,
            on_fail=self._failed,
        )

    def _done(self, summary: dict):
        self.start.setEnabled(True)
        bus.progress_done.emit()
        for key, value in summary.items():
            self.form.addRow(QLabel(f"{key}："), QLabel(str(value)))
        self.status.setText(f"完成：{self.outdir.text()}")
        count = summary.get("分区")
        detail = f"（{count} 个分区）" if count else ""
        bus.toast.emit(f"解包完成{detail}：{Path(self.outdir.text()).name}", "ok")

    def _failed(self, message: str):
        self.start.setEnabled(True)
        bus.progress_done.emit()
        self.status.setText(f"失败：{message}")
        bus.toast.emit(f"解包失败：{message}", "bad")
