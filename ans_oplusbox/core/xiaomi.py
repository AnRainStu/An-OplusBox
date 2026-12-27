"""只读取小米线刷脚本里的已知操作，绝不执行包里的程序或脚本。"""

from __future__ import annotations

import re
import shutil
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import flash, tools
from .flash import check_bootloader
from .proc import BoxError, run


@dataclass(frozen=True)
class Action:
    operation: str
    partition: str
    filename: str = ""
    size: int = 0
    stamp: int | None = None


@dataclass(frozen=True)
class Plan:
    source: Path
    script: str
    product: str
    anti: int | None
    actions: tuple[Action, ...]
    stamp: int


def _files(source, names):
    scripts, sizes, versions = {}, {}, {}
    if source.is_dir():
        for name in names:
            path = source / name
            if (
                path.is_file()
                and not path.is_symlink()
                and path.stat().st_size <= 512_000
            ):
                scripts[name] = path.read_bytes()
        folder = source / "images"
        if folder.is_symlink():
            raise BoxError("images 不能是符号链接")
        for path in folder.iterdir():
            if path.is_file() and not path.is_symlink():
                sizes["images/" + path.name] = path.stat().st_size
                if path.name == "anti_version.txt" and path.stat().st_size <= 128:
                    versions["images/anti_version.txt"] = path.read_bytes()
    else:
        with tarfile.open(source, "r|gz") as tar:
            for item in tar:
                path = PurePosixPath(item.name)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or not (item.isfile() or item.isdir())
                ):
                    raise BoxError(f"线刷包包含不安全路径：{item.name}")
                if not item.isfile():
                    continue
                key = str(path)
                if key in sizes or len(sizes) >= 20000:
                    raise BoxError("线刷包文件重复或数量超限")
                sizes[key] = item.size
                if path.name in names and item.size <= 512_000:
                    scripts[key] = tar.extractfile(item).read()
                if path.name == "anti_version.txt" and item.size <= 128:
                    versions[key] = tar.extractfile(item).read()
    return scripts, sizes, versions


def scan(source: Path, wipe=False) -> Plan:
    source = source.resolve()
    stem = "flash_all" if wipe else "flash_all_except_storage"
    names = (stem + ".sh", stem + ".bat")
    stamp = source.stat().st_mtime_ns
    scripts, sizes, versions = _files(source, names)
    if not scripts or len({PurePosixPath(k).parent for k in scripts}) != 1:
        raise BoxError(f"请选择含唯一 {stem}.sh 或 .bat 的线刷包根目录或 TGZ")
    script = min(scripts, key=lambda k: names.index(PurePosixPath(k).name))
    root = PurePosixPath(script).parent
    actions = []
    product = None
    anti = None
    needs_anti = False
    for raw in scripts[script].decode("utf-8-sig", errors="replace").splitlines():
        line = raw.strip().lstrip("@").strip()
        if not line or line.lower().startswith(("#", "::", "rem ")):
            continue
        if m := re.fullmatch(
            r"(?:set\s+)?CURRENT_ANTI_VER\s*=\s*(\d+)", line, re.IGNORECASE
        ):
            if anti is not None and anti != int(m[1]):
                raise BoxError("固件声明了多个防回滚版本")
            anti = int(m[1])
            continue
        if "getvar product" in line.lower():
            m = re.search(
                r"product:\s*\*?([a-zA-Z0-9_-]+)(?=[\"'$ \t]|$)", line, re.IGNORECASE
            )
            if not m or product and product != m[1]:
                raise BoxError("无法确定唯一的固件机型")
            product = m[1]
            continue
        if "getvar anti" in line.lower():
            needs_anti = True
            continue
        if "fastboot" not in line.lower():
            continue
        command = re.sub(
            r"^fastboot(?:\.exe)?\s+(?:[$%]\*\s+)?", "", line, flags=re.IGNORECASE
        )
        command = re.split(r"\s*(?:\|\||&&)", command, maxsplit=1)[0].strip()
        if command.lower() == "reboot":
            continue
        if m := re.fullmatch(
            r"erase\s+(boot|cache|userdata|metadata|sec)", command, re.IGNORECASE
        ):
            action = Action("erase", m[1])
        elif m := re.fullmatch(
            r'flash\s+([\w.-]+)\s+"?(?:`dirname \$0`/|%~dp0[\\/]?|\./)?images[\\/]([a-zA-Z0-9_][a-zA-Z0-9_.-]*)"?',
            command,
            re.IGNORECASE | re.ASCII,
        ):
            part, filename = m.groups()
            size = sizes.get(str(root / "images" / filename), 0)
            if (
                not size
                or not part[0].isalnum()
                or part.lower().startswith(
                    ("frp", "devinfo", "persist", "modemst", "config", "keystore")
                )
            ):
                raise BoxError(f"文件缺失、为空或分区受保护：{part} / {filename}")
            stamp_ns = (
                (source / "images" / filename).stat().st_mtime_ns
                if source.is_dir()
                else None
            )
            action = Action("flash", part, filename, size, stamp_ns)
        else:
            raise BoxError(f"不支持的 fastboot 指令：{line[:100]}")
        if not wipe and action.partition.lower().split("_")[0] in (
            "userdata",
            "metadata",
        ):
            raise BoxError("保留数据脚本包含用户数据写入，已停止")
        actions.append(action)
    if not product or not any(a.size for a in actions):
        raise BoxError("线刷脚本缺少机型或有效写入操作")
    key = str(root / "images" / "anti_version.txt")
    if key in sizes:
        version = versions.get(key, b"").strip()
        if not version.isdigit() or (anti is not None and anti != int(version)):
            raise BoxError("固件 anti_version.txt 无效或与脚本不一致")
        anti = int(version)
    if needs_anti and anti is None:
        raise BoxError("脚本要求防回滚检查，但未识别固件版本")
    return Plan(source, script, product, anti, tuple(actions), stamp)


