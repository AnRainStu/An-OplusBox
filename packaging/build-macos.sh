#!/usr/bin/env bash
# 在 macOS 上打包免安装版：dist/AnsOPlusBox.app
set -euo pipefail

cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/python ]; then
    echo "先创建虚拟环境并安装依赖…"
    python3 -m venv .venv
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install -e .
fi

.venv/bin/pip install --quiet pyinstaller

mkdir -p tmp
export TMPDIR="${TMPDIR:-$PWD/tmp}"

.venv/bin/pyinstaller --noconfirm --clean --windowed --name AnsOPlusBox --paths . packaging/entry.py
codesign --force --deep --sign - dist/AnsOPlusBox.app

arch=$(uname -m)
[ "$arch" = "aarch64" ] && arch=arm64
[ "$arch" = "x86_64" ] && arch=x64
archive="dist/AnsOPlusBox-macos-$arch.zip"
ditto -c -k --keepParent dist/AnsOPlusBox.app "$archive"

echo "完成：dist/AnsOPlusBox.app"
echo "分发包：$archive"
