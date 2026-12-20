"""最终验证修复后的 _confirm_pair：唯一标题避开与用户卡住弹窗的重名冲突。"""
import ctypes
import ctypes.wintypes as wt
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import customtkinter as ctk
from PIL import Image

import nassync.home as h
from tests.shot_v4 import FakeService, fake_config

# 给所有 CTkToplevel 标题加唯一前缀，FindWindowW 才能找到「我的」弹窗
_orig_init = ctk.CTkToplevel.__init__


def _patched_init(self, *a, **k):
    _orig_init(self, *a, **k)
    real_title = self.title()

    def set_title(t):
        ctk.CTkToplevel.title(self, "ZZT-" + t)
    self.title = set_title


ctk.CTkToplevel.__init__ = _patched_init

h.load_config = fake_config
win = h.HomeWindow(FakeService())
win.root.geometry("940x600+80+40")

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def printwindow(hwnd, out):
    hdc = user32.GetDC(0)
    mdc = gdi32.CreateCompatibleDC(hdc)
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h2 = r.right - r.left, r.bottom - r.top
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h2)
    old = gdi32.SelectObject(mdc, bmp)
    pw = user32.PrintWindow(hwnd, mdc, 2)
    gdi32.SelectObject(mdc, old)
    gdi32.DeleteDC(mdc)
    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h2
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h2 * 4)
    gdi32.GetDIBits(hdc, bmp, 0, h2, buf, ctypes.byref(bmi), 0)
    gdi32.DeleteObject(bmp)
    user32.ReleaseDC(0, hdc)
    img = Image.frombuffer("RGBA", (w, h2), buf.raw, "raw", "BGRA", 0, 1).convert("RGB")
    img.save(out)
    print(f"PrintWindow ret={pw} size={w}x{h2} saved {out}", flush=True)


def shooter():
    time.sleep(2.5)
    hwnd = user32.FindWindowW(None, "ZZT-确认同步对")
    print("hwnd:", hwnd, flush=True)
    if hwnd:
        user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x40)
        time.sleep(0.3)
        printwindow(hwnd, "fix_confirm_pw.png")
        from PIL import ImageGrab
        r = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        ImageGrab.grab().crop((r.left, r.top, r.right, r.bottom)).save("fix_confirm_screen.png")
        print("saved fix_confirm_screen.png", flush=True)
    else:
        print("window not found", flush=True)
    import os
    os._exit(0)


threading.Thread(target=shooter, daemon=True).start()
win.root.after(500, lambda: win._confirm_pair(r"E:\微云文件\B-高中物理题", "/B-高中物理题", "both"))
win.root.mainloop()
