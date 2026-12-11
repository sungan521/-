#!/bin/zsh
# macOS 打包脚本：双击级别的 .app（无控制台）
# 用法：在项目根目录执行  ./build_mac.sh
set -e

echo "==> 安装依赖"
python3 -m pip install -r requirements.txt pyinstaller

echo "==> 生成 .icns 图标（由 nassync/assets/icon.png 转换）"
mkdir -p build/AppIcon.iconset
for s in 16 32 64 128 256 512; do
  sips -z $s $s nassync/assets/icon.png --out build/AppIcon.iconset/icon_${s}x${s}.png >/dev/null
  sips -z $((s*2)) $((s*2)) nassync/assets/icon.png --out build/AppIcon.iconset/icon_${s}x${s}@2x.png >/dev/null
done
iconutil -c icns build/AppIcon.iconset -o build/icon.icns

echo "==> 打包 .app"
python3 -m PyInstaller --windowed --onedir \
  --name "NasSync" \
  --icon build/icon.icns \
  --add-data "nassync/assets:nassync/assets" \
  --collect-all customtkinter \
  --collect-all pystray \
  --noconfirm main.py

echo "==> 完成：dist/NasSync.app"
echo "    拷到 /Applications 即可使用（首次启动需在 系统设置→安全性 允许）"
