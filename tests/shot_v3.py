"""截图：设置页新标签布局 + 主界面。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import ImageGrab

import customtkinter as ctk

import nassync.home as h
from nassync.config import AppConfig, SyncPair, WebDavConfig
from nassync.gui import SettingsWindow


class FakeService:
    phase = "idle"
    current_file = ""
    progress = -1.0
    last_status = "已同步 21:43:02"
    last_error = ""
    last_summary = "本轮同步：↑上传 3 · 跳过 13（名字过长）"
    last_skipped = []
    paused = False

    def sync_now(self):
        pass

    def toggle_pause(self):
        pass


h.load_config = lambda: AppConfig(
    webdav=WebDavConfig(url="https://192.168.31.64:5000/pool0/data/家庭云盘/",
                        username="u625306858", password="x", verify_ssl=False),
    pairs=[SyncPair(local_path=r"E:\微云文件\B-高中物理题", remote_path="/B-高中物理题", enabled=True)],
    interval_seconds=300, autostart=False,
    ts_authkey="tskey-auth-xxxx", ts_proxy="http://127.0.0.1:7897",
)

import nassync.gui as g

g.load_config = h.load_config


def grab(win, name):
    for _ in range(25):
        win.update()
        time.sleep(0.04)
    x, y = win.winfo_rootx(), win.winfo_rooty()
    cw, ch = win.winfo_width(), win.winfo_height()
    full = ImageGrab.grab()
    out = Path(__file__).resolve().parents[1] / name
    full.crop((x, y, x + cw, y + ch)).save(out)
    print("saved:", name)


win = h.HomeWindow(FakeService(), on_settings=lambda: None)
win.root.geometry("460x660+260+40")
win.root.attributes("-topmost", True)
win.root.lift()
for _ in range(30):
    win.root.update()
    time.sleep(0.04)
grab(win.root, "home_preview.png")

sw = SettingsWindow(master=win.root)
sw.root.geometry("660x760+260+40")
sw.root.attributes("-topmost", True)
sw.root.lift()
sw._show_tab("conn")
for _ in range(20):
    sw.root.update()
    time.sleep(0.03)
grab(sw.root, "settings_conn.png")
sw._show_tab("adv")
for _ in range(20):
    sw.root.update()
    time.sleep(0.03)
grab(sw.root, "settings_adv.png")

sw.root.destroy()
win.destroy()
print("done")
