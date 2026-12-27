"""刷写前展示实际操作，确认后锁定目标和任务。"""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
)

from ..core import edl, super_repair, xiaomi
from ..core.files import human_size
from .base import Page, bus, button, muted, row, run_bg, state


def confirm(parent, text):
    dialog = QMessageBox(parent)
    dialog.setWindowTitle("确认写入")
    dialog.setIcon(QMessageBox.Icon.Warning)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(text)
    dialog.setStandardButtons(
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
    )
    dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
    dialog.button(QMessageBox.StandardButton.Yes).setText("确认写入")
    return dialog.exec() == QMessageBox.StandardButton.Yes


class WritePage(Page):
    def __init__(self):
        super().__init__()
        self.status = muted("")
        self.status.setTextFormat(Qt.TextFormat.PlainText)

    def execute(self, work, message):
        bus.writing.emit(True)
        self.status.setText("正在检查写入计划…")
        bus.flash_progress.emit(0, 0, self.status.text())

        def finish(error=None):
            bus.writing.emit(False)
            bus.flash_progress_done.emit(not error)
            self.status.setText(f"失败：{error}" if error else message)
            bus.toast.emit(self.status.text(), "bad" if error else "ok")

        run_bg(work, lambda _: finish(), finish)


class TablePage(WritePage):
    changed = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.items = []
        self.source = muted("")
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["分区", "操作", "镜像", "大小", "状态"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(
            max(28, self.fontMetrics().height() + 10)
        )
        self.table.setShowGrid(False)
        self.table.setMinimumHeight(154)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(60)
        self.table.itemChanged.connect(self.summary)
        self.changed.connect(self.update_row)
        self.count = QLabel()
        self.start = button("开始刷写", self.start_write, accent=True)
        self.start.setEnabled(False)

    def add_table(self, *extra):
        self.body.addWidget(self.source)
        self.body.addWidget(self.table, 1)
        self.body.addLayout(
            row(
                self.count,
                None,
                button("全选", lambda: self.select(True), flat=True),
                button("清空", lambda: self.select(False), flat=True),
                *extra,
                self.start,
                stretch_end=False,
            )
        )
        self.body.addWidget(self.status)
        self.summary()

    def update_row(self, index, text):
        self.table.item(index, 4).setText(text)
        self.table.scrollToItem(self.table.item(index, 0))

    def populate(self, items, rows, checked=False):
        self.items = items
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(items))
        for i, (part, op, name) in enumerate(rows):
            for col, value in enumerate(
                (
                    part,
                    op,
                    name,
                    human_size(items[i].size) if items[i].size else "—",
                    "待执行",
                )
            ):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                if not col:
                    cell.setCheckState(
                        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                    )
                self.table.setItem(i, col, cell)
        self.table.blockSignals(False)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Interactive
        )
        width = max(
            (self.fontMetrics().horizontalAdvance(r[0]) for r in rows), default=62
        )
        self.table.setColumnWidth(0, min(248, width + 52))
        self.summary()

    def select(self, value):
        self.table.blockSignals(True)
        for i in range(len(self.items)):
            self.table.item(i, 0).setCheckState(
                Qt.CheckState.Checked if value else Qt.CheckState.Unchecked
            )
        self.table.blockSignals(False)
        self.summary()

    def selected(self):
        return {
            i: item
            for i, item in enumerate(self.items)
            if self.table.item(i, 0).checkState() == Qt.CheckState.Checked
        }

    def summary(self):
        selected = self.selected()
        self.count.setText(
            f"已选 {len(selected)} / {len(self.items)}  ·  {human_size(sum(a.size for a in selected.values()))}"
        )
        self.start.setEnabled(bool(selected))

    def reset_rows(self):
        selected = self.selected()
        for i in range(len(self.items)):
            self.table.item(i, 4).setText("待执行" if i in selected else "跳过")

    def load(self, work, done):
        self.populate([], [])
        self.setEnabled(False)
        self.source.setText("正在读取分区清单…")

        def finish(result=None, error=None):
            self.setEnabled(True)
            self.source.setText("")
            if error:
                self.status.setText(error)
            else:
                done(result)

        run_bg(work, finish, lambda err: finish(error=err))


