"""应用数据备份（Beta，需要 Root）。

参考 DataBackup（XayahSuSuSu/Android-DataBackup）的做法：按应用备份 APK、
内部数据、设备加密数据与外置数据，结果目录带 manifest.json。
Beta 只做备份，不做还原。
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

from . import apps, tools
from . import device as dev
from .proc import BoxError

# 键名 → 设备上的目录（{pkg} 为包名）
DATA_SETS = (
    ("data", "/data/data/{pkg}"),
    ("data_de", "/data/user_de/0/{pkg}"),
    ("external_data", "/data/media/0/Android/data/{pkg}"),
    ("obb", "/data/media/0/Android/obb/{pkg}"),
)


def _su(serial: str, command: str) -> str:
    return dev.adb("shell", "su", "-c", command, serial=serial, quiet=True)


def root_available(serial: str) -> bool:
    try:
        return "uid=0" in _su(serial, "id")
    except (OSError, RuntimeError, BoxError):
        return False


def _exists(serial: str, path: str) -> bool:
    return _su(serial, f"test -d '{path}' && echo yes").strip().endswith("yes")


def package_info(serial: str, package: str) -> dict:
    out = dev.adb("shell", "dumpsys", "package", package, serial=serial, quiet=True)
    version = re.search(r"versionName=(\S+)", out)
    code = re.search(r"versionCode=(\d+)", out)
    return {
        "version_name": version.group(1) if version else "",
        "version_code": int(code.group(1)) if code else None,
    }


def _device_info(serial: str) -> dict:
    return {
        "serial": serial,
        "model": dev.getprop("ro.product.model", serial),
        "android": dev.getprop("ro.build.version.release", serial),
    }


def _stream(serial: str, remote: str, target: Path, log=print) -> str:
    """把设备上的目录打包成本地 tar.gz；返回 stderr（可能只有警告）。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [tools.adb(), "-s", serial, "exec-out", "su", "-c", remote]
    log(f"  $ {remote}")
    try:
        with (
            target.open("wb") as out,
            subprocess.Popen(cmd, stdout=out, stderr=subprocess.PIPE) as proc,
        ):
            try:
                _, err = proc.communicate(timeout=3600)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise BoxError("备份超时（超过 1 小时）") from None
    except FileNotFoundError as exc:
        raise BoxError(f"找不到 adb：{exc}") from exc
    return (err or b"").decode("utf-8", "replace").strip()


def backup(
    serial: str,
    packages: list[str],
    outdir: Path,
    log=print,
    progress=None,
) -> Path:
    if not packages:
        raise BoxError("没有勾选要备份的应用")
    if not root_available(serial):
        raise BoxError(
            "需要 Root：请在手机上允许 su 请求（Magisk / KernelSU 会弹窗），然后再试"
        )

    info = _device_info(serial)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = re.sub(r"[^\w.-]+", "-", info["model"] or serial)
    folder = Path(outdir).expanduser() / f"OPlusBox-{name}-{stamp}"
    (folder / "apps").mkdir(parents=True)

    entries = []
    for index, package in enumerate(packages, 1):
        label = f"备份 {package}"
        log(f"▶ [{index}/{len(packages)}] {label}")
        if progress:
            progress(index - 1, len(packages), label)
        appdir = folder / "apps" / package
        appdir.mkdir()
        entry = {
            "package": package,
            **package_info(serial, package),
            "archives": {},
            "warnings": [],
        }
        try:
            apps.extract_apk(serial, package, appdir / "apk", log)
            entry["apk"] = True
        except BoxError as exc:
            entry["warnings"].append(f"APK：{exc}")
            log(f"  ✗ 跳过 APK：{exc}")

        for key, template in DATA_SETS:
            remote = template.format(pkg=package)
            if not _exists(serial, remote):
                continue
            target = appdir / f"{key}.tar.gz"
            error = _stream(serial, f"tar -czf - -C '{remote}' .", target, log)
            if target.stat().st_size == 0:
                target.unlink(missing_ok=True)
                entry["warnings"].append(f"{key}：{error or '没有读到内容'}")
                log(f"  ✗ {key} 备份失败：{error or '没有读到内容'}")
            else:
                entry["archives"][key] = target.name
                if error:
                    entry["warnings"].append(f"{key}：{error.splitlines()[-1]}")
                    log(f"  ⚠ {key} 已保存，部分文件读取失败：{error.splitlines()[-1]}")
        entries.append(entry)
        if progress:
            progress(index, len(packages), label)

    manifest = {
        "format": 1,
        "tool": "An's OPlusBox",
        "beta": True,
        "restore": "not-supported",
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "device": info,
        "apps": entries,
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2)
    )
    log(f"✓ 备份完成：{folder}")
    return folder
