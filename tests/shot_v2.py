"""三界面截图：主页（含待处理入口）、问题清单、设置页。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import ImageGrab

import customtkinter as ctk

import nassync.home as h
from nassync.config import AppConfig, SyncPair, WebDavConfig
from nassync.issues import IssuesWindow


class FakeService:
    phase = "idle"
    current_file = ""
    progress = -1.0
    last_status = "已同步 21:43:02"
    last_error = ""
    last_summary = "本轮同步：↑上传 3 · 跳过 13（名字过长）"
    last_skipped = [
        (r"E:\微云文件\B-高中物理题", "一轮复习资料/第16讲 实验：探究平抛运动的特点、实验：探究向心力大小与半径角速度质量的关系（全国通用）（复习讲义）.docx", "文件名过长"),
        (r"E:\微云文件\B-高中物理题", "二轮复习资料/专题04 力学实验大题综合-【冲刺双一流之大题必刷】备战2024年高考物理冲刺.docx", "文件名过长"),
    ]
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
)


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


root = None  # HomeWindow 自带唯一的 Tk 根，不能再造一个

win = h.HomeWindow(FakeService(), on_settings=lambda: None)
win.root.geometry("460x700+260+40")
win.root.attributes("-topmost", True)
win.root.lift()
for _ in range(30):
    win.root.update()
    time.sleep(0.04)
grab(win.root, "home_preview.png")

iss = IssuesWindow.open(win.root, FakeService.last_skipped, on_changed=None)
iss.win.geometry("720x520+260+40")
iss.win.attributes("-topmost", True)
grab(iss.win, "issues_preview.png")

iss.win.destroy()
win.destroy()
print("done")