class XiaomiPage(TablePage):
    def __init__(self):
        super().__init__()
        self.plan = None
        self.mode = QComboBox()
        self.mode.addItems(["保留数据", "清除数据"])
        self.mode.currentIndexChanged.connect(self.reload)
        self.reboot = QCheckBox("完成后重启")
        self.body.addLayout(
            row(
                button("选择 TGZ", self.pick),
                button("选择目录", self.folder),
                self.mode,
                None,
                self.reboot,
                stretch_end=False,
            )
        )
        self.add_table()
        self.source.setText(
            "选择小米 Fastboot 线刷包，或包含 flash_all 脚本和 images 的目录。"
        )
        self.status.setText("按脚本顺序执行勾选项，不执行回锁。刷写前请备份数据。")

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "小米线刷包", "", "线刷包 (*.tgz *.tar.gz)"
        )
        if path:
            self.open_plan(Path(path))

    def folder(self):
        path = QFileDialog.getExistingDirectory(self, "线刷包根目录")
        if path:
            self.open_plan(Path(path))

    def reload(self):
        if hasattr(self, "path"):
            self.open_plan(self.path)

    def open_plan(self, path):
        self.path = path
        self.plan = None
        wipe = bool(self.mode.currentIndex())

        def done(plan):
            self.plan = plan
            self.source.setText(
                f"{plan.product}  /  {Path(plan.script).name}  /  anti：{plan.anti if plan.anti is not None else '未声明'}"
            )
            self.source.setToolTip(str(path))
            self.populate(
                plan.actions,
                [
                    (a.partition, "写入" if a.size else "擦除", a.filename)
                    for a in plan.actions
                ],
                True,
            )
            erased = "、".join(a.partition for a in plan.actions if not a.size)
            self.status.setText(
                (
                    "将清除用户数据，请先备份。"
                    if wipe
                    else "保留数据脚本仍可能造成数据丢失。"
                )
                + (f"脚本包含擦除：{erased}。" if erased else "")
            )

        self.load(lambda _: xiaomi.scan(path, wipe), done)

    def start_write(self):
        serial, plan, selected, reboot = (
            state.serial,
            self.plan,
            self.selected(),
            self.reboot.isChecked(),
        )
        if not serial:
            self.status.setText("请先连接并选择目标设备。")
            return
        targets = "、".join(
            ("擦除 " if not a.size else "") + a.partition for a in selected.values()
        )
        if (
            not confirm(
                self,
                f"设备 {serial}  /  {plan.product}  /  {self.mode.currentText()}\n{targets}\n\n{'固件未声明 anti，无法保证降级安全。' if plan.anti is None else ''}刷错固件或遗漏必要分区可能导致无法开机。",
            )
            or serial != state.serial
        ):
            return
        self.reset_rows()
        self.execute(
            lambda log: xiaomi.write(
                plan,
                selected,
                serial,
                reboot,
                log,
                bus.flash_progress.emit,
                self.changed.emit,
            ),
            "所选操作已完成",
        )


class SuperPage(WritePage):
    title = "Super 真死修复"
    subtitle = "仅用于动态分区元数据损坏。写入空 Super 会移除所有槽位的逻辑分区记录，必须重新刷入完整系统。"

    def __init__(self):
        super().__init__()
        self.plan = None
        self.info = muted("选择同机型的 super_def*.json 或原厂 LP 元数据模板。")
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        self.product = QLineEdit()
        self.product.setPlaceholderText("手动输入固件对应的 Bootloader product 代号")
        self.save = button("导出空 Super", self.export)
        self.start = button("写入空 Super", self.start_write, accent=True)
        self.save.setEnabled(False)
        self.start.setEnabled(False)
        self.body.addLayout(row(button("载入模板", self.pick), self.save))
        self.body.addWidget(self.info)
        self.body.addLayout(row(self.product, self.start, stretch_end=False))
        self.body.addWidget(self.status)
        self.body.addStretch(1)

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 Super 模板", "", "Super (*.json *.img *.bin);;所有文件 (*)"
        )
        if not path:
            return
        self.start.setEnabled(False)
        self.save.setEnabled(False)
        self.product.clear()
        self.status.clear()
        try:
            self.plan = super_repair.build(Path(path))
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OSError,
            RuntimeError,
        ) as exc:
            self.info.setText(f"模板无效：{exc}")
            return
        self.info.setText(
            f"{Path(path).name}  /  Super {self.plan.size} 字节  /  {self.plan.slots} 份元数据  /  输出 {human_size(len(self.plan.image))}"
        )
        self.start.setEnabled(True)
        self.save.setEnabled(True)

    def export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "另存到新文件", "empty_super.img", "镜像 (*.img)"
        )
        if path:
            try:
                with open(path, "xb") as f:
                    f.write(self.plan.image)
                self.status.setText(f"已导出：{path}")
            except OSError as exc:
                self.status.setText(f"导出失败，请选择未占用的文件名：{exc}")

    def start_write(self):
        serial, product, plan = state.serial, self.product.text().strip(), self.plan
        if not serial or not product:
            self.status.setText("请选择设备并输入机型代号。")
            return
        if (
            confirm(
                self,
                f"设备 {serial}  /  {product}\n将清空 Super 逻辑分区表，两槽系统都将无法启动。容量相同不代表机型匹配。已准备好完整固件？",
            )
            and serial == state.serial
        ):
            self.execute(
                lambda log: super_repair.write(plan, serial, product, log),
                "空 Super 已写入。请继续刷入完整系统，勿直接重启。",
            )


