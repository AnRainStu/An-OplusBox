"""Root 脱机修补页（KernelSU / ReSukiSU LKM）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
)

from ..core import apps, config, flash, rootpatch, tools
from .base import Page, bus, button, group, muted, run_bg, state


class RootPage(Page):
    title = "Root 修补"
    subtitle = (
        "脱机把 KernelSU / ReSukiSU 的 LKM 打进 boot 或 init_boot，使用官方 ksud 完成，"
        "不需要手机已 root。修补后自行刷入对应分区。"
    )

    def __init__(self):
        super().__init__()
        self.image = QLineEdit(config.get("root_image", ""))
        self.image.setPlaceholderText("原厂 boot.img / init_boot.img")
        image_row = QHBoxLayout()
        image_row.addWidget(self.image)
        image_row.addWidget(button("选择镜像", self._pick_image))
        self.body.addWidget(group("镜像", image_row))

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
        provider_row.addWidget(self.ko, 1)
        provider_row.addWidget(self.ko_button)
        self.body.addWidget(group("Root 方案", provider_row))

        self.outdir = QLineEdit(
            config.get("root_outdir", str(tools.data_dir() / "patch"))
        )
        out_row = QHBoxLayout()
        out_row.addWidget(self.outdir)
        out_row.addWidget(button("选择目录", self._pick_outdir))
        self.body.addWidget(group("输出目录", out_row))

        self.status = muted("准备就绪。第一次修补会下载 KernelSU 的 ksud。")
        self.start = button("开始修补", self._start, accent=True)
        self.manager = button(
            "安装管理器 APK",
            self._install_manager,
            tip="开机并连上 ADB 后，安装当前方案的管理器（KernelSU / ReSukiSU）",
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

        self.body.addWidget(
            muted(
                "隐藏（KernelSU 的 susfs / 隐藏 root）本版本未实现。修补镜像来自第三方内核时请确认 KMI 一致。"
            )
        )
        self.body.addStretch(1)

        self.provider.currentTextChanged.connect(self._sync_provider)
        self._sync_provider(self.provider.currentText())
        run_bg(rootpatch.supported_kmis, on_ok=self._fill_kmis)

    def _fill_kmis(self, kmis: list[str]):
        for kmi in kmis:
            self.kmi.addItem(kmi)

    def _sync_provider(self, provider: str):
        custom = provider != "KernelSU"
        self.ko.setEnabled(custom)
        self.ko_button.setEnabled(custom)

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
        ko = Path(self.ko.text()).expanduser() if self.ko.text().strip() else None
        kmi = self.kmi.currentText() if self.kmi.currentIndex() > 0 else None
        outdir = Path(self.outdir.text()).expanduser()

        config.set("root_image", str(image))
        config.set("root_provider", provider)
        config.set("root_ko", str(ko) if ko else "")
        config.set("root_outdir", str(outdir))

        self.start.setEnabled(False)
        self.flash_button.setEnabled(False)
        self.status.setText("修补中…")
        bus.progress.emit(0, 0, f"{provider} 修补")

        def work(log):
            return rootpatch.patch(image, outdir, provider, ko, kmi, log)

        def done(result):
            self.start.setEnabled(True)
            self.result.setText(str(result.image))
            self.flash_button.setEnabled(True)
            self.status.setText(f"{result.provider} 修补完成，刷入后重启生效。")
            bus.progress_done.emit()
            bus.toast.emit(f"{result.provider} 修补完成：{result.image.name}", "ok")

        def failed(message):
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
        self.flash_button.setEnabled(False)
        self.status.setText("等待设备进入 fastboot…")

        def work(log):
            serial = flash.to_bootloader(log)
            rootpatch.flash(image, partition, serial, log)
            return serial

        def done(serial):
            self.flash_button.setEnabled(True)
            self.status.setText(f"已刷入 {partition}（{serial}），重启生效。")

        def failed(message):
            self.flash_button.setEnabled(True)
            self.status.setText(f"失败：{message}")

        run_bg(work, on_ok=done, on_fail=failed)
