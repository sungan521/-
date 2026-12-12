#!/bin/zsh
# macOS 打包脚本：生成 .icns 图标 + 打包 NasSync.app
# 用法：在项目根目录执行  ./build_mac.sh
set -e

# ---- Python 版本门禁：依赖要求 ≥3.10（推荐 Homebrew 的 3.12）----
PY="${PYTHON:-python3}"
PYVER=$($PY -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')
PYMAJ=${PYVER%%.*}
PYMIN=${PYVER##*.}
if [ "$PYMAJ" -lt 3 ] || { [ "$PYMAJ" -eq 3 ] && [ "$PYMIN" -lt 10 ]; }; then
  echo "✗ 当前 Python $PYVER 过旧（依赖 watchdog/Pillow 新版要求 ≥3.10）"
  echo "  推荐：brew install python@3.12 && export PYTHON=python3.12 && ./build_mac.sh"
  exit 1
fi
echo "==> 使用 Python $PYVER ($PY)"

# Homebrew Python 受 PEP 668 保护无法直接装包，统一装进项目内 venv
if [ ! -x .venv/bin/python ]; then
  echo "==> 创建 .venv"
  $PY -m venv .venv
fi
PY=.venv/bin/python

echo "==> 安装依赖"
$PY -m pip install -q -r requirements.txt pyinstaller pyobjc-framework-Cocoa

# 内置 Tailscale 二进制：缺则从 Homebrew 拷入（组网零安装）
if [ ! -x nassync/assets/tailscale/tailscaled ]; then
  TB=$(ls /opt/homebrew/opt/tailscale/bin/tailscaled 2>/dev/null | head -1)
  if [ -n "$TB" ]; then
    echo "==> 拷入内置 Tailscale 二进制"
    mkdir -p nassync/assets/tailscale
    cp /opt/homebrew/opt/tailscale/bin/tailscale "$TB" nassync/assets/tailscale/
  else
    echo "⚠ 未找到 Tailscale 二进制（brew install tailscale 可补齐），组网将不可用"
  fi
fi

echo "==> 生成 .icns 图标（由 nassync/assets/icon.png 转换）"
mkdir -p build/AppIcon.iconset
for s in 16 32 64 128 256 512; do
  sips -z $s $s nassync/assets/icon.png --out build/AppIcon.iconset/icon_${s}x${s}.png >/dev/null
  sips -z $((s*2)) $((s*2)) nassync/assets/icon.png --out build/AppIcon.iconset/icon_${s}x${s}@2x.png >/dev/null
done
iconutil -c icns build/AppIcon.iconset -o build/icon.icns

echo "==> 打包 .app"
$PY -m PyInstaller --windowed --onedir \
  --name "NasSync" \
  --icon build/icon.icns \
  --add-data "nassync/assets:nassync/assets" \
  --collect-all customtkinter \
  --collect-all pystray \
  --hidden-import requests.contrib.socks \
  --noconfirm main.py

echo "==> 完成：dist/NasSync.app"
echo "    拷到 /Applications 即可；首次启动需 系统设置 → 隐私与安全性 → 允许"
