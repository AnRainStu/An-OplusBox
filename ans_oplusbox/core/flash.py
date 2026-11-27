"""OPlus 线刷：镜像目录 → fastboot / fastbootd 刷写计划。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from . import device as dev
from . import tools
from .proc import BoxError, reboot_command, run, run_quiet

# 这些分区在 FastbootD 里读不到真实大小（size 0），必须回到 Bootloader 处理
LATE_PARTITIONS = ("modem", "modemst1", "modemst2", "fsg", "fsc")

LOGICAL_PREFIXES = (
    "system",
    "system_ext",
    "system_dlkm",
    "vendor",
    "vendor_dlkm",
    "product",
    "odm",
    "odm_dlkm",
    "my_",
    "mi_ext",
)

# 只在 bootloader、不在 fastbootd 下刷写的物理分区


@dataclass
class Step:
    desc: str
    args: list[str]
    fastbootd: bool = False


def is_logical(name: str) -> bool:
    return name.startswith(LOGICAL_PREFIXES)


def find_images(folder: Path) -> dict[str, Path]:
    images = {}
    for path in sorted(Path(folder).glob("*.img")):
        if path.is_file():
            images[path.stem] = path
    return images


def build_plan(
    images: dict[str, Path],
    slot: str | None,
    wipe_data: bool = False,
    rebuild_logical: bool = False,
    other_slot: bool = False,
) -> list[Step]:
    """FastbootD 刷全部；modem / 频段分区留到最后回 Bootloader。"""
    steps: list[Step] = []
    prefix = ["--slot", "other"] if other_slot else []
    if wipe_data:
        steps.append(Step("清除数据（userdata / metadata）", ["-w"], fastbootd=True))
    letter = None if other_slot else slot

    for name, path in images.items():
        size = path.stat().st_size
        if name in LATE_PARTITIONS:
            steps.append(
                Step(
                    f"刷入 {name}（频段，Bootloader）",
                    [*prefix, "flash", name, str(path)],
                )
            )
            continue
        if is_logical(name):
            part = f"{name}_{letter}" if letter else name
            if rebuild_logical:
                steps.append(
                    Step(
                        f"删除逻辑分区 {part}",
                        [*prefix, "delete-logical-partition", part],
                        fastbootd=True,
                    )
                )
                steps.append(
                    Step(
                        f"重建逻辑分区 {part}（{size / 1048576:.0f} MB）",
                        [*prefix, "create-logical-partition", part, str(size)],
                        fastbootd=True,
                    )
                )
            steps.append(
                Step(
                    f"刷入 {name} → {part}",
                    [*prefix, "flash", part, str(path)],
                    fastbootd=True,
                )
            )
        else:
            steps.append(
                Step(
                    f"刷入 {name}", [*prefix, "flash", name, str(path)], fastbootd=True
                )
            )
    return steps


def getvar(serial: str, key: str) -> str:
    # fastboot 把 getvar 结果写在 stderr
    out = run_quiet(
        [tools.fastboot(), "-s", serial, "getvar", key], timeout=15, stderr=True
    )
    for line in out.splitlines():
        if line.lower().startswith(f"{key.lower()}:"):
            return line.split(":", 1)[1].strip()
    return ""


def is_fastbootd(serial: str) -> bool:
    value = getvar(serial, "is-userspace").lower()
    if value in ("yes", "true", "1"):
        return True
    if value in ("no", "false", "0"):
        return False
    # 有些 ROM 不实现 is-userspace，用动态分区探测
    return bool(getvar(serial, "is-logical:system"))


def wait_bootloader(timeout: int = 120) -> str:
    """等回真正的 bootloader（fastbootd 不算）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for item in dev.fastboot_devices():
            if item.state != "fastbootd":
                return item.serial
        time.sleep(1)
    raise BoxError("等待 bootloader 超时")


def to_bootloader(log=print) -> str:
    devices = dev.fastboot_devices()
    if not devices:
        adb_devices = [d for d in dev.adb_devices() if d.state == "device"]
        if not adb_devices:
            raise BoxError("没有连接的设备（ADB 或 fastboot）")
        dev.adb("reboot", "bootloader", serial=adb_devices[0].serial, log=log)
        time.sleep(3)
        return wait_bootloader()

    serial = devices[0].serial
    if is_fastbootd(serial):
        log("设备当前在 FastbootD，先切回 bootloader 刷物理分区 …")
        reboot_command(
            [tools.fastboot(), "-s", serial, "reboot", "bootloader"], timeout=30
        )
        time.sleep(3)
        return wait_bootloader()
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
        devices = dev.fastboot_devices()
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
            adb_devices = [d for d in dev.adb_devices() if d.state == "device"]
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


def set_active_slot(slot: str, log=print) -> None:
    """切到指定启动槽位（会先进入 fastboot）。"""
    serial = to_bootloader(log)
    run([tools.fastboot(), "-s", serial, f"--set-active={slot}"], log=log, timeout=60)


def split_steps(steps: list[Step]) -> tuple[list[Step], list[Step]]:
    """返回 (FastbootD 步骤, Bootloader 收尾步骤)。"""
    return (
        [step for step in steps if step.fastbootd],
        [step for step in steps if not step.fastbootd],
    )


def execute(
    steps: list[Step],
    serial: str,
    log=print,
    progress=None,
    offset: int = 0,
    total: int | None = None,
) -> None:
    total = total or len(steps)
    for index, step in enumerate(steps, 1):
        overall = offset + index
        if overall > 1:
            log("")
        log(f"▶ [{overall}/{total}] {step.desc}")
        if progress:
            progress(overall - 1, total, step.desc)
        run([tools.fastboot(), "-s", serial, *step.args], log=log, timeout=1800)
    if progress and offset + len(steps) >= total:
        progress(total, total, "刷写完成")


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
) -> None:
    images = find_images(folder)
    if only is not None:
        images = {name: path for name, path in images.items() if name in only}
        if not images:
            raise BoxError("没有勾选任何镜像")
    if not images:
        raise BoxError(f"{folder} 里没有 .img")
    log(f"发现 {len(images)} 个镜像")

    devices = dev.fastboot_devices()
    if devices:
        serial = devices[0].serial
    else:
        serial = to_bootloader(log)
    log(f"设备：{serial}")

    current_slot = getvar(serial, "current-slot") or None
    slot = None if slot_mode == "auto" else slot_mode
    if slot_mode == "auto":
        slot = current_slot
    log(f"当前槽位：{current_slot or '未知'}")
    if other_slot:
        log("AB 通刷：刷到另一槽位")
        slot = None

    steps = build_plan(images, slot, wipe_data, rebuild_logical, other_slot)
    fastbootd_steps, late_steps = split_steps(steps)
    total = len(steps)

    if fastbootd_steps:
        serial = to_fastbootd(serial, log)
        log(f"FastbootD：{len(fastbootd_steps)} 步")
        execute(fastbootd_steps, serial, log, progress, offset=0, total=total)

    if late_steps:
        log(f"频段分区回 Bootloader：{len(late_steps)} 步")
        serial = to_bootloader(log)
        execute(
            late_steps, serial, log, progress, offset=len(fastbootd_steps), total=total
        )

    if other_slot and current_slot:
        target = "b" if current_slot == "a" else "a"
        log(f"切换活动槽位 → {target}")
        run_quiet(
            [tools.fastboot(), "-s", serial, f"--set-active={target}"], timeout=30
        )

    if reboot_after:
        log("刷写完成，重启到系统")
        run_quiet([tools.fastboot(), "-s", serial, "reboot"], timeout=20)
