"""品牌资源与窗口修饰：统一图标 + Win11 圆角。"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageTk

_ICON_PATH = Path(__file__).parent / "assets" / "icon.png"
_cache: dict[int, Image.Image] = {}
_photos: list = []  # 防止 PhotoImage 被回收


def app_icon(size: int = 256) -> Image.Image:
    if size not in _cache:
        _cache[size] = Image.open(_ICON_PATH).convert("RGBA").resize((size, size), Image.LANCZOS)
    return _cache[size]


def apply_rounded_corners(root) -> None:
    """Win11 DWM 圆角（失败静默，不影响功能）。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = root.winfo_id()
        outer = ctypes.windll.user32.GetParent(hwnd) or hwnd
        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        val = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            outer, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def polish_window(root) -> None:
    """统一窗口修饰：标题/任务栏图标 + 系统圆角。"""
    try:
        photo = ImageTk.PhotoImage(app_icon(32), master=root)
        root.iconphoto(True, photo)
        _photos.append(photo)
    except Exception:
        pass
    apply_rounded_corners(root)
