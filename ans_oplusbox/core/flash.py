"""OPlus 线刷：镜像目录 → fastboot / fastbootd 刷写计划。"""

from __future__ import annotations

import re
import struct
import time
from dataclasses import dataclass
from pathlib import Path

from . import device as dev
from . import tools
from .proc import BoxError, reboot_command, run, run_quiet

LOGICAL_PARTITIONS = {
    "system",
    "system_ext",
    "system_dlkm",
    "vendor",
    "vendor_dlkm",
    "product",
    "odm",
    "odm_dlkm",
}
_SPARSE_SENT = re.compile(r"^Sending sparse '([^']+)' (\d+)/(\d+).*?\bOKAY\s*\[")
_CHUNK_WRITTEN = re.compile(r"^Writing '([^']+)'\s+OKAY\s*\[")


@dataclass
class Step:
    desc: str
    args: list[str]
    fastbootd: bool = False
    image_bytes: int = 0


def is_logical(name: str) -> bool:
    base = name[:-2] if name.endswith(("_a", "_b")) else name
    return base in LOGICAL_PARTITIONS or base.startswith(("my_", "mi_ext"))


def find_images(folder: Path) -> dict[str, Path]:
    images = {}
    for path in sorted(Path(folder).glob("*.img")):
        if path.is_file():
            images[path.stem] = path
    return images


def _expanded_size(path: Path, file_size: int) -> int:
    with path.open("rb") as source:
        header = source.read(28)
    if not header.startswith(b"\x3a\xff\x26\xed"):
        return file_size
    if len(header) == 28:
        _, version, _, file_header, chunk_header, block_size, blocks, chunks, _ = (
            struct.unpack("<I4H4I", header)
        )
        if (
            version == 1
            and file_header >= 28
            and chunk_header >= 12
            and block_size > 0
            and block_size % 4 == 0
            and blocks > 0
            and chunks > 0
            and file_header + chunk_header * chunks <= file_size
        ):
            return block_size * blocks
    raise BoxError(f"Android sparse 镜像头无效：{path.name}")


def build_plan(
    images: dict[str, Path],
    slot: str | None,
    wipe_data: bool = False,
    rebuild_logical: bool = False,
    other_slot: bool = False,
    *,
    slotted: set[str] | None = None,
    cows: tuple[str, ...] = (),
    device_logical: set[str] | None = None,
) -> list[Step]:
    if rebuild_logical and other_slot:
        raise BoxError("强力线刷和 AB 通刷不能同时启用")
    rebuild = rebuild_logical or other_slot
    if rebuild and slot not in {"a", "b"}:
        raise BoxError("无法确认当前槽位，已停止重建逻辑分区")
    target = slot
    if rebuild_logical:
        target = "a"
    elif other_slot:
        target = "b" if slot == "a" else "a"

    cleanup = [
        Step(f"清理 COW 快照分区 {name}", ["delete-logical-partition", name], True)
        for name in cows
    ]
    ordinary: list[Step] = []
    physical: list[Step] = []
    logical: list[Step] = []
    modem: list[Step] = []
    seen: set[str] = set()
    bases: dict[str, str] = {}
    for name, path in sorted(images.items(), key=lambda item: item[1].stat().st_size):
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
            raise BoxError(f"无效的分区镜像名：{name}")
        size = path.stat().st_size
        explicit = name.endswith(("_a", "_b"))
        base = name[:-2] if explicit else name
        prefix = []
        if base == "modem":
            destinations = [name] if explicit else ["modem_a", "modem_b"]
            group = modem
        elif is_logical(base):
            destinations = [f"{base}_{target}" if target and not explicit else name]
            group = logical
            bases[destinations[0]] = base
        else:
            destinations = [name]
            group = physical
            if not explicit and other_slot and slotted is not None and name in slotted:
                destinations = [f"{name}_a", f"{name}_b"]
            elif not explicit and target and not other_slot:
                prefix = ["--slot", target]
        for partition in destinations:
            destination = f"{partition}_{target}" if prefix else partition
            if destination in seen:
                raise BoxError(f"有多个镜像会写入 {destination}，请检查勾选项")
            if rebuild and group is logical and not partition.endswith(f"_{target}"):
                raise BoxError(f"{partition} 与重建目标槽位 {target.upper()} 不一致")
            seen.add(destination)
            step = Step(
                f"刷入 {name} → {partition}",
                [*prefix, "flash", partition, str(path)],
                group is not modem,
                size,
            )
            group.append(step)
            if group is not modem:
                ordinary.append(step)

    if logical and {"super", "super_a", "super_b"}.intersection(images):
        raise BoxError("请勿在同一任务中刷写 super 和单独的逻辑分区镜像")
    if rebuild:
        preparation: list[Step] = []
        switch = target != slot
        if switch:
            preparation.append(
                Step(f"切换活动槽位 → {target}", ["set_active", target], True)
            )
        # 先释放两槽空间，实际扩容交给 fastboot flash。
        for letter in ("a", "b"):
            for base in dict.fromkeys(bases.values()):
                part = f"{base}_{letter}"
                preparation.append(
                    Step(
                        f"删除逻辑分区 {part}", ["delete-logical-partition", part], True
                    )
                )
        # 类原生 ROM 不带 OPlus 的 my_* 镜像；残留分区会占住 super，必须让位。
        prepared = {
            f"{base}_{letter}" for base in bases.values() for letter in ("a", "b")
        }
        for name in sorted((device_logical or set()) - prepared - seen):
            if name.startswith(("my_", "mi_ext")):
                preparation.append(
                    Step(f"删除占位的 {name}", ["delete-logical-partition", name], True)
                )
        placeholder = "0" if other_slot else "40"
        for part in bases:
            preparation.append(
                Step(
                    f"创建逻辑分区占位 {part}",
                    ["create-logical-partition", part, placeholder],
                    True,
                )
            )
        for step in logical:
            part = step.args[-2]
            size = _expanded_size(Path(step.args[-1]), step.image_bytes)
            preparation.append(
                Step(
                    f"扩容逻辑分区 {part}",
                    ["resize-logical-partition", part, str(size)],
                    True,
                )
            )
        ordinary = (
            physical + preparation + logical if switch else preparation + ordinary
        )
    finish = (
        [Step("清除数据（userdata / metadata）", ["-w"], True)] if wipe_data else []
    )
    return cleanup + ordinary + modem + finish


