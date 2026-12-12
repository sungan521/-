"""截取 NasSync 真实窗口。"""
import ctypes
import subprocess
import sys
import time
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
        # 强制置顶再截：SetForegroundWindow 受前台锁限制常失败，改用 TOPMOST
        try:
            user32 = ctypes.windll.user32
            user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x40)
            time.sleep(0.6)
        except Exception:
            pass
        r = wt.RECT()
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
        full = ImageGrab.grab()
        w, h = r.right - r.left, r.bottom - r.top
        if 0 < w < 3000:
            full.crop((r.left, r.top, r.right, r.bottom)).save("current_ui.png")
            print("captured", (w, h), parts[2] if len(parts) > 2 else "")
            try:
                ctypes.windll.user32.SetWindowPos(hwnd, ctypes.c_void_p(-2), 0, 0, 0, 0, 0x1 | 0x2 | 0x40)
            except Exception:
                pass
            break
