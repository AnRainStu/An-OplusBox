"""打包时下载 platform-tools 并解压到指定目录。

用法：python packaging/fetch_platform_tools.py <目标目录>
解压后得到 <目标目录>/platform-tools/{adb,fastboot}
"""

from __future__ import annotations

import shutil
import stat
import sys
import urllib.request
import zipfile
from pathlib import Path

URLS = {
    "darwin": "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip",
    "win32": "https://dl.google.com/android/repository/platform-tools-latest-windows.zip",
}
DEFAULT_URL = "https://dl.google.com/android/repository/platform-tools-latest-linux.zip"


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
    if not (folder / ("adb.exe" if sys.platform == "win32" else "adb")).is_file():
        raise SystemExit("platform-tools 解压后没有 adb")
    if sys.platform != "win32":
        for item in folder.iterdir():
            if item.is_file():
                item.chmod(
                    item.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
                )
    print(f"已放入 {folder}")
    return folder


if __name__ == "__main__":
    fetch(Path(sys.argv[1] if len(sys.argv) > 1 else "dist/AnsOPlusBox"))