def _prepare(plan, selected, tmp, log):
    source = plan.source
    if source.stat().st_mtime_ns != plan.stamp:
        raise BoxError("线刷包已变化，请重新载入")
    required = {a.filename: a.size for a in selected if a.filename}
    if source.is_dir():
        folder = source / "images"
        if (
            folder.is_symlink()
            or scan(source, PurePosixPath(plan.script).stem == "flash_all") != plan
        ):
            raise BoxError("线刷脚本或镜像已变化，请重新载入")
    else:
        folder = tmp
        if shutil.disk_usage(tmp).free < sum(required.values()) + (128 << 20):
            raise BoxError("临时目录空间不足，无法准备所选镜像")
        log("正在校验并提取所选镜像…")
        root = PurePosixPath(plan.script).parent / "images"
        with tarfile.open(source, "r|gz") as tar:
            for item in tar:
                path = PurePosixPath(item.name)
                if path.parent == root and path.name in required:
                    if not item.isfile() or item.size != required[path.name]:
                        raise BoxError("压缩包内容已变化")
                    with (tmp / path.name).open("xb") as out:
                        shutil.copyfileobj(tar.extractfile(item), out, 1 << 20)
    for name, size in required.items():
        path = folder / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
            raise BoxError(f"镜像已变化：{name}")
    return folder


def write(plan, selected, serial, reboot, log, progress, status):
    if not selected or any(i not in range(len(plan.actions)) for i in selected):
        raise BoxError("请选择有效分区")
    actions = [plan.actions[i] for i in sorted(selected)]
    if not any(
        a.size and a.partition not in ("crclist", "sparsecrclist") for a in actions
    ):
        raise BoxError("请至少选择一个镜像")
    boot = [a for a in actions if a.partition.lower() == "boot"]
    if boot and not boot[-1].size:
        raise BoxError("禁止只擦除 boot 而不写回")
    with tempfile.TemporaryDirectory(dir=tools.TMP_DIR) as temp:
        folder = _prepare(plan, actions, Path(temp), log)
        product = check_bootloader(serial, log)
        if product != plan.product:
            raise BoxError(f"设备 {product} 与固件 {plan.product} 不匹配")
        anti = flash.getvar(serial, "anti")
        if anti or plan.anti is not None:
            if not anti.isdecimal() or int(anti) > (plan.anti or 0):
                raise BoxError(
                    f"防回滚检查未通过：设备 {anti or '未知'} / 固件 {plan.anti}"
                )
        else:
            log("⚠ 设备与固件均未声明 anti，无法判断防回滚兼容性")
        cmd = [tools.fastboot(), "-s", serial]
        done, total = 0, sum(a.size for a in actions)
        for i, a in zip(sorted(selected), actions):
            args = [a.operation, a.partition]
            if a.size:
                args.append(str(folder / a.filename))
            label = " ".join(args[:2])
            step = flash.Step(label, args, image_bytes=a.size)
            progress(done, total, label)
            status(i, "执行中")
            try:
                run(
                    [*cmd, *args],
                    log=log,
                    timeout=1800,
                    on_line=flash._sparse_progress(step, done, total, progress),
                )
            except Exception:
                status(i, "失败")
                raise
            done += a.size
            status(i, "完成")
            progress(done, total, label)
        if reboot:
            run([*cmd, "reboot"], log=log, timeout=30)
