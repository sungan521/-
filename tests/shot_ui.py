"""构建设置窗口并截图，用于视觉检查。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import ImageGrab

import nassync.gui as g
from nassync.config import AppConfig, SyncPair, WebDavConfig

# 造两对示例数据，方便看列表行的真实效果
g.load_config = lambda: AppConfig(
    webdav=WebDavConfig(url="https://nas.xyzs.ink:5000/pool0/data/家庭云盘/",
                        username="u625306858", password="x", verify_ssl=False),
    pairs=[
        SyncPair(local_path=r"D:\文档\工作资料", remote_path="/小窝数据", enabled=True),
        SyncPair(local_path=r"E:\照片\2026", remote_path="/小窝相册", enabled=False),
    ],
    interval_seconds=60, autostart=False,
)

w = g.SettingsWindow()
w.root.geometry("660x760+300+80")
w.root.attributes("-topmost", True)
w.root.lift()
for _ in range(15):
    w.root.update()
    time.sleep(0.08)

x, y = w.root.winfo_rootx(), w.root.winfo_rooty()
cw, ch = w.root.winfo_width(), w.root.winfo_height()
full = ImageGrab.grab()
shot = full.crop((x, y, x + cw, y + ch))
out = Path(__file__).resolve().parents[1] / "ui_preview.png"
shot.save(out)
print("saved:", out, shot.size, "corner pixel:", shot.getpixel((30, 400)))
w.root.destroy()
