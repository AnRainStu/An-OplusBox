"""从原厂 LP 模板构建仅含 default 组的空 Super 元数据。"""

from __future__ import annotations

import hashlib
import json
import re
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import flash, tools
from .flash import check_bootloader
from .proc import BoxError, run


@dataclass(frozen=True)
class EmptySuper:
    size: int
    slots: int
    image: bytes


def _check(data, offset):
    expected = data[offset : offset + 32]
    data[offset : offset + 32] = bytes(32)
    if hashlib.sha256(data).digest() != expected:
        raise BoxError("LP 元数据 SHA-256 校验失败")
    data[offset : offset + 32] = expected


def build(path: Path) -> EmptySuper:
    declared = 0
    if path.suffix.lower() == ".json":
        if path.stat().st_size > 4 << 20:
            raise BoxError("Super 定义文件过大")
        definition = json.loads(path.read_text(encoding="utf-8-sig"))
        declared = int(str(definition.get("super_device", {}).get("total_size", 0)), 0)
        rel = definition["super_meta"]["path"].replace("\\", "/")
        if ".." in rel.split("/") or ":" in rel or rel.startswith("/"):
            raise BoxError("模板路径必须在固件目录内")
        base = path.resolve().parent
        path = (base / rel).resolve()
        if not path.is_relative_to(base):
            raise BoxError("模板路径越界")
    with path.open("rb") as f:
        geometry = f.read(4096)
        if geometry[:4] != b"gDla":
            geometry = f.read(4096)
            if geometry != f.read(4096):
                raise BoxError("Super 两份几何信息不一致")
        if len(geometry) != 4096 or geometry[:4] != b"gDla":
            raise BoxError("请选择原厂 super_meta 或未压缩的 LP 镜像")
        length = struct.unpack_from("<I", geometry, 4)[0]
        if not 52 <= length <= 4096:
            raise BoxError("LP geometry 长度无效")
        _check(bytearray(geometry[:length]), 8)
        maximum, slots, block = struct.unpack_from("<III", geometry, 40)
        if not (
            512 <= maximum <= 4 << 20
            and maximum % 512 == 0
            and 1 <= slots <= 4
            and block in (4096, 8192, 16384)
        ):
            raise BoxError("不支持的 LP 槽位、块大小或元数据容量")
        buf = f.read(maximum)
    if len(buf) < 128:
        raise BoxError("LP 模板不完整")
    magic, major, minor, length = struct.unpack_from("<IHHI", buf)
    if (
        magic != 0x414C5030
        or major != 10
        or minor > 2
        or length != (256 if minor == 2 else 128)
    ):
        raise BoxError("不支持的 LP 版本或头长度")
    header = bytearray(buf[:length])
    _check(header, 12)
    n = struct.unpack_from("<I", header, 44)[0]
    tables = buf[length : length + n]
    if len(tables) != n or hashlib.sha256(tables).digest() != header[48:80]:
        raise BoxError("LP 表校验失败")
    cursor = 0
    entries = []
    for i, width in enumerate((52, 24, 48, 64)):
        offset, count, stride = struct.unpack_from("<III", header, 80 + 12 * i)
        if offset != cursor or stride != width or offset + count * width > n:
            raise BoxError("LP 表布局无效")
        cursor += count * width
        entries.append(tables[offset:cursor])
    groups, device = entries[2:]
    default = [
        groups[i : i + 48]
        for i in range(0, len(groups), 48)
        if groups[i : i + 36].rstrip(b"\0") == b"default"
    ]
    if (
        cursor != n
        or len(default) != 1
        or len(device) != 64
        or device[24:60].rstrip(b"\0") != b"super"
    ):
        raise BoxError("要求单一 super 块设备和唯一 default 组")
    first, alignment, offset, size = struct.unpack_from("<QIIQ", device)
    reserved = 12288 + 2 * maximum * slots
    if (
        not reserved <= first * 512 < size
        or size % block
        or (alignment and (first * 512 - offset) % alignment)
        or (declared and declared != size)
    ):
        raise BoxError("Super 容量或首扇区与模板不一致")
    tables = default[0] + device
    header[12:44] = bytes(32)
    struct.pack_into("<I", header, 44, len(tables))
    header[48:80] = hashlib.sha256(tables).digest()
    struct.pack_into("<12I", header, 80, 0, 0, 52, 0, 0, 24, 0, 1, 48, 48, 1, 64)
    header[12:44] = hashlib.sha256(header).digest()
    metadata = bytes(header) + tables
    image = bytes(4096) + geometry * 2 + metadata.ljust(maximum, b"\0") * (slots * 2)
    return EmptySuper(size, slots, image)


def write(plan, serial, product, log):
    with tempfile.TemporaryDirectory(dir=tools.TMP_DIR) as tmp:
        path = Path(tmp) / "empty_super.img"
        path.write_bytes(plan.image)
        if build(path) != plan or path.read_bytes() != plan.image:
            raise BoxError("生成的 Super 镜像复验失败")
        if not product or check_bootloader(serial, log) != product:
            raise BoxError("Bootloader 机型代号与确认值不一致")
        if flash.getvar(serial, "is-userspace").lower() not in ("no", "false", "0"):
            raise BoxError("无法确认处于 Bootloader")
        if flash.getvar(serial, "snapshot-update-status").lower() not in ("", "none"):
            raise BoxError("有未完成的 OTA 快照")
        value = flash.getvar(serial, "partition-size:super")
        if not value or int(value, 0) != plan.size:
            raise BoxError(
                f"Super 容量不匹配：设备 {value or '未知'}，模板 {plan.size}"
            )
        out = run(
            [tools.fastboot(), "-s", serial, "flash", "super", path],
            log=log,
            timeout=300,
            on_line=lambda _: None,
        )
        if not re.search(r"Writing 'super'\s+OKAY", out) or "FAILED" in out:
            raise BoxError("未获得 Super 写入成功确认，请检查日志")
        log("已写入空 Super。请继续刷入匹配的完整系统，切勿直接重启系统。")
