"""应用管理（全部走 adb，无需 root）。"""

from __future__ import annotations

import re
from pathlib import Path

from . import device as dev
from .proc import BoxError

# 底层实现、overlay、RRO、厂商守护进程，不是给用户看的“应用”
INTERNAL_PATTERN = re.compile(
    r"(^android(\.|$)|^com\.android\.internal|^com\.android\.server|^com\.android\.overlay"
    r"|\.overlay(\.|$)|auto_generated_rro|^com\.qualcomm|^com\.qti|^vendor\.|^com\.oplus\.overlay)",
    re.IGNORECASE,
)

VIEW_MODES = ("user", "third", "system", "all")


def is_internal(package: str) -> bool:
    return bool(INTERNAL_PATTERN.search(package))


def _pm_list(serial: str, flag: str | None = None) -> set[str]:
    args = ["pm", "list", "packages"]
    if flag:
        args.append(flag)
    out = dev.adb("shell", *args, serial=serial, quiet=True)
    return {
        line.split(":", 1)[1].strip()
        for line in out.splitlines()
        if line.startswith("package:")
    }


def launcher_packages(serial: str) -> set[str]:
    """有桌面入口的应用。"""
    out = dev.adb(
        "shell",
        "cmd",
        "package",
        "query-activities",
        "--brief",
        "-a",
        "android.intent.action.MAIN",
        "-c",
        "android.intent.category.LAUNCHER",
        serial=serial,
        quiet=True,
    )
    packages = {
        match.group(1)
        for match in re.finditer(r"^\s+([\w.]+)/[\w.$]+", out, re.MULTILINE)
    }
    if not packages:  # 老系统的输出格式
        packages = set(re.findall(r"packageName=([\w.]+)", out))
    return packages


def disabled_packages(serial: str) -> set[str]:
    return _pm_list(serial, "-d")


def list_packages(serial: str, mode: str = "user") -> list[str]:
    if mode == "user":
        packages = launcher_packages(serial)
        if not packages:
            packages = _pm_list(serial, "-3")
    elif mode == "third":
        packages = _pm_list(serial, "-3")
    elif mode == "system":
        packages = _pm_list(serial, "-s")
    else:
        packages = _pm_list(serial)
    return sorted(packages)


def freeze(serial: str, package: str, frozen: bool = True, log=print) -> None:
    cmd = (
        ("pm", "disable-user", "--user", "0", package)
        if frozen
        else ("pm", "enable", package)
    )
    dev.adb("shell", *cmd, serial=serial, log=log)


def clear_data(serial: str, package: str, log=print) -> None:
    dev.adb("shell", "pm", "clear", package, serial=serial, log=log)


def uninstall(serial: str, package: str, log=print) -> None:
    dev.adb("uninstall", package, serial=serial, log=log)


INSTALL_TIMEOUT = 45


def install(serial: str, apk: Path, log=print) -> None:
    """安装 APK：直接 push + pm install，失败再退回 adb install。"""
    apk = Path(apk)
    remote = f"/data/local/tmp/{apk.name}"
    pushed = False
    output = None
    try:
        dev.adb(
            "push", str(apk), remote, serial=serial, log=log, timeout=INSTALL_TIMEOUT
        )
        pushed = True
        output = dev.adb(
            "shell",
            "pm",
            "install",
            "-r",
            remote,
            serial=serial,
            log=log,
            timeout=INSTALL_TIMEOUT,
        )
    except BoxError as exc:
        log(f"pm install 未完成（{exc}），改用 adb install")
    finally:
        if pushed:
            dev.adb("shell", "rm", "-f", remote, serial=serial, quiet=True)

    if output is not None:
        failure = next(
            (line.strip() for line in output.splitlines() if "Failure" in line), ""
        )
        if not failure:
            return
        if "USER_RESTRICTED" in failure:
            raise BoxError(failure + "（开发者选项里打开「通过 USB 安装应用」再试）")
        log(f"pm install 返回 {failure}，改用 adb install")

    dev.adb(
        "install",
        "-r",
        str(apk),
        serial=serial,
        log=log,
        timeout=INSTALL_TIMEOUT,
    )


def send_to_download(serial: str, apk: Path, log=print) -> str:
    """把 APK 推到手机 Download，供系统校验卡住时手动安装。"""
    apk = Path(apk)
    remote = f"/sdcard/Download/{apk.name}"
    dev.adb("push", str(apk), remote, serial=serial, log=log, timeout=INSTALL_TIMEOUT)
    return remote


def apk_paths(serial: str, package: str) -> list[str]:
    out = dev.adb("shell", "pm", "path", package, serial=serial, quiet=True)
    return [
        line.split(":", 1)[1].strip()
        for line in out.splitlines()
        if line.startswith("package:")
    ]


def extract_apk(serial: str, package: str, destdir: Path, log=print) -> Path:
    paths = apk_paths(serial, package)
    if not paths:
        raise BoxError(f"{package} 没有可提取的 APK")
    destdir = Path(destdir)
    destdir.mkdir(parents=True, exist_ok=True)
    target = destdir / f"{package}.apk"
    if len(paths) > 1:
        target = destdir / package
        target.mkdir(exist_ok=True)
        for item in paths:
            dev.adb(
                "pull",
                item,
                str(target / item.rsplit("/", 1)[-1]),
                serial=serial,
                log=log,
            )
        return target
    dev.adb("pull", paths[0], str(target), serial=serial, log=log)
    return target
