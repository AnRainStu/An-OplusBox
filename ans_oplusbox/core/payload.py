"""payload.bin 解析与解包（纯 Python，流式 + 多线程）。

只支持全量包里的 REPLACE / REPLACE_XZ / REPLACE_BZ / ZERO / DISCARD；
差分包（BSDIFF / SOURCE_COPY 等）需要原厂镜像做基准，直接报错。
"""

from __future__ import annotations

import bz2
import lzma
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from .proc import BoxError

BLOCK = 4096


# ---------- 最小 protobuf 解析 ----------


def _varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7


def _fields(buf: bytes):
    pos = 0
    while pos < len(buf):
        key, pos = _varint(buf, pos)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, pos = _varint(buf, pos)
        elif wire == 2:
            length, pos = _varint(buf, pos)
            value = buf[pos : pos + length]
            pos += length
        elif wire == 5:
            value = buf[pos : pos + 4]
            pos += 4
        elif wire == 1:
            value = buf[pos : pos + 8]
            pos += 8
        else:
            raise BoxError(f"payload 元数据损坏（wire type {wire}）")
        yield number, value


@dataclass
class Op:
    type: int
    data_offset: int = 0
    data_length: int = 0
    dst_extents: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class Partition:
    name: str
    size: int = 0
    ops: list[Op] = field(default_factory=list)


OP_REPLACE = 0
OP_REPLACE_BZ = 1
OP_ZERO = 6
OP_DISCARD = 7
OP_REPLACE_XZ = 8


def _extent(buf: bytes) -> tuple[int, int]:
    start = count = 0
    for number, value in _fields(buf):
        if number == 1:
            start = value
        elif number == 2:
            count = value
    return start, count


def _op(buf: bytes) -> Op:
    op = Op(type=-1)
    for number, value in _fields(buf):
        if number == 1:
            op.type = value
        elif number == 2:
            op.data_offset = value
        elif number == 3:
            op.data_length = value
        elif number == 6:
            op.dst_extents.append(_extent(value))
    return op


def _partition(buf: bytes) -> Partition:
    part = Partition(name="")
    for number, value in _fields(buf):
        if number == 1:
            part.name = value.decode()
        elif number == 7:  # new_partition_info
            for n2, v2 in _fields(value):
                if n2 == 1:
                    part.size = v2
        elif number == 8:
            part.ops.append(_op(value))
    return part


def parse_manifest(buf: bytes) -> list[Partition]:
    partitions = []
    for number, value in _fields(buf):
        if number == 13:
            partitions.append(_partition(value))
    return partitions


# ---------- 定位 manifest / 数据区 ----------

MAX_SIGNATURE = 1 << 20


def _manifest_at(handle, start: int, size: int) -> list[Partition] | None:
    handle.seek(start)
    blob = handle.read(size)
    if len(blob) < size:
        return None
    try:
        partitions = parse_manifest(blob)
    except BoxError:
        return None
    return partitions or None


def _probe_data(handle, partitions: list[Partition], data_start: int) -> bool:
    """用第一个压缩操作的数据头校验 data_start 是否指对。"""
    for part in partitions:
        for op in part.ops:
            if op.type not in (OP_REPLACE_XZ, OP_REPLACE_BZ):
                continue
            handle.seek(data_start + op.data_offset)
            head = handle.read(6)
            if op.type == OP_REPLACE_XZ:
                return head.startswith(b"\xfd7zXZ\x00")
            return head.startswith(b"BZh")
    return False


