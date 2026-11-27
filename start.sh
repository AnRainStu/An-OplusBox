#!/usr/bin/env bash
# 启动 An's OPlusBox：首次运行会创建 .venv 并安装依赖。
set -euo pipefail

cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "找不到 $PYTHON，请先安装 Python 3.11+" >&2
    exit 1
fi

if [ ! -x .venv/bin/python ]; then
    echo "首次运行：创建虚拟环境 .venv"
    "$PYTHON" -m venv .venv
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install -e .
fi

exec .venv/bin/python -m ans_oplusbox "$@"
