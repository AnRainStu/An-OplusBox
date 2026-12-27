"""QDL：只允许按预览选中的普通 RawProgram 条目写入。"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from . import flash, tools
from .proc import BoxError, run


@dataclass(frozen=True)
class Region:
    label: str
    image: Path
    size: int
    stamp: int
    lun: int
    start: int
    count: int
    sector: int
    sparse: bool


def _qdl():
    path = tools.which("qdl")
    if not path:
        raise BoxError("未找到 Qualcomm QDL，请使用完整免安装包")
    return path


def devices(log):
    output = run([_qdl(), "list"], timeout=15, log=log)
    serials = re.findall(
        r"^05c6:9008\t([a-z0-9_-]+)(?:\t.*)?\r?$", output, re.IGNORECASE | re.MULTILINE
    )
    return [
        s
        for s in serials
        if sum(t.lower() == s.lower() for t in serials) == 1
        and s.lower() not in ("unknown", "none", "0")
    ]


def scan(xmls):
    regions = []
    for xml in sorted(xmls):
        if xml.stat().st_size > 8 << 20:
            raise BoxError("RawProgram 文件过大")
        data = xml.read_bytes()
        if b"<!" in re.sub(rb"<!--.*?-->", b"", data, flags=re.DOTALL) or b"\0" in data:
            raise BoxError("不支持 XML 实体或特殊编码")
        try:
            doc = ET.fromstring(data)
        except ET.ParseError as exc:
            raise BoxError(f"RawProgram XML 格式错误：{exc}") from exc
        if doc.tag != "data" or any(node.tag != "program" or len(node) for node in doc):
            raise BoxError("仅支持 RawProgram 的 program 写入条目")
        for node in doc:
            name = node.get("filename", "")
            label = node.get("label", "")
            if (
                not name
                or "gpt" in (label + name).lower()
                # QDL 会根据这些标签额外修改启动 LUN。
                or label.lower() in ("xbl", "xbl_a", "sbl1")
                or label.lower().startswith(
                    ("frp", "devinfo", "persist", "modemst", "secdata", "keystore")
                )
            ):
                continue
            if not all(
                re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", s) for s in (name, label)
            ):
                raise BoxError("只接受同目录的普通镜像和有效分区名")
            path = xml.parent / name
            if (
                path.is_symlink()
                or not path.is_file()
                or path.resolve().parent != xml.parent.resolve()
            ):
                raise BoxError(f"镜像缺失或路径无效：{name}")
            lun, start, count, sector = (
                int(node.attrib[k])
                for k in (
                    "physical_partition_number",
                    "start_sector",
                    "num_partition_sectors",
                    "SECTOR_SIZE_IN_BYTES",
                )
            )
            if not (
                0 <= lun <= 7
                and sector in (512, 4096)
                and start >= 34
                and count > 0
                and start + count < 2**32
                and int(node.get("file_sector_offset", "0")) == 0
            ):
                raise BoxError(f"不支持的扇区布局：{label}")
            stat = path.stat()
            sparse = node.get("sparse", "false").lower()
            with path.open("rb") as f:
                is_sparse = f.read(4) == b"\x3a\xff\x26\xed"
            if (
                sparse != str(is_sparse).lower()
                or not 0 < flash._expanded_size(path, stat.st_size) <= count * sector
            ):
                raise BoxError(f"{label} 镜像大小或 sparse 属性不符")
            regions.append(
                Region(
                    label,
                    path,
                    stat.st_size,
                    stat.st_mtime_ns,
                    lun,
                    start,
                    count,
                    sector,
                    is_sparse,
                )
            )
    if not regions:
        raise BoxError("没有可写镜像。空项、GPT 和受保护分区已排除")
    return regions


def write(regions, loader, storage, serial, log, progress, status, *, preview=False):
    if (
        not regions
        or storage not in ("ufs", "emmc")
        or not loader.is_file()
        or loader.suffix.lower() not in (".elf", ".mbn")
        or not loader.stat().st_size
    ):
        raise BoxError("请选择分区、存储类型和匹配的 Firehose 程序")
    root = ET.Element("data")
    ends = {}
    for r in sorted(regions.values(), key=lambda x: (x.lun, x.start)):
        if (
            r.start < ends.get(r.lun, 0)
            or r.sector != next(iter(regions.values())).sector
        ):
            raise BoxError("所选扇区重叠或扇区大小不一致")
        ends[r.lun] = r.start + r.count
    for r in regions.values():
        stat = r.image.stat()
        if r.image.is_symlink() or (r.size, r.stamp) != (
            stat.st_size,
            stat.st_mtime_ns,
        ):
            raise BoxError(f"请重新载入已变化的镜像：{r.image.name}")
        ET.SubElement(
            root,
            "program",
            filename=str(r.image.resolve()),
            label=r.label,
            SECTOR_SIZE_IN_BYTES=str(r.sector),
            physical_partition_number=str(r.lun),
            start_sector=str(r.start),
            num_partition_sectors=str(r.count),
            sparse=str(r.sparse).lower(),
            file_sector_offset="0",
        )
    with tempfile.TemporaryDirectory(dir=tools.TMP_DIR) as tmp:
        xml = Path(tmp) / "rawprogram.xml"
        ET.ElementTree(root).write(xml, encoding="utf-8", xml_declaration=True)
        args = [f"--storage={storage}", "--skip-reset", loader.resolve(), xml]
        qdl = _qdl()
        log("QDL 模拟检查（不写入设备）")
        result = run(
            [qdl, "--dry-run", *args],
            cwd=tmp,
            log=log,
            timeout=600,
            on_line=lambda _: None,
        )
        if sorted(re.findall(r'flashed "([^"]+)" successfully', result)) != sorted(
            r.label for r in regions.values()
        ):
            raise BoxError("QDL 模拟结果与选中分区不一致，已停止")
        if preview:
            return
        if not serial or serial not in devices(log):
            raise BoxError("指定的 9008 设备不可用或序列号重复，请刷新")
        pending = dict(regions)
        total = sum(r.size for r in pending.values())
        done = 0

        def on_line(line):
            nonlocal done
            if match := re.search(r'flashed "([^"]+)" successfully', line):
                for i, r in pending.items():
                    if r.label == match[1]:
                        status(i, "完成")
                        done += r.size
                        progress(done, total, r.label)
                        del pending[i]
                        break

        progress(0, total, "EDL 9008 · 写入中")
        run(
            [qdl, f"--serial={serial}", *args],
            cwd=tmp,
            log=log,
            on_line=on_line,
            timeout=7200,
        )
        if pending:
            raise BoxError("QDL 未逐项确认所有分区，检查日志后再操作")
