"""boot / init_boot / vendor_boot 解包（纯 Python）。"""

from __future__ import annotations

import bz2
import gzip
import lzma
import os
import shutil
import stat
import struct
import subprocess
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from .proc import BoxError

BOOT_MAGIC = b"ANDROID!"
VENDOR_MAGIC = b"VNDRBOOT"
CPIO_ALIGN = 4


def u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def align(value: int, page: int) -> int:
    return (value + page - 1) // page * page


def _ramdisk(payload: bytes, outdir: Path, log=print) -> str:
    """释放 ramdisk，返回识别到的压缩格式。"""
    kind = "raw"
    if payload[:2] == b"\x1f\x8b":
        kind, data = "gzip", gzip.decompress(payload)
    elif payload[:6] == b"\xfd7zXZ\x00":
        kind, data = "xz", lzma.decompress(payload)
    elif payload[:4] == b"\x28\xb5\x2f\xfd":
        if sys.version_info >= (3, 14):
            from compression import zstd

            kind, data = "zstd", zstd.decompress(payload)
        else:
            raise BoxError("ramdisk 是 zstd 压缩，需要 Python 3.14+")
    elif payload[:3] == b"BZh":
        kind, data = "bzip2", bz2.decompress(payload)
    elif payload[:4] in (b"\x02\x21\x4c\x18", b"\x04\x22\x4d\x18"):
        lz4 = shutil.which("lz4")
        if not lz4:
            raise BoxError("ramdisk 是 lz4 压缩，请先安装 lz4 命令")
        proc = subprocess.run(
            [lz4, "-dc"], check=False, input=payload, capture_output=True
        )
        if proc.returncode:
            raise BoxError("lz4 解压失败（可能是 legacy 格式）")
        kind, data = "lz4", proc.stdout
    else:
        data = payload

    if data[:6] != b"070701":
        (outdir / "ramdisk.cpio").write_bytes(data)
        log(f"ramdisk 不是 cpio（{kind}），已原样保存")
        return kind

    (outdir / "ramdisk.cpio").write_bytes(data)
    _cpio(data, outdir / "ramdisk")
    return kind


