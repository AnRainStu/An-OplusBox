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
# macOS 14+ 的 PySide6 6.12 在旧系统上会提示“此软件需要更新”，这里用支持 macOS 11 的 6.7.3
.venv/bin/pip install --quiet "PySide6-Essentials==6.7.3"

mkdir -p tmp
export TMPDIR="${TMPDIR:-$PWD/tmp}"

.venv/bin/pyinstaller --noconfirm --clean --windowed --name AnsOPlusBox --osx-bundle-identifier com.anrain.oplusbox --paths . packaging/entry.py

# adb / fastboot 放进 .app/Contents/Resources，首次使用不再联网下载
.venv/bin/python packaging/fetch_platform_tools.py "dist/AnsOPlusBox.app/Contents/Resources"

/usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion 11.0" dist/AnsOPlusBox.app/Contents/Info.plist 2>/dev/null \
    || /usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string 11.0" dist/AnsOPlusBox.app/Contents/Info.plist
codesign --force --deep --sign - dist/AnsOPlusBox.app

arch=$(uname -m)
[ "$arch" = "aarch64" ] && arch=arm64
[ "$arch" = "x86_64" ] && arch=x64
mkdir -p "dist/macos-$arch"
cp -R dist/AnsOPlusBox.app "dist/macos-$arch/"
cat > "dist/macos-$arch/首次打开说明.txt" <<'EOF'
首次打开如果提示“无法验证开发者”或“此软件需要更新”：
1. 右键 AnsOPlusBox.app → 打开；仍被拦时执行：
   xattr -dr com.apple.quarantine /Applications/AnsOPlusBox.app
2. 或在“系统设置 → 隐私与安全性”里点“仍要打开”。

要求 macOS 11 或更新版本。
EOF
archive="dist/AnsOPlusBox-macos-$arch.zip"
ditto -c -k --keepParent "dist/macos-$arch" "$archive"

echo "完成：dist/AnsOPlusBox.app"
echo "分发包：$archive"
