"""设备发现与基础信息。"""

from __future__ import annotations

import re
import socket
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import tools
from .proc import BoxError, run, run_quiet


@dataclass
class Device:
    serial: str
    mode: str  # "adb" | "fastboot"
    state: str = ""
    model: str = ""
    props: dict[str, str] = field(default_factory=dict)

    @property
    def label(self) -> str:
        name = self.model or self.serial
        mode = self.state if self.mode == "fastboot" and self.state else self.mode
        return f"{name}  [{self.serial}]  {mode}"


def adb(
    *args,
    serial: str | None = None,
    log=print,
    quiet=False,
    timeout: float | None = None,
) -> str:
    cmd = [tools.adb()]
    if serial:
        cmd += ["-s", serial]
    cmd += list(args)
    return (
        run_quiet(cmd, timeout=timeout) if quiet else run(cmd, log=log, timeout=timeout)
    )


def adb_devices() -> list[Device]:
    try:
        out = run_quiet([tools.adb(), "devices", "-l"], timeout=10)
    except (OSError, RuntimeError):
        return []
    devices = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        if state not in ("device", "recovery", "sideload", "unauthorized", "offline"):
            continue
        model = ""
        for part in parts[2:]:
            if part.startswith("model:"):
                model = part.split(":", 1)[1].replace("_", " ")
        devices.append(Device(serial, "adb", state, model))
    return devices


def fastboot_devices() -> list[Device]:
    try:
        out = run_quiet([tools.fastboot(), "devices"], timeout=10)
    except (OSError, RuntimeError):
        return []
    devices = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].lower() in ("fastboot", "fastbootd"):
            devices.append(Device(parts[0], "fastboot", parts[1].lower()))
    return devices


def all_devices() -> list[Device]:
    with ThreadPoolExecutor(2) as pool:
        adb_f, fb_f = pool.submit(adb_devices), pool.submit(fastboot_devices)
        devices = adb_f.result() + fb_f.result()
    for dev in devices:
        if dev.mode == "adb" and not dev.model:
            dev.model = getprop("ro.product.model", dev.serial) or ""
    return devices


def getprop(key: str, serial: str) -> str:
    try:
        return adb("shell", "getprop", key, serial=serial, quiet=True).strip()
    except (OSError, RuntimeError):
        return ""


def props(serial: str) -> dict[str, str]:
    out = adb("shell", "getprop", serial=serial, quiet=True)
    result = {}
    for match in re.finditer(r"\[([^\]]+)\]: \[([^\]]*)\]", out):
        result[match.group(1)] = match.group(2)
    return result


INFO_KEYS = [
    ("品牌", "ro.product.brand"),
    ("型号", "ro.product.model"),
    ("设备代号", "ro.product.name"),
    ("Android", "ro.build.version.release"),
    ("SDK", "ro.build.version.sdk"),
    ("系统版本", "ro.build.display.id"),
    ("安全补丁", "ro.build.version.security_patch"),
    ("内核", "ro.kernel.version"),
]


def device_info(device: Device) -> dict[str, str]:
    if device.mode == "adb":
        values = props(device.serial)
        info = {label: values.get(key, "-") for label, key in INFO_KEYS}
        slot = adb(
            "shell", "getprop", "ro.boot.slot_suffix", serial=device.serial, quiet=True
        ).strip()
        if not slot:
            slot = adb(
                "shell", "getprop", "ro.boot.slot", serial=device.serial, quiet=True
            ).strip()
        info["当前槽位"] = slot.strip("_") or "-"
        info["序列号"] = device.serial
        info["状态"] = device.state
        return info

    info = {}
    getvars = fastboot_getvars(device.serial)
    info["型号"] = getvars.get("product", "-")
    info["序列号"] = device.serial
    info["当前槽位"] = getvars.get("current-slot", "-")
    info["解锁状态"] = getvars.get("unlocked", "-")
    info["Secure Boot"] = getvars.get("secure", "-")
    info["状态"] = device.state or "fastboot"
    return info


def fastboot_getvars(serial: str) -> dict[str, str]:
    try:
        out = run_quiet(
            [tools.fastboot(), "-s", serial, "getvar", "all"], timeout=15, stderr=True
        )
    except (OSError, RuntimeError):
        return {}
    result = {}
    for line in out.splitlines():
        match = re.match(r"^(?:\(bootloader\)\s*)?([\w\-:]+):\s*(.*)$", line.strip())
        if match:
            result[match.group(1)] = match.group(2)
    return result


KEYCODES = {"power": 26, "volume_up": 24, "volume_down": 25}


def key(device: Device, name: str, log=print) -> None:
    code = KEYCODES[name]
    if device.mode != "adb" or device.state != "device":
        raise BoxError("按键需要手机开机并连接 ADB")
    adb("shell", "input", "keyevent", str(code), serial=device.serial, log=log)


def slot_of(device: Device) -> str:
    if device.mode == "fastboot":
        return fastboot_getvars(device.serial).get("current-slot", "").strip()
    return (getprop("ro.boot.slot_suffix", device.serial) or "").strip("_")


def reboot(device: Device, target: str, log=print) -> None:
    if device.mode == "adb":
        if target == "shutdown":
            adb("shell", "reboot", "-p", serial=device.serial, log=log)
        else:
            adb("reboot", target, serial=device.serial, log=log)
    else:
        adb_target = "" if target == "system" else target
        if target == "fastboot":
            adb_target = "fastboot"
        run([tools.fastboot(), "-s", device.serial, "reboot", adb_target], log=log)


def wireless_connect(device: Device, log=print) -> str:
    if device.mode != "adb":
        raise BoxError("无线调试需要在开机（ADB）状态下进行")
    ip = adb("shell", "ip", "route", serial=device.serial, quiet=True)
    match = re.search(r"src (\d+\.\d+\.\d+\.\d+)", ip)
    if not match:
        raise BoxError("读不到设备 IP，请确认已连接 Wi-Fi")
    host = match.group(1)
    adb("tcpip", "5555", serial=device.serial, log=log)
    run([tools.adb(), "connect", f"{host}:5555"], log=log)
    return f"{host}:5555"


def local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "-"
