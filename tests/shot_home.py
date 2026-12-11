"""主界面截图：用假 service 渲染几帧后抓屏。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import ImageGrab

import nassync.home as h
from nassync.config import AppConfig, SyncPair, WebDavConfig


class FakeService:
    phase = "syncing"
    current_file = "小窝相册/2026-12/IMG_2041.heic"
    progress = 0.42
    last_status = "已同步 21:43:02"
    last_error = ""
    paused = False

    def sync_now(self):
        pass

    def toggle_pause(self):
        pass


# 造配置让胶囊显示出来
h.load_config = lambda: AppConfig(
    webdav=WebDavConfig(url="https://nas.xyzs.ink:5000/pool0/data/家庭云盘/",
                        username="u625306858", password="x", verify_ssl=False),
    pairs=[
        SyncPair(local_path=r"D:\文档\工作资料", remote_path="/小窝数据", enabled=True),
        SyncPair(local_path=r"E:\照片\2026", remote_path="/小窝相册", enabled=True),
        SyncPair(local_path=r"F:\归档", remote_path="/小窝更新", enabled=False),
    ],
    interval_seconds=60, autostart=False,
)

win = h.HomeWindow(FakeService(), on_settings=lambda: None)
win.root.geometry("460x640+300+60")
win.root.attributes("-topmost", True)
win.root.lift()
for _ in range(30):
    win.root.update()
    time.sleep(0.05)

x, y = win.root.winfo_rootx(), win.root.winfo_rooty()
cw, ch = win.root.winfo_width(), win.root.winfo_height()
full = ImageGrab.grab()
shot = full.crop((x, y, x + cw, y + ch))
out = Path(__file__).resolve().parents[1] / "home_preview.png"
shot.save(out)
print("saved:", out, shot.size, "px:", shot.getpixel((230, 600)))
win.destroy()
