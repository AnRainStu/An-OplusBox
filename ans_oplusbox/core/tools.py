"""工具定位与下载：adb/fastboot/scrcpy/ksud。"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from .proc import run

APP_ID = "ans-oplusbox"


def data_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    path = base / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


BIN_DIR = data_dir() / "bin"
LOG_DIR = data_dir() / "logs"
KO_DIR = data_dir() / "ko"
TMP_DIR = data_dir() / "tmp"

for _d in (BIN_DIR, LOG_DIR, KO_DIR, TMP_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# fastboot 改 AVB footer 时会在临时目录重写镜像；/tmp 满或太小会让它报
# "Failed writing to modified <partition>"，所以默认放到数据目录所在磁盘。
for _key in ("TMPDIR", "TEMP", "TMP"):
    os.environ.setdefault(_key, str(TMP_DIR))


def _frozen_tool_dirs() -> list[Path]:
    """打包后的平台工具目录：解压版在可执行文件旁，macOS 在 .app/Contents/Resources。"""
    if not getattr(sys, "frozen", False):
        return []
    exe = Path(sys.executable).resolve()
    dirs = [exe.parent]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass))
    if sys.platform == "darwin":
        dirs.append(exe.parent.parent / "Resources")
    return dirs


def which(name: str) -> str | None:
    names = (name, name + ".exe") if sys.platform == "win32" else (name,)
    candidates = []
    for candidate in names:
        # 打包版自带的 platform-tools 优先，避免首次使用还要联网下载
        candidates += [
            folder / "platform-tools" / candidate for folder in _frozen_tool_dirs()
        ]
        candidates += [
            BIN_DIR / candidate,
            BIN_DIR / "platform-tools" / candidate,
            Path("/opt/android-sdk/platform-tools") / candidate,
            Path("/opt/homebrew/bin") / candidate,
            Path("/usr/local/bin") / candidate,
        ]
        # scrcpy 下载后放在 BIN_DIR/scrcpy-<tag>-<arch>/ 里，Windows 不能建符号链接
        candidates += sorted(BIN_DIR.glob(f"scrcpy-*/{candidate}"), reverse=True)
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return str(c)
    return shutil.which(name)


def adb() -> str:
    path = which("adb")
    if not path:
        raise RuntimeError("找不到 adb，请先在主页点击「安装 platform-tools」")
    return path


def fastboot() -> str:
    path = which("fastboot")
    if not path:
        raise RuntimeError("找不到 fastboot，请先在主页点击「安装 platform-tools」")
    return path


def scrcpy() -> str | None:
    return which("scrcpy")


def platform_tools_url() -> str:
    if sys.platform == "darwin":
        return (
            "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip"
        )
    if sys.platform == "win32":
        return (
            "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
        )
    return "https://dl.google.com/android/repository/platform-tools-latest-linux.zip"


SCRCPY_REPO = "Genymobile/scrcpy"


def _scrcpy_asset() -> str | None:
    machine = platform.machine().lower()
    if sys.platform == "darwin":
        return "macos-aarch64" if machine in ("arm64", "aarch64") else "macos-x86_64"
    if sys.platform == "win32":
        return "winarm64" if machine in ("arm64", "aarch64") else "win64"
    if sys.platform.startswith("linux") and machine in ("x86_64", "amd64"):
        return "linux-x86_64"
    return None


def _distro_install_command() -> list[str] | None:
    if sys.platform == "win32":
        return None
    if which("pacman"):
        return ["pacman", "-S", "--needed", "--noconfirm", "scrcpy"]
    if which("apt-get"):
        return ["apt-get", "install", "-y", "scrcpy"]
    if which("dnf"):
        return ["dnf", "install", "-y", "scrcpy"]
    if which("zypper"):
        return ["zypper", "--non-interactive", "install", "scrcpy"]
    return None


def _verify(binary: Path) -> None:
    proc = subprocess.run(
        [str(binary), "--version"],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise RuntimeError(detail[-1] if detail else "scrcpy 无法运行")


def ensure_scrcpy(log=print) -> str:
    """找到 scrcpy；没有就下载官方包（Linux / macOS / Windows）。"""
    existing = which("scrcpy")
    if existing:
        return existing

    asset_id = _scrcpy_asset()
    if asset_id:
        release = github_latest(SCRCPY_REPO)
        tag = release.get("tag_name", "")
        asset = next(
            (
                a
                for a in release.get("assets", [])
                if a["name"].startswith(f"scrcpy-{asset_id}-")
            ),
            None,
        )
        if asset:
            log(f"安装 scrcpy {tag}（{asset_id}）…")
            archive = download(
                asset["browser_download_url"], BIN_DIR / asset["name"], log
            )
            target = BIN_DIR / f"scrcpy-{tag}-{asset_id}"
            if target.exists():
                shutil.rmtree(target)
            target.mkdir(parents=True)
            staging = target / ".staging"
            staging.mkdir()
            if archive.name.lower().endswith(".zip"):
                with zipfile.ZipFile(archive) as zf:
                    zf.extractall(staging)
            else:
                with tarfile.open(archive, "r:gz") as tf:
                    if hasattr(tarfile, "data_filter"):
                        tf.extractall(staging, filter="data")
                    else:
                        tf.extractall(staging)
            archive.unlink(missing_ok=True)
            roots = list(staging.iterdir())
            source = roots[0] if len(roots) == 1 and roots[0].is_dir() else staging
            for item in source.iterdir():
                shutil.move(str(item), target / item.name)
            shutil.rmtree(staging, ignore_errors=True)
            binary = target / ("scrcpy.exe" if sys.platform == "win32" else "scrcpy")
            if not binary.is_file():
                raise RuntimeError("scrcpy 压缩包里没有可执行文件")
            if sys.platform != "win32":
                for item in target.iterdir():
                    if item.is_file() and os.access(item, os.X_OK):
                        item.chmod(item.stat().st_mode | stat.S_IXUSR)
                link = BIN_DIR / "scrcpy"
                link.unlink(missing_ok=True)
                link.symlink_to(binary)
            _verify(binary)
            log(f"scrcpy 已安装：{binary}")
            return str(binary)

    command = _distro_install_command()
    if command:
        if os.geteuid() == 0:
            run(command, log=log)
        elif which("pkexec"):
            log("需要系统授权来安装 scrcpy…")
            run(["pkexec", *command], log=log)
        else:
            raise RuntimeError(
                "没有可用的自动安装方式，请手动执行：sudo " + " ".join(command)
            )
        installed = which("scrcpy")
        if installed:
            return installed
        raise RuntimeError("安装完成但找不到 scrcpy，请检查包管理器输出")

    if sys.platform == "darwin":
        raise RuntimeError(
            "官方 scrcpy 需要 macOS 11+；旧版 Intel Mac 可以用 MacPorts：sudo port install scrcpy，"
            "或 brew install scrcpy"
        )
    if sys.platform == "win32":
        raise RuntimeError(
            "Windows 没有可用的 scrcpy 包，请从 github.com/Genymobile/scrcpy 下载后解压到 "
            f"{BIN_DIR}，或用 winget install Genymobile.scrcpy"
        )
    raise RuntimeError("当前架构没有官方包，请用系统包管理器安装 scrcpy")


MANAGER_REPOS = {
    "KernelSU": "tiann/KernelSU",
    # ReSukiSU 的主仓库没有 release，管理器发布在官方 CI 仓库
    "ReSukiSU": "cctv18/ReSukiSU_CI",
}


def _looks_like_apk(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size <= 4:
        return False
    with path.open("rb") as handle:
        return handle.read(2) == b"PK"


def manager_apk(provider: str, log=print) -> Path:
    """下载对应 Root 方案的管理器 APK（arm64 优先）。"""
    repo = MANAGER_REPOS.get(provider)
    if not repo:
        raise RuntimeError(f"没有 {provider} 的管理器来源")
    release = github_latest(repo)
    tag = re.sub(r"[^\w.-]+", "_", release.get("tag_name", "latest"))
    apks = [
        a
        for a in release.get("assets", [])
        if a["name"].lower().endswith(".apk") and "debug" not in a["name"].lower()
    ]
    if not apks:
        raise RuntimeError(f"{repo} 最新版本没有可用的 APK 资产")
    asset = (
        next((a for a in apks if "arm64" in a["name"].lower()), None)
        or next((a for a in apks if "universal" in a["name"].lower()), None)
        or apks[0]
    )
    folder = BIN_DIR / "apk"
    folder.mkdir(exist_ok=True)
    dest = folder / f"{provider}-{tag}.apk"
    if not _looks_like_apk(dest):
        dest.unlink(missing_ok=True)
        download(asset["browser_download_url"], dest, log)
        if not _looks_like_apk(dest):
            dest.unlink(missing_ok=True)
            raise RuntimeError("下载的 APK 不是有效文件，可能被网络拦截了")
    return dest


def download(url: str, dest: Path, log=print) -> Path:
    log(f"下载 {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as resp, open(tmp, "wb") as f:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        step = max(total // 10, 1 << 20)
        next_report = step
        while chunk := resp.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if done >= next_report:
                log(
                    f"  {done / 1048576:.1f}"
                    + (f" / {total / 1048576:.1f}" if total else "")
                    + " MB"
                )
                next_report += step
    tmp.replace(dest)
    return dest


def install_platform_tools(log=print) -> None:
    zip_path = download(platform_tools_url(), BIN_DIR / "platform-tools.zip", log)
    log("解压 platform-tools")
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(BIN_DIR)
    zip_path.unlink(missing_ok=True)
    if sys.platform != "win32":
        for exe in (BIN_DIR / "platform-tools").iterdir():
            if exe.is_file():
                exe.chmod(
                    exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
                )
    log(f"完成：{BIN_DIR / 'platform-tools'}")


def github_latest(repo: str) -> dict:
    headers = {"User-Agent": APP_ID, "Accept": "application/vnd.github+json"}

    def fetch(url: str):
        with urllib.request.urlopen(
            urllib.request.Request(url, headers=headers), timeout=30
        ) as resp:
            return json.load(resp)

    try:
        return fetch(f"https://api.github.com/repos/{repo}/releases/latest")
    except urllib.error.HTTPError as exc:
        # 只有预发布版本时 /latest 会 404，退回到发布列表
        if exc.code != 404:
            raise
        releases = fetch(f"https://api.github.com/repos/{repo}/releases")
        if not releases:
            raise RuntimeError(f"{repo} 没有可用的发布版本") from exc
        return releases[0]


def ksud_host_tag() -> str:
    machine = platform.machine().lower()
    arm = machine in ("arm64", "aarch64")
    if sys.platform == "darwin":
        return "aarch64-apple-darwin" if arm else "x86_64-apple-darwin"
    if sys.platform == "win32":
        if arm:
            raise RuntimeError("KernelSU 官方没有 Windows ARM64 版 ksud")
        return "x86_64-pc-windows-gnu"
    return "aarch64-unknown-linux-musl" if arm else "x86_64-unknown-linux-musl"


def ensure_ksud(log=print, repo: str = "tiann/KernelSU") -> str:
    suffix = ".exe" if sys.platform == "win32" else ""
    existing = BIN_DIR / f"ksud{suffix}"
    if existing.is_file() and os.access(existing, os.X_OK):
        return str(existing)
    tag = ksud_host_tag()
    release = github_latest(repo)
    asset = next(
        (a for a in release.get("assets", []) if a["name"] == f"ksud-{tag}{suffix}"),
        None,
    )
    if not asset:
        raise RuntimeError(f"{repo} 的最新版本没有 ksud-{tag}{suffix} 资产")
    download(asset["browser_download_url"], existing, log)
    existing.chmod(existing.stat().st_mode | stat.S_IXUSR)
    return str(existing)
