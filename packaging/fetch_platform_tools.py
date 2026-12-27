"""构建时准备 platform-tools、scrcpy、QDL、ksud 和 FinaSU 组件。

用法：python packaging/fetch_platform_tools.py <目标目录>
解压后得到 <目标目录>/platform-tools/{adb,fastboot}
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

URLS = {
    "darwin": "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip",
    "win32": "https://dl.google.com/android/repository/platform-tools-latest-windows.zip",
}
DEFAULT_URL = "https://dl.google.com/android/repository/platform-tools-latest-linux.zip"

HOSTS = {
    "linux": ("linux-x86_64", "ubuntu-22-x64", "x86_64-unknown-linux-musl"),
    "darwin": ("macos-x86_64", "macos-15-intel", "x86_64-apple-darwin"),
    "darwin-arm": ("macos-aarch64", "macos-15-arm64", "aarch64-apple-darwin"),
    "win32": ("win64", "windows-x64", "x86_64-pc-windows-gnu.exe"),
}


def bundle_extras(dest: Path):
    """仅构建时联网，校验发布文件后再解包。"""
    arm = platform.machine().lower() in ("arm64", "aarch64")
    mirror, edl, patcher = HOSTS[sys.platform + ("-arm" if arm else "")]
    ext = ".exe" if sys.platform == "win32" else ""
    packages = [
        (
            "Genymobile/scrcpy",
            "v5.2",
            "scrcpy",
            f"scrcpy-{mirror}-v5.2" + (".zip" if ext else ".tar.gz"),
        ),
        ("qualcomm/qdl", "v2.9.1", "qdl", f"qdl-binary-{edl}-v2.9.1.zip"),
        ("tiann/KernelSU", "v3.3.2", "ksud", f"ksud-{patcher}"),
        ("LyraVoid/FinaSU", "v2.2.0", "FinaSU", "aarch64_"),
    ]
    for repo, version, tool, name in packages:
        folder = dest / tool
        folder.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(
            f"https://api.github.com/repos/{repo}/releases/tags/{version}", timeout=60
        ) as response:
            assets = json.load(response)["assets"]
        for asset in assets:
            filename = asset["name"]
            if filename != name and not (
                tool == "FinaSU"
                and filename.startswith(name)
                and (filename.endswith(".ko") or filename == "aarch64_ksuinit")
            ):
                continue
            if Path(filename).name != filename:
                raise ValueError(filename)
            print(f"打包 {repo} {filename}", flush=True)
            with tempfile.TemporaryDirectory(dir=dest) as tmp:
                archive = Path(tmp) / filename
                with (
                    urllib.request.urlopen(
                        asset["browser_download_url"], timeout=120
                    ) as response,
                    archive.open("wb") as out,
                ):
                    shutil.copyfileobj(response, out)
                with archive.open("rb") as src:
                    if (
                        asset["digest"]
                        != "sha256:" + hashlib.file_digest(src, "sha256").hexdigest()
                    ):
                        raise ValueError(f"{filename} 校验失败")
                if tool in ("ksud", "FinaSU"):
                    shutil.copyfile(
                        archive, folder / ("ksud" + ext if tool == "ksud" else filename)
                    )
                    continue
                stage = Path(tmp) / "stage"
                if filename.endswith(".zip"):
                    with zipfile.ZipFile(archive) as z:
                        z.extractall(stage)
                else:
                    with tarfile.open(archive) as tar:
                        tar.extractall(stage, filter="data")
                (binary,) = stage.rglob(tool + ext)
                shutil.copytree(binary.parent, folder, dirs_exist_ok=True)
        if tool == "FinaSU":
            if not (folder / "aarch64_ksuinit").is_file() or not list(
                folder.glob("*.ko")
            ):
                raise ValueError("缺少 FinaSU 组件")
        else:
            (folder / (tool + ext)).chmod(0o755)
            if tool == "scrcpy" and not (folder / "scrcpy-server").is_file():
                raise ValueError("缺少 scrcpy-server")
            cmd = "supported-kmis" if tool == "ksud" else "--version"
            subprocess.run([folder / (tool + ext), cmd], timeout=30, check=True)


def fetch(dest: Path) -> Path:
    dest = Path(dest).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)
    url = URLS.get(sys.platform, DEFAULT_URL)
    archive = dest / "platform-tools.zip"
    print(f"下载 {url}")
    with (
        urllib.request.urlopen(url, timeout=120) as response,
        archive.open("wb") as out,
    ):
        shutil.copyfileobj(response, out)
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(dest)
    archive.unlink(missing_ok=True)
    folder = dest / "platform-tools"
    for name in ("adb", "fastboot"):
        if not (
            folder / (name + ".exe" if sys.platform == "win32" else name)
        ).is_file():
            raise SystemExit(f"platform-tools 解压后没有 {name}")
    if sys.platform != "win32":
        for item in folder.iterdir():
            if item.is_file():
                item.chmod(
                    item.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
                )
    print(f"已放入 {folder}")
    bundle_extras(dest)
    return folder


if __name__ == "__main__":
    fetch(Path(sys.argv[1] if len(sys.argv) > 1 else "dist/AnsOPlusBox"))