class EdlPage(TablePage):
    def __init__(self):
        super().__init__()
        title = QLabel("EDL 刷写")
        title.setObjectName("pageTitle")
        self.device = QComboBox()
        self.device.setPlaceholderText("未选择 9008 设备")
        self.storage = QComboBox()
        self.storage.addItems(["UFS", "eMMC"])
        self.loader = QLineEdit()
        self.loader.setPlaceholderText("选择匹配机型且获授权的 Firehose (.elf / .mbn)")
        self.loader.setReadOnly(True)
        self.body.addLayout(
            row(
                title,
                None,
                self.device,
                button("扫描 9008", self.refresh),
                self.storage,
                stretch_end=False,
            )
        )
        self.body.addLayout(
            row(
                self.loader,
                button("选择引导", self.pick_loader),
                button("导入 XML", self.pick),
                stretch_end=False,
            )
        )
        self.add_table(button("模拟检查", lambda: self.start_write(True)))
        self.source.setText(
            "支持多选 rawprogram*.xml。仅写入勾选的镜像，跳过 GPT、空项及受保护分区。"
        )
        self.status.setText(
            "不执行 Patch、擦除或自动重启。请自行核对分区表和存储类型。"
        )

    def refresh(self):
        self.device.clear()

        def done(serials):
            self.device.clear()
            self.device.addItems(serials)
            self.device.setCurrentIndex(0 if len(serials) == 1 else -1)
            self.status.setText(
                "请选择目标设备。"
                if serials
                else "未发现具有唯一序列号的 9008 设备。请检查驱动和 USB 权限。"
            )

        run_bg(edl.devices, done, self.status.setText)

    def pick_loader(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Firehose", "", "引导 (*.elf *.mbn)"
        )
        if path:
            self.loader.setText(path)

    def pick(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择 RawProgram", "", "RawProgram (rawprogram*.xml)"
        )
        if not paths:
            return

        def done(items):
            self.source.setText(
                f"{len(paths)} 份 XML  /  {len(items)} 个可选区域  /  仅 program，跳过 GPT 和保护项"
            )
            self.populate(
                items,
                [(r.label, f"LUN {r.lun} · {r.start}", r.image.name) for r in items],
            )
            self.status.setText("选择区域后先模拟检查。模拟无法验证硬件兼容性。")

        self.load(lambda _: edl.scan([Path(p) for p in paths]), done)

    def start_write(self, preview=False):
        serial = self.device.currentText()
        storage = self.storage.currentText().lower()
        loader = Path(self.loader.text())
        selected = self.selected()
        if not selected or not loader.is_file() or not preview and not serial:
            self.status.setText(
                "请选择引导文件、分区和目标设备。模拟检查无需连接设备。"
            )
            return
        targets = "、".join(f"{r.label} @ {r.lun}:{r.start}" for r in selected.values())
        if not preview and not confirm(
            self,
            f"EDL 9008  /  {serial}  /  {storage}\n{loader.name}\n{targets}\n\n将直接覆盖物理扇区，可能丢失数据或无法启动。确认引导、存储和分区表与设备完全匹配？",
        ):
            return
        self.reset_rows()
        self.execute(
            lambda log: edl.write(
                selected,
                loader,
                storage,
                serial,
                log,
                bus.flash_progress.emit,
                self.changed.emit,
                preview=preview,
            ),
            "模拟检查通过，未写入设备。"
            if preview
            else "所选分区已写入，设备保留在 EDL。",
        )
