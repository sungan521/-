"""v4 横排界面截图：四个页面分别验收。

用法：.venv/bin/python tests/shot_v4.py   （在仓库根执行）
依赖屏幕捕获权限：Windows 自带可用；macOS 需在 系统设置→隐私与安全性→屏幕录制
里给运行它的宿主（终端/应用）授权，否则 PIL ImageGrab 报
"could not create image from display"。无权限的环境改用 tests/ui_smoke.py 做无头骨架校验，
视觉部分由用户本人看真机窗口。
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import ImageGrab

import customtkinter as ctk

import nassync.home as h
from nassync.config import AppConfig, SyncPair, WebDavConfig


FAKE_PAIRS = [
    SyncPair(local_path=r"E:\微云文件\B-高中物理题", remote_path="/B-高中物理题",
             enabled=True),
    SyncPair(local_path=r"D:\文档\小窝数据", remote_path="/小窝数据",
             enabled=True, direction="both"),
]


class FakeDB:
    def pair_counts(self):
        from nassync.engine import pair_id_of
        return {pair_id_of(FAKE_PAIRS[0]): 6925, pair_id_of(FAKE_PAIRS[1]): 3140}


class FakeService:
    phase = "idle"
    current_file = ""
    progress = -1.0
    last_status = "已同步 23:24:05"
    last_error = ""
    last_summary = "本轮同步：↑上传 3 · 跳过 13（名字过长）"
    last_skipped = [
        (r"E:\微云文件\B-高中物理题", "一轮复习资料/第16讲 实验：探究平抛运动的特点、实验：探究向心力大小与半径角速度质量的关系（全国通用）.docx", "文件名过长"),
        (r"E:\微云文件\B-高中物理题", "二轮复习资料/专题04 力学实验大题综合-【冲刺双一流】.docx", "文件名过长"),
    ]
    paused = False
    db = FakeDB()

    def sync_now(self):
        pass

    def toggle_pause(self):
        pass

    def reload_config(self):
        pass

    def ts_status(self):
        return ("系统模式 · 已连接", True, "system")


def fake_config():
    return AppConfig(
        webdav=WebDavConfig(url="https://192.168.31.64:5010/pool0/data/家庭云盘",
                            url_backup="https://nas.tail47e5b0.ts.net/pool0/data/家庭云盘",
                            username="u625306858", password="x", verify_ssl=True),
        pairs=list(FAKE_PAIRS),
        interval_seconds=300, autostart=False, ts_authkey="", ts_proxy="",
    )


def grab(win, name):
    for _ in range(20):
        win.update()
        time.sleep(0.04)
    x, y = win.winfo_rootx(), win.winfo_rooty()
    full = ImageGrab.grab()
    out = Path(__file__).resolve().parents[1] / name
    full.crop((x, y, x + win.winfo_width(), y + win.winfo_height())).save(out)
    print("saved:", name)


def main():
    h.load_config = fake_config
    win = h.HomeWindow(FakeService())
    win.root.geometry("940x600+200+60")
    win.root.attributes("-topmost", True)
    win.root.lift()
    time.sleep(0.8)
    for _ in range(12):
        win.root.update()
        time.sleep(0.03)

    grab(win.root, "v4_status.png")
    win.show_pane("pairs"); win.root.update(); grab(win.root, "v4_pairs.png")
    win.show_pane("net"); win.root.update(); grab(win.root, "v4_net.png")
    win.show_pane("settings"); win.root.update(); grab(win.root, "v4_settings.png")
    win.destroy()
    print("done")


if __name__ == "__main__":
    main()