def locate(handle) -> tuple[list[Partition], int]:
    """找到 manifest 与数据区起点。

    标准布局是 header(20) + manifest + 4 字节签名长度 + 签名 + 数据；
    有些 OEM / 自编译 ROM 会把签名长度放在 manifest 之前（header 实际 24 字节），
    所以这里按候选位置试解析，再用数据头验证。
    """
    handle.seek(0)
    header = handle.read(24)
    if header[:4] != b"CrAU":
        raise BoxError("不是 payload.bin（缺少 CrAU 头）")
    version = int.from_bytes(header[4:12], "big")
    if version != 2:
        raise BoxError(f"不支持的 payload 版本 {version}")
    manifest_len = int.from_bytes(header[12:20], "big")
    before = int.from_bytes(header[20:24], "big") if len(header) >= 24 else 0

    starts = [20, 24, *[offset for offset in range(21, 85) if offset not in (20, 24)]]
    for start in starts:
        partitions = _manifest_at(handle, start, manifest_len)
        if not partitions:
            continue
        end = start + manifest_len
        handle.seek(end)
        tail = handle.read(4)
        after = int.from_bytes(tail, "big") if len(tail) == 4 else 0

        candidates = []
        if start == 24 and 0 < before <= MAX_SIGNATURE:
            candidates.append(end + before)
        if 0 < after <= MAX_SIGNATURE:
            candidates.append(end + 4 + after)
        candidates += [end + 4, end]

        for data_start in candidates:
            if _probe_data(handle, partitions, data_start):
                return partitions, data_start
        if not any(
            op.type in (OP_REPLACE_XZ, OP_REPLACE_BZ)
            for part in partitions
            for op in part.ops
        ):
            return partitions, candidates[0]

    raise BoxError("payload 元数据损坏（找不到有效的 manifest / 数据区）")


# ---------- 解包 ----------


def _decompress(op: Op, raw: bytes) -> bytes:
    if op.type == OP_REPLACE:
        return raw
    if op.type == OP_REPLACE_XZ:
        return lzma.decompress(raw)
    if op.type == OP_REPLACE_BZ:
        return bz2.decompress(raw)
    raise BoxError(f"不支持的差分包操作类型 {op.type}（需要原厂镜像做基准）")


def _extract_one(
    path: Path,
    data_start: int,
    part: Partition,
    outdir: Path,
    log,
    cancel,
    tick,
) -> Path:
    target = outdir / f"{part.name}.img"
    log(f"解包 {part.name} …")
    with open(path, "rb") as src, open(target, "wb") as out:
        out.truncate(part.size)
        for op in part.ops:
            if cancel():
                raise BoxError("已取消")
            if op.type in (OP_ZERO, OP_DISCARD):
                tick(part.name)
                continue
            src.seek(data_start + op.data_offset)
            data = _decompress(op, src.read(op.data_length))
            pos = 0
            for start_block, blocks in op.dst_extents:
                length = min(blocks * BLOCK, len(data) - pos)
                if length <= 0:
                    break
                out.seek(start_block * BLOCK)
                out.write(data[pos : pos + length])
                pos += length
            tick(part.name)
    log(f"  → {target} ({target.stat().st_size / 1048576:.1f} MB)")
    return target


def extract(
    path: Path,
    outdir: Path,
    names: set[str] | None = None,
    log=print,
    cancel=lambda: False,
    progress=None,
    workers: int = 4,
) -> list[Path]:
    """把 payload.bin 里的分区释放成 <outdir>/<分区>.img，流式读取、多线程解压。"""
    outdir.mkdir(parents=True, exist_ok=True)
    with open(path, "rb") as handle:
        partitions, data_start = locate(handle)

    targets = [part for part in partitions if not names or part.name in names]
    if not targets:
        raise BoxError("没有匹配的分区")

    total = sum(len(part.ops) for part in targets) or len(targets)
    lock = threading.Lock()
    done = 0

    def tick(name: str):
        nonlocal done
        with lock:
            done += 1
            current = done
        if progress:
            progress(current, total, name)

    if progress:
        progress(0, total, targets[0].name)

    def job(part: Partition) -> Path:
        return _extract_one(path, data_start, part, outdir, log, cancel, tick)

    written: list[Path] = []
    futures = []
    if workers > 1 and len(targets) > 1:
        pool = ThreadPoolExecutor(max_workers=min(workers, len(targets)))
        try:
            futures = [pool.submit(job, part) for part in targets]
            for future in as_completed(futures):
                written.append(future.result())
        except Exception:
            for future in futures:
                future.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        pool.shutdown(wait=True)
    else:
        for part in targets:
            written.append(job(part))

    if progress:
        progress(total, total, "解包完成")
    return sorted(written)