def getvar(serial: str, key: str) -> str:
    # fastboot 把 getvar 结果写在 stderr
    out = run_quiet(
        [tools.fastboot(), "-s", serial, "getvar", key], timeout=15, stderr=True
    )
    for line in out.splitlines():
        line = line.strip().removeprefix("(bootloader)").lstrip()
        if line.lower().startswith(f"{key.lower()}:"):
            return line[len(key) + 1 :].strip()
    return ""


def is_fastbootd(serial: str) -> bool:
    value = getvar(serial, "is-userspace").lower()
    if value in ("yes", "true", "1"):
        return True
    if value in ("no", "false", "0"):
        return False
    # 有些 ROM 不实现 is-userspace，用动态分区探测
    return getvar(serial, "is-logical:system").lower() == "yes"


def wait_bootloader(timeout: int = 120, serial: str | None = None) -> str:
    """等回真正的 bootloader（fastbootd 不算）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for item in dev.fastboot_devices():
            if (serial is None or item.serial == serial) and not is_fastbootd(
                item.serial
            ):
                return item.serial
        time.sleep(1)
    raise BoxError("等待 bootloader 超时")


def check_bootloader(serial, log):
    if (
        not serial
        or to_bootloader(log, serial=serial) != serial
        or is_fastbootd(serial)
    ):
        raise BoxError("未进入指定设备的 Bootloader")
    if getvar(serial, "unlocked").lower() not in ("yes", "true", "1"):
        raise BoxError("无法确认 Bootloader 已解锁")
    product = getvar(serial, "product")
    if not product:
        raise BoxError("无法读取机型代号")
    return product


def to_bootloader(log=print, serial: str | None = None) -> str:
    devices = [
        d for d in dev.fastboot_devices() if serial is None or d.serial == serial
    ]
    if not devices:
        adb_devices = [
            d
            for d in dev.adb_devices()
            if d.state == "device" and (serial is None or d.serial == serial)
        ]
        if not adb_devices:
            raise BoxError("没有连接的设备（ADB 或 fastboot）")
        dev.adb("reboot", "bootloader", serial=adb_devices[0].serial, log=log)
        time.sleep(3)
        return wait_bootloader(serial=adb_devices[0].serial)

    serial = devices[0].serial
    if is_fastbootd(serial):
        log("设备当前在 FastbootD，切回 Bootloader …")
        reboot_command(
            [tools.fastboot(), "-s", serial, "reboot", "bootloader"], timeout=30
        )
        time.sleep(3)
        return wait_bootloader(serial=serial)
    return serial


def to_fastbootd(serial: str, log=print) -> str:
    if is_fastbootd(serial):
        return serial

    log("重启到 FastbootD …（设备重启期间不响应属于正常）")
    reboot_command([tools.fastboot(), "-s", serial, "reboot", "fastboot"], timeout=30)

    used_adb_fallback = False
    retried_bootloader = False
    deadline = time.time() + 180
    started = time.time()
    while time.time() < deadline:
        devices = [d for d in dev.fastboot_devices() if d.serial == serial]
        for item in devices:
            if is_fastbootd(item.serial):
                log(f"已进入 FastbootD：{item.serial}")
                return item.serial

        if devices and not retried_bootloader:
            retried_bootloader = True
            log("设备还在 bootloader，重试一次 fastboot reboot fastboot …")
            reboot_command(
                [tools.fastboot(), "-s", devices[0].serial, "reboot", "fastboot"],
                timeout=30,
            )

        if not devices and not used_adb_fallback:
            adb_devices = [
                d
                for d in dev.adb_devices()
                if d.state == "device" and d.serial == serial
            ]
            if adb_devices:
                used_adb_fallback = True
                log(
                    "没有出现 fastboot 设备，手机回到了系统；改用 adb reboot fastboot …"
                )
                try:
                    dev.adb("reboot", "fastboot", serial=adb_devices[0].serial, log=log)
                except BoxError as exc:
                    log(f"adb reboot fastboot 失败：{exc}")

        if time.time() - started > 20 and int(time.time() - started) % 20 == 0:
            log("仍在等待 FastbootD …")
        time.sleep(1.5)

    raise BoxError(
        "进入 FastbootD 超时：手机没有出现在 fastboot。可以回主页点「重启到 FastbootD」"
        "（adb 路径）后再试，或确认这个系统包含 FastbootD。"
    )


def set_active_slot(slot: str, log=print, serial=None) -> None:
    """切到指定启动槽位（会先进入 fastboot）。"""
    serial = to_bootloader(log, serial=serial)
    run([tools.fastboot(), "-s", serial, f"--set-active={slot}"], log=log, timeout=60)


def _sparse_progress(step: Step, done: int, size: int, progress):
    pending: tuple[str, int, int] | None = None
    reported = 0

    def on_line(line: str):
        nonlocal pending, reported
        sent = _SPARSE_SENT.match(line)
        if sent:
            partition, current, total = sent.groups()
            pending = partition, int(current), int(total)
        elif pending and (written := _CHUNK_WRITTEN.match(line)):
            partition, current, total = pending
            pending = None
            if written[1] != partition or not 0 < current < total:
                return
            # shortcut: Fastboot 不报告整镜像各块的总字节，按已写块比例估算进度。
            estimate = step.image_bytes * current // total
            if estimate > reported:
                reported = estimate
                progress(done + estimate, size, step.desc)

    return on_line


def flash_folder(
    folder: Path,
    slot_mode: str = "auto",
    wipe_data: bool = False,
    rebuild_logical: bool = False,
    other_slot: bool = False,
    reboot_after: bool = True,
    only: set[str] | None = None,
    log=print,
    progress=None,
    serial: str | None = None,
) -> None:
    images = find_images(folder)
    if only is not None:
        images = {name: path for name, path in images.items() if name in only}
        if not images:
            raise BoxError("没有勾选任何镜像")
        if only - images.keys():
            raise BoxError("所选镜像有文件已移除，请重新扫描镜像目录")
    if not images:
        raise BoxError(f"{folder} 里没有 .img")
    log(f"发现 {len(images)} 个镜像")

    devices = [
        d for d in dev.fastboot_devices() if serial is None or d.serial == serial
    ] or [
        item
        for item in dev.adb_devices()
        if item.state == "device" and (serial is None or serial == item.serial)
    ]
    if len(devices) != 1:
        raise BoxError("刷写前请只连接一台 ADB 或 fastboot 设备")
    serial = devices[0].serial
    if devices[0].mode == "adb":
        serial = to_bootloader(log, serial=serial)
    log(f"设备：{serial}")
    serial = to_fastbootd(serial, log)
    current_slot = getvar(serial, "current-slot").lower().lstrip("_")
    if current_slot not in {"a", "b"} or slot_mode not in {"auto", "a", "b"}:
        raise BoxError("无法确认 A/B 槽位，已停止刷写")
    log(f"当前槽位：{current_slot}")
    if getvar(serial, "unlocked").lower() == "no":
        raise BoxError("设备尚未解锁，已停止刷写")
    snapshot = getvar(serial, "snapshot-update-status").lower()
    if snapshot and snapshot != "none":
        raise BoxError(f"设备有未完成的 OTA 快照（{snapshot}），已停止刷写")

    partition_vars = dev.fastboot_getvars(serial)
    partition_names = [
        key.removeprefix("partition-size:")
        for key in partition_vars
        if key.startswith("partition-size:")
    ]
    if not partition_names:
        raise BoxError("无法读取 FastbootD 分区表，已停止刷写")
    cows = tuple(name for name in partition_names if name.endswith(("-cow", "_cow")))
    if cows and (
        snapshot != "none"
        or any(getvar(serial, f"is-logical:{name}") != "yes" for name in cows)
    ):
        raise BoxError("无法确认 COW 快照分区可清理，已停止刷写")

    slotted = set()
    if other_slot:
        for name in images:
            if is_logical(name) or name == "modem" or name.endswith(("_a", "_b")):
                continue
            status = partition_vars.get(f"has-slot:{name}") or getvar(
                serial, f"has-slot:{name}"
            )
            if status == "yes":
                slotted.add(name)
            elif status != "no":
                raise BoxError(f"无法确认 {name} 的槽位属性，已停止 AB 通刷")
    device_logical = set()
    if rebuild_logical or other_slot:
        for name in partition_names:
            if (
                name.startswith(("my_", "mi_ext"))
                and getvar(serial, f"is-logical:{name}") == "yes"
            ):
                device_logical.add(name)
    slot = (
        current_slot
        if rebuild_logical or other_slot or slot_mode == "auto"
        else slot_mode
    )
    steps = build_plan(
        images,
        slot,
        wipe_data,
        rebuild_logical,
        other_slot,
        slotted=slotted,
        cows=cows,
        device_logical=device_logical,
    )
    fastbootd = True
    total = len(steps)
    size = sum(step.image_bytes for step in steps)
    done = 0
    for index, step in enumerate(steps, 1):
        if step.fastbootd != fastbootd:
            mode = "FastbootD" if step.fastbootd else "Bootloader"
            if progress:
                progress(done, size, f"等待设备进入 {mode}…")
            if step.fastbootd:
                to_fastbootd(serial, log)
            else:
                to_bootloader(log, serial=serial)
            fastbootd = step.fastbootd
        if index > 1:
            log("")
        log(f"▶ [{index}/{total}] {step.desc}")
        if progress:
            progress(done, size, step.desc)
        on_line = (
            _sparse_progress(step, done, size, progress)
            if progress and step.image_bytes
            else None
        )
        try:
            output = run(
                [tools.fastboot(), "-s", serial, *step.args],
                log=log,
                timeout=1800,
                on_line=on_line,
            )
        except BoxError as exc:
            error = str(exc).lower()
            if step.args[0] != "delete-logical-partition" or not (
                "partition does not exist" in error or "no such partition" in error
            ):
                raise
            log(f"{step.args[1]} 已不存在，继续。")
        else:
            if not step.fastbootd and "Fetching super" in output:
                log(
                    "  ⚠ Bootloader 不实现 is-logical 探测，上面的 super fetch 不可用属正常，"
                    "不影响本次分区写入。"
                )
        if step.args[0] == "resize-logical-partition":
            part, requested = step.args[1:]
            reported = getvar(serial, f"partition-size:{part}")
            try:
                allocated = int(reported, 0)
            except ValueError as exc:
                raise BoxError(f"无法确认 {part} 扩容后的分区大小") from exc
            if allocated < int(requested):
                raise BoxError(
                    f"{part} 扩容后仅有 {allocated} 字节，需要 {requested} 字节"
                )
        done += step.image_bytes
        if progress and step.image_bytes:
            progress(done, size, step.desc)

    if reboot_after:
        log("刷写完成，重启到系统")
        if progress:
            progress(done, size, "重启设备…")
        run([tools.fastboot(), "-s", serial, "reboot"], log=log, timeout=20)
    if progress:
        progress(size, size, "刷写完成")
