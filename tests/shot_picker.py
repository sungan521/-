"""远端目录浏览器截图：连真实 NAS 列目录。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import ImageGrab

import customtkinter as ctk

from nassync.config import load_config
from nassync.remote_picker import RemoteBrowserDialog
from nassync.webdav import WebDavClient

cfg = load_config()
client = WebDavClient(cfg.webdav.url, cfg.webdav.username, cfg.webdav.password,
                      verify_ssl=cfg.webdav.verify_ssl)

master = ctk.CTk()
master.geometry("100x80+40+40")
master.update()

dlg = RemoteBrowserDialog(master, client, wait=False)
dlg.win.geometry("540x580+260+60")
dlg.win.attributes("-topmost", True)
dlg.win.lift()
for _ in range(40):
    dlg.win.update()
    time.sleep(0.05)

x, y = dlg.win.winfo_rootx(), dlg.win.winfo_rooty()
w, h = dlg.win.winfo_width(), dlg.win.winfo_height()
full = ImageGrab.grab()
shot = full.crop((x, y, x + w, y + h))
out = Path(__file__).resolve().parents[1] / "picker_preview.png"
shot.save(out)
print("saved:", out, shot.size)
dlg.win.destroy()
master.destroy()