def _cpio(data: bytes, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    pos = 0
    while pos + 110 <= len(data) and data[pos : pos + 6] == b"070701":
        header = data[pos + 6 : pos + 110]
        try:
            namesize = int(header[88:96], 16)
            filesize = int(header[48:56], 16)
            mode = int(header[8:16], 16)
        except ValueError as exc:
            raise BoxError("cpio 头损坏") from exc
        name_end = pos + 110 + namesize
        name = data[pos + 110 : name_end - 1].decode("utf-8", "replace")
        body_start = align(name_end, CPIO_ALIGN)
        body = data[body_start : body_start + filesize]
        pos = align(body_start + filesize, CPIO_ALIGN)
        if name == "TRAILER!!!":
            break
        target = dest / name.lstrip("./")
        if stat.S_ISDIR(mode):
            target.mkdir(parents=True, exist_ok=True)
        elif stat.S_ISLNK(mode):
            target.unlink(missing_ok=True)
            os.symlink(body.decode("utf-8", "replace"), target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            target.chmod((mode & 0o777) or 0o644)


def _boot(data: bytes, outdir: Path, log) -> dict:
    version = u32(data, 40)
    if version >= 3:
        kernel_size, ramdisk_size = u32(data, 8), u32(data, 12)
        header_size = u32(data, 20)
        cmdline = data[44 : 44 + 1536].split(b"\x00", 1)[0].decode("utf-8", "replace")
        page = 4096
    else:
        page = u32(data, 36) or 4096
        kernel_size, ramdisk_size, second_size = (
            u32(data, 8),
            u32(data, 16),
            u32(data, 24),
        )
        header_size = 0
        cmdline = data[64 : 64 + 512].split(b"\x00", 1)[0].decode("utf-8", "replace")

    offset = align(header_size or 1632, page)
    (outdir / "kernel").write_bytes(data[offset : offset + kernel_size])
    offset = align(offset + kernel_size, page)
    ramdisk = data[offset : offset + ramdisk_size]
    if ramdisk:
        kind = _ramdisk(ramdisk, outdir, log)
    else:
        kind = "无"
    summary = {
        "格式": f"Android boot v{version}",
        "内核": f"{kernel_size / 1048576:.1f} MB",
        "ramdisk": f"{ramdisk_size / 1024:.0f} KB（{kind}）",
        "cmdline": cmdline or "-",
    }
    if version < 3 and second_size:
        offset = align(offset + ramdisk_size, page)
        (outdir / "second").write_bytes(data[offset : offset + second_size])
        summary["second"] = f"{second_size / 1024:.0f} KB"
    return summary


def _vendor(data: bytes, outdir: Path, log) -> dict:
    version, page = u32(data, 8), u32(data, 12) or 4096
    ramdisk_size = u32(data, 24)
    cmdline = data[28 : 28 + 2048].split(b"\x00", 1)[0].decode("utf-8", "replace")
    header_size = u32(data, 2096) or 2112
    dtb_size = u32(data, 2100)
    offset = align(header_size, page)
    ramdisk = data[offset : offset + ramdisk_size]
    kind = _ramdisk(ramdisk, outdir, log) if ramdisk else "无"
    summary = {
        "格式": f"vendor_boot v{version}",
        "ramdisk": f"{ramdisk_size / 1024:.0f} KB（{kind}）",
        "cmdline": cmdline or "-",
    }
    if dtb_size:
        offset = align(offset + ramdisk_size, page)
        (outdir / "dtb").write_bytes(data[offset : offset + dtb_size])
        summary["dtb"] = f"{dtb_size / 1024:.0f} KB"
    return summary


def _zip(
    path: Path, outdir: Path, log, names: set[str] | None = None, progress=None
) -> dict:
    """把 OTA ZIP 中的 payload.bin 解成分区镜像。"""
    from . import payload

    with zipfile.ZipFile(path) as zf:
        entries = [entry for entry in zf.infolist() if not entry.is_dir()]
        payloads = [
            entry for entry in entries if Path(entry.filename).name == "payload.bin"
        ]
        if len(payloads) > 1:
            raise BoxError("OTA ZIP 中有多个 payload.bin，无法确定要解包的文件")
        if payloads:
            images_dir = outdir / "images"
            log(f"从 OTA ZIP 提取 {payloads[0].filename} …")
            with TemporaryDirectory(dir=outdir) as tmp:
                target = Path(tmp) / "payload.bin"
                with zf.open(payloads[0]) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                log("开始将 payload.bin 解成分区镜像 …")
                images = payload.extract(
                    target, images_dir, names=names, log=log, progress=progress
                )
            return {"格式": "OTA payload", "分区": len(images), "输出": str(images_dir)}
        boot = next(
            (entry for entry in entries if entry.filename.endswith("boot.img")), None
        )
        if boot:
            target = outdir / Path(boot.filename).name
            with zf.open(boot) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            return unpack(target, outdir / "boot", log)
    raise BoxError("zip 里没有 payload.bin 或 boot.img")


def unpack(
    path: Path, outdir: Path, log=print, names: set[str] | None = None, progress=None
) -> dict:
    path = Path(path)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    head = b""
    with path.open("rb") as f:
        head = f.read(8)
    if head[:4] == b"CrAU":
        from . import payload

        images = payload.extract(path, outdir, names=names, log=log, progress=progress)
        return {"格式": "payload.bin", "分区": len(images), "输出": str(outdir)}
    if head[:2] == b"PK":
        return _zip(path, outdir, log, names, progress)
    data = path.read_bytes()
    if data[:8] == BOOT_MAGIC:
        return _boot(data, outdir, log)
    if data[:8] == VENDOR_MAGIC:
        return _vendor(data, outdir, log)
    raise BoxError(
        "无法识别的镜像格式（支持 boot/init_boot/vendor_boot/payload.bin/OTA zip）"
    )
