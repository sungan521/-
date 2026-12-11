"""组网面板截图：mock Tailscale 状态。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import ImageGrab

import customtkinter as ctk

import nassync.tailscale as ts
from nassync.netpanel import NetPanel

fake = ts.NetStatus(
    installed=True, state="Running",
    self_device=ts.Device(hostname="MYPC", ip="100.64.0.2", online=True,
                          os="windows", is_self=True),
    peers=[
        ts.Device(hostname="nas", ip="100.64.0.3", online=True, os="linux"),
        ts.Device(hostname="macbook", ip="100.64.0.4", online=True, os="macOS"),
        ts.Device(hostname="phone", ip="100.64.0.5", online=False, os="iOS"),
    ],
)
ts.status_cached = lambda refresh=False: fake

master = ctk.CTk()
master.geometry("80x60+40+40")
master.update()

panel = NetPanel.open(master, nas_hint="nas")
panel.win.geometry("520x660+260+50")
panel.win.attributes("-topmost", True)
panel.win.lift()
for _ in range(30):
    panel.win.update()
    time.sleep(0.05)

x, y = panel.win.winfo_rootx(), panel.win.winfo_rooty()
w, h = panel.win.winfo_width(), panel.win.winfo_height()
full = ImageGrab.grab()
shot = full.crop((x, y, x + w, y + h))
out = Path(__file__).resolve().parents[1] / "netpanel_preview.png"
shot.save(out)
print("saved:", out, shot.size)
panel.win.destroy()
master.destroy()
