#!/usr/bin/env bash
# 打包免安装版（PySide6 一起打进去）：dist/AnsOPlusBox/
set -euo pipefail

cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/python ]; then
    echo "先创建虚拟环境并安装依赖…"
    python3 -m venv .venv
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install -e .
fi

.venv/bin/pip install --quiet pyinstaller

# PyInstaller 会在 TMPDIR 里放中间文件；/tmp 满时容易失败，放到项目里
mkdir -p tmp
export TMPDIR="${TMPDIR:-$PWD/tmp}"

.venv/bin/pyinstaller --noconfirm --clean --windowed --name AnsOPlusBox --paths . packaging/entry.py

# adb / fastboot 一起打包，首次使用不再联网下载
.venv/bin/python packaging/fetch_platform_tools.py dist/AnsOPlusBox

archive="dist/AnsOPlusBox-linux-x64.tar.gz"
tar -czf "$archive" -C dist AnsOPlusBox
echo "完成：dist/AnsOPlusBox（可直接运行 ./dist/AnsOPlusBox/AnsOPlusBox）"
echo "分发包：$archive"
