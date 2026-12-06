"""文件管理：ADB 浏览/传文件，MTP 已挂载卷。"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from . import device as dev
from .proc import BoxError


@dataclass
class Entry:
    name: str
    is_dir: bool
    size: str = ""


def _parse_ls_line(line: str):
    match = re.match(r"^([dlbcps-]\S*)\s+\d+\s+\S+\s+\S+\s+(\d+)\s+(.*)$", line)
    if not match:
        return None
    mode, size, rest = match.groups()
    tokens = rest.split()
    if not tokens:
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}$", tokens[0]):
        skip = 2
    else:
        skip = 3
    name = " ".join(tokens[skip:])
    if " -> " in name:
        name = name.split(" -> ", 1)[0]
    if not name or name in (".", ".."):
        return None
    return Entry(name, mode.startswith("d"), size)


def listdir(serial: str, path: str) -> list[Entry]:
    target = path if path.endswith("/") else path + "/"
    out = dev.adb("shell", "ls", "-lA", target, serial=serial, quiet=True)
    entries = []
    for line in out.splitlines():
        entry = _parse_ls_line(line)
        if entry:
            entries.append(entry)
    return sorted(entries, key=lambda e: (not e.is_dir, e.name.lower()))


def pull(serial: str, remote: str, local: Path, log=print) -> None:
    dev.adb("pull", remote, str(local), serial=serial, log=log)


def push(serial: str, local: Path, remote: str, log=print) -> None:
    dev.adb("push", str(local), remote, serial=serial, log=log)


def mkdir(serial: str, path: str) -> None:
    dev.adb("shell", "mkdir", "-p", path, serial=serial)


def remove(serial: str, path: str) -> None:
    dev.adb("shell", "rm", "-rf", path, serial=serial)


def mtp_mounts() -> list[Path]:
    """已挂载的 MTP 卷：Linux 走 gvfs，macOS 看 /Volumes，Windows 交给资源管理器。"""
    if sys.platform == "win32":
        return []
    roots: list[Path] = []
    if sys.platform != "darwin":
        run_dir = Path("/run/user") / str(os.getuid()) / "gvfs"
        if run_dir.is_dir():
            roots += [p for p in run_dir.iterdir() if p.name.startswith("mtp")]
    volumes = Path("/Volumes")
    if volumes.is_dir():
        roots += [p for p in volumes.iterdir() if p.is_dir() and not p.is_symlink()]
    return roots


def open_in_manager(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(path))
    elif sys.platform == "darwin":
        os.system(f'open "{path}"')
    else:
        os.system(f'xdg-open "{path}"')


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def local_listdir(path: Path) -> list[Entry]:
    path = Path(path).expanduser()
    if not path.is_dir():
        raise BoxError(f"本地目录不存在：{path}")
    entries = []
    for item in path.iterdir():
        if item.name.startswith("."):
            continue
        try:
            is_dir = item.is_dir()
            size = "" if is_dir else human_size(item.stat().st_size)
        except OSError:
            is_dir, size = False, "?"
        entries.append(Entry(item.name, is_dir, size))
    return sorted(entries, key=lambda e: (not e.is_dir, e.name.lower()))
