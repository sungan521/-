"""截取 NasSync 真实窗口。"""
import ctypes
import subprocess
import sys
from pathlib import Path

import ctypes.wintypes as wt
from PIL import ImageGrab

out = subprocess.run(
    ["powershell", "-c",
     'Get-Process NasSync | ForEach-Object { "$($_.Id)|$($_.MainWindowHandle)|$($_.MainWindowTitle)" }'],
    capture_output=True, encoding="utf-8", errors="replace").stdout.strip()
print(out)
for line in out.splitlines():
    parts = line.split("|")
    if len(parts) >= 2 and parts[1] not in ("", "0"):
        hwnd = int(parts[1])
        # 先拉到前台再截，否则抓到的是遮挡它的窗口
        try:
            ctypes.windll.user32.SetForegroundWindow(hwnd)
            time.sleep(0.5)
        except Exception:
            pass
        r = wt.RECT()
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
        full = ImageGrab.grab()
        w, h = r.right - r.left, r.bottom - r.top
        if 0 < w < 3000:
            full.crop((r.left, r.top, r.right, r.bottom)).save("current_ui.png")
            print("captured", (w, h), parts[2] if len(parts) > 2 else "")
            break
