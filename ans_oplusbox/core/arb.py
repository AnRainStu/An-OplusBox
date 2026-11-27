"""ARB（防回滚熔断）检测：解析 xbl_config 的 OEM Metadata。

算法与 koaaN/arbextract 一致：ELF64 里最后一个非空 PT_NULL 段是 HASH 段，
其中的 Hash Table Segment Header 之后是 OEM Metadata（major / minor / ARB index）。
"""

from __future__ import annotations

import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import device as dev
from . import tools
from .proc import BoxError


@dataclass
class ArbInfo:
    major: int
    minor: int
    index: int
    source: str = ""

    @property
    def fused(self) -> bool:
        return self.index > 0

    @property
    def text(self) -> str:
        state = f"已熔断（ARB {self.index}）" if self.fused else "未熔断（ARB 0）"
        return f"Major {self.major} / Minor {self.minor} / {state}"


def _u16(data: bytes, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def _u64(data: bytes, offset: int) -> int:
    return struct.unpack_from("<Q", data, offset)[0]


def parse_xbl_config(data: bytes, source: str = "") -> ArbInfo:
    if len(data) < 64 or data[:4] != b"\x7fELF":
        raise BoxError("不是有效的 xbl_config（缺少 ELF 头）")
    if data[4] != 2:
        raise BoxError("xbl_config 不是 ELF64")
    if data[5] != 1:
        raise BoxError("xbl_config 不是小端 ELF")

    phoff = _u64(data, 0x20)
    phentsize = _u16(data, 0x36)
    phnum = _u16(data, 0x38)
    if phentsize < 56 or not phnum:
        raise BoxError("ELF 程序头信息无效")

    hash_offset = hash_size = 0
    for index in range(phnum - 1, -1, -1):
        entry = phoff + index * phentsize
        if entry + 56 > len(data):
            raise BoxError("ELF 程序头超出文件范围")
        if _u32(data, entry) == 0 and _u64(data, entry + 0x20) > 0:
            hash_offset = _u64(data, entry + 0x08)
            hash_size = _u64(data, entry + 0x20)
            break
    if not hash_size:
        raise BoxError("xbl_config 里没有 HASH 段")
    if hash_offset + hash_size > len(data):
        raise BoxError("HASH 段超出文件范围")

    segment = data[hash_offset : hash_offset + hash_size]
    header = -1
    common = qti = 0
    for offset in range(0, min(0x1000, len(segment) - 36 + 1), 4):
        version = _u32(segment, offset)
        common_size = _u32(segment, offset + 4)
        qti_size = _u32(segment, offset + 8)
        oem_size = _u32(segment, offset + 12)
        table_size = _u32(segment, offset + 16)
        if not 1 <= version <= 10:
            continue
        if common_size > 0x1000 or not 12 <= oem_size <= 0x4000 or table_size > 0x4000:
            continue
        if offset + 36 + common_size + qti_size + oem_size > len(segment):
            continue
        header, common, qti = offset, common_size, qti_size
        break
    if header < 0:
        raise BoxError("xbl_config 里没有 Hash Table Segment Header")

    oem_offset = header + 36 + common + qti
    if oem_offset + 12 > len(segment):
        raise BoxError("OEM Metadata 超出范围")
    major, minor, arb = struct.unpack_from("<3I", segment, oem_offset)
    return ArbInfo(major, minor, arb, source or "xbl_config")


def parse_file(path: Path) -> ArbInfo:
    return parse_xbl_config(Path(path).read_bytes(), Path(path).name)


def firmware_images(folder: Path) -> list[ArbInfo]:
    """固件目录（payload 解包后的 images）里的 xbl_config。"""
    folder = Path(folder)
    found = []
    for path in sorted(folder.glob("xbl_config*.img")):
        found.append(parse_file(path))
    if not found:
        raise BoxError(f"{folder} 里没有 xbl_config*.img")
    return found


def _has_root(serial: str) -> bool:
    if "uid=0" in dev.adb("shell", "id", serial=serial, quiet=True):
        return True
    return "uid=0" in dev.adb("shell", "su", "-c", "id", serial=serial, quiet=True)


def _read_partition(serial: str, path: str) -> bytes:
    as_root = "uid=0" not in dev.adb("shell", "id", serial=serial, quiet=True)
    command = f"dd if={path} bs=4096 2>/dev/null"
    proc = subprocess.run(
        [
            tools.adb(),
            "-s",
            serial,
            "exec-out",
            f"su -c '{command}'" if as_root else command,
        ],
        check=False,
        capture_output=True,
        timeout=120,
    )
    if proc.returncode or len(proc.stdout) < 64:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise BoxError(f"读取 {path} 失败{('：' + detail[-1]) if detail else ''}")
    return proc.stdout


def detect_device(serial: str, log=print) -> ArbInfo:
    names = dev.adb(
        "shell", "ls", "/dev/block/by-name", serial=serial, quiet=True
    ).split()
    if not names:
        names = dev.adb(
            "shell", "ls", "/dev/block/bootdevice/by-name", serial=serial, quiet=True
        ).split()
    if "lk" in names or "lk_a" in names:
        raise BoxError("联发科（天玑）设备没有 Qualcomm 的 ARB 熔断机制")

    if not _has_root(serial):
        raise BoxError(
            "读取 xbl_config 需要 ROOT：请在 Root 管理器里给 shell 授权，或直接看固件镜像"
        )

    slot = (
        dev.adb("shell", "getprop", "ro.boot.slot_suffix", serial=serial, quiet=True)
        .strip()
        .strip("_")
    )
    slot = (
        slot
        or dev.adb(
            "shell", "getprop", "ro.boot.slot", serial=serial, quiet=True
        ).strip()
    )
    slot = slot[-1].lower() if slot else "a"
    name = f"xbl_config_{slot}"
    if name not in names:
        raise BoxError(f"设备上没有 {name} 分区")
    log(f"回读 {name}（槽位 {slot}）…")

    for root in ("/dev/block/by-name", "/dev/block/bootdevice/by-name"):
        try:
            data = _read_partition(serial, f"{root}/{name}")
        except BoxError:
            continue
        return parse_xbl_config(data, name)
    raise BoxError(f"无法读取 {name}")


def compare(firmware: ArbInfo, device: ArbInfo) -> tuple[str, str]:
    """返回 (等级, 说明)，等级用于界面配色。"""
    if firmware.index < device.index:
        return (
            "error",
            f"危险：固件 ARB {firmware.index} 低于设备熔断等级 {device.index}，刷入会触发熔断、开不了机。",
        )
    if firmware.index == device.index:
        return "success", f"安全：固件与设备 ARB 等级一致（{firmware.index}）。"
    return (
        "warning",
        f"可刷，但会把熔断等级从 {device.index} 升到 {firmware.index}，之后无法再降级到低 ARB 固件。",
    )
