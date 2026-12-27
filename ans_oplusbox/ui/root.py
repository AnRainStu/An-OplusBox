"""Root 脱机修补页（KernelSU / ReSukiSU LKM）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from ..core import apps, config, flash, rootpatch, tools
from .base import Page, bus, button, group, muted, run_bg, state


class RootPage(Page):
    title = "Root 修补"
    subtitle = "选择原厂 boot 或 init_boot 与对应的内核版本。修补在电脑上完成。"

    def __init__(self):
        super().__init__()
        self.image = QLineEdit(config.get("root_image", ""))
        self.image.setPlaceholderText("原厂 boot.img / init_boot.img")
        image_row = QHBoxLayout()
        image_row.addWidget(self.image)
        image_row.addWidget(button("选择镜像", self._pick_image))
        self.body.addLayout(image_row)

        self.provider = QComboBox()
        self.provider.addItems(rootpatch.PROVIDERS)
        self.provider.setCurrentText(config.get("root_provider", "KernelSU"))
        self.ko = QLineEdit(config.get("root_ko", ""))
        self.ko.setPlaceholderText(
            "ReSukiSU 的 kernelsu.ko（KernelSU 可留空，自动下载）"
        )
        self.ko_button = button("选择 .ko", self._pick_ko)
        self.kmi = QComboBox()
        self.kmi.addItem("自动（从镜像识别）")
        provider_row = QHBoxLayout()
        provider_row.addWidget(QLabel("方案"))
        provider_row.addWidget(self.provider)
        provider_row.addWidget(QLabel("KMI"))
        provider_row.addWidget(self.kmi)
        provider_row.addStretch()
        box = QVBoxLayout()
        box.addLayout(provider_row)
        ko_row = QHBoxLayout()
        ko_row.addWidget(self.ko, 1)
        ko_row.addWidget(self.ko_button)
        box.addLayout(ko_row)
        self.body.addLayout(box)

        self.outdir = QLineEdit(
            config.get("root_outdir", str(tools.data_dir() / "patch"))
        )
        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("输出目录"))
        out_row.addWidget(self.outdir)
        out_row.addWidget(button("选择目录", self._pick_outdir))
        self.body.addLayout(out_row)

        self.status = muted("")
        self.start = button("开始修补", self._start, accent=True)
        self.manager = button(
            "安装管理器 APK",
            self._install_manager,
            tip="连接 ADB 后联网获取当前方案的管理器",
        )
        controls = QHBoxLayout()
        controls.addWidget(self.start)
        controls.addWidget(self.manager)
        controls.addWidget(self.status, 1)
        self.body.addLayout(controls)

        self.result = QLineEdit()
        self.result.setReadOnly(True)
        self.result.setPlaceholderText("修补结果")
        self.partition = QComboBox()
        self.partition.addItems(["init_boot", "boot", "vendor_boot"])
        self.flash_button = button("刷入该镜像", self._flash)
        self.flash_button.setEnabled(False)
        result_row = QHBoxLayout()
        result_row.addWidget(self.result, 1)
        result_row.addWidget(QLabel("分区"))
        result_row.addWidget(self.partition)
        result_row.addWidget(self.flash_button)
        self.body.addWidget(group("结果", result_row))

        self.body.addStretch(1)

        self.provider.currentTextChanged.connect(self._sync_provider)
        self.kmis = []
        self._sync_provider(self.provider.currentText())
        if tools.which("ksud"):
            run_bg(rootpatch.supported_kmis, on_ok=self._fill_kmis)

    def _fill_kmis(self, kmis: list[str]):
        self.kmis = kmis
        if self.provider.currentText() != "FinaSU":
            self.kmi.addItems(kmis)

    def _sync_provider(self, provider: str):
        self.ko.setVisible(provider == "ReSukiSU")
        self.ko_button.setVisible(provider == "ReSukiSU")
        self.flash_button.setEnabled(False)
        self.result.clear()
        self.kmi.clear()
        if provider == "FinaSU":
            self.kmi.addItem("选择 ARM64 KMI")
            modules = sorted(rootpatch.finasu_modules())
            self.kmi.addItems(modules)
            self.status.setText(
                "使用配套的 FinaSU 模块和 ksuinit。"
                if modules
                else "缺少 FinaSU 组件，请使用完整包或放入 bin/FinaSU。"
            )
        else:
            self.kmi.addItems(["自动（从镜像识别）", *self.kmis])
            self.status.setText("准备就绪。")

    def _pick_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 boot / init_boot 镜像", str(Path.home()), "镜像 (*.img)"
        )
        if path:
            self.image.setText(path)

    def _pick_ko(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 kernelsu.ko", str(tools.KO_DIR), "模块 (*.ko)"
        )
        if path:
            self.ko.setText(path)

    def _pick_outdir(self):
        path = QFileDialog.getExistingDirectory(
            self, "输出目录", self.outdir.text() or str(Path.home())
        )
        if path:
            self.outdir.setText(path)

    def _start(self):
        image = Path(self.image.text()).expanduser()
        provider = self.provider.currentText()
        ko = (
            Path(self.ko.text()).expanduser()
            if provider == "ReSukiSU" and self.ko.text().strip()
            else None
        )
        kmi = self.kmi.currentText() if self.kmi.currentIndex() > 0 else None
        outdir = Path(self.outdir.text()).expanduser()

        config.set("root_image", str(image))
        config.set("root_provider", provider)
        if provider == "ReSukiSU":
            config.set("root_ko", str(ko) if ko else "")
        config.set("root_outdir", str(outdir))

        self.start.setEnabled(False)
        self.provider.setEnabled(False)
        self.partition.setCurrentText(
            "init_boot" if image.name.startswith("init_boot") else "boot"
        )
        self.flash_button.setEnabled(False)
        self.status.setText("修补中…")
        bus.progress.emit(0, 0, f"{provider} 修补")

        def work(log):
            return rootpatch.patch(image, outdir, provider, ko, kmi, log)

        def done(result):
            self.provider.setEnabled(True)
            self.start.setEnabled(True)
            self.result.setText(str(result.image))
            self.flash_button.setEnabled(True)
            self.status.setText(f"{result.provider} 修补完成，刷入后重启生效。")
            bus.progress_done.emit()
            bus.toast.emit(f"{result.provider} 修补完成：{result.image.name}", "ok")

        def failed(message):
            self.provider.setEnabled(True)
            self.start.setEnabled(True)
            self.status.setText(f"失败：{message}")
            bus.progress_done.emit()
            bus.toast.emit(f"修补失败：{message}", "bad")

        run_bg(work, on_ok=done, on_fail=failed)

    def _install_manager(self):
        device = state.current_adb()
        if not device:
            self.status.setText("安装管理器需要手机开机并连接 ADB。")
            bus.toast.emit("安装管理器需要手机开机并连接 ADB", "bad")
            return
        provider = self.provider.currentText()
        self.manager.setEnabled(False)
        self.status.setText(f"下载 {provider} 管理器 APK…")
        bus.progress.emit(0, 0, f"下载 {provider} 管理器 APK")

        def downloaded(apk: Path):
            if (
                device != state.current_adb()
                or provider != self.provider.currentText()
                or not self.isEnabled()
            ):
                self.manager.setEnabled(True)
                self.status.setText("设备或方案已变化，已取消安装。")
                bus.progress_done.emit()
                return
            self.status.setText(f"安装 {apk.name}…（手机若弹窗请确认）")
            bus.progress.emit(0, 0, f"安装 {apk.name}")

            def installed(_):
                self.manager.setEnabled(True)
                self.status.setText(f"已安装管理器：{apk.name}")
                bus.progress_done.emit()
                bus.toast.emit(f"已安装管理器：{apk.name}", "ok")

            def install_failed(message: str):
                self.status.setText(f"安装失败：{message}，正在复制到手机 Download…")

                def copied(remote: str):
                    self.manager.setEnabled(True)
                    self.status.setText(
                        f"安装失败，APK 已放到手机 {remote}，请在手机上点开安装。"
                    )
                    bus.progress_done.emit()
                    bus.toast.emit(f"APK 已放到手机 {remote}", "warn")

                def copy_failed(error: str):
                    self.manager.setEnabled(True)
                    self.status.setText(f"失败：{message}")
                    bus.progress_done.emit()
                    bus.toast.emit(f"安装管理器失败：{error}", "bad")

                run_bg(
                    lambda log: apps.send_to_download(device.serial, apk, log),
                    on_ok=copied,
                    on_fail=copy_failed,
                )

            run_bg(
                lambda log: apps.install(device.serial, apk, log),
                on_ok=installed,
                on_fail=install_failed,
            )

        def download_failed(message: str):
            self.manager.setEnabled(True)
            self.status.setText(f"失败：{message}")
            bus.progress_done.emit()
            bus.toast.emit(f"下载管理器失败：{message}", "bad")

        run_bg(
            lambda log: tools.manager_apk(provider, log),
            on_ok=downloaded,
            on_fail=download_failed,
        )

    def _flash(self):
        image = Path(self.result.text())
        if not image.is_file():
            self.status.setText("没有可刷入的镜像。")
            return
        partition = self.partition.currentText()
        from .visual import confirm

        serial = state.serial
        if not serial:
            self.status.setText("请先选择目标设备。")
            return
        if (
            not confirm(
                self,
                f"设备 {serial}\n将 {image.name} 写入 {partition}，请确认镜像与目标匹配。",
            )
            or serial != state.serial
        ):
            return
        bus.writing.emit(True)
        self.flash_button.setEnabled(False)
        self.status.setText("等待设备进入 fastboot…")

        def work(log):
            flash.to_bootloader(log, serial=serial)
            rootpatch.flash(image, partition, serial, log)
            return serial

        def done(serial):
            bus.writing.emit(False)
            self.flash_button.setEnabled(True)
            self.status.setText(f"已刷入 {partition}（{serial}），重启生效。")

        def failed(message):
            bus.writing.emit(False)
            self.flash_button.setEnabled(True)
            self.status.setText(f"失败：{message}")

        run_bg(work, on_ok=done, on_fail=failed)
