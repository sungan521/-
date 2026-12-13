"""高级控件：PIL 渐变按钮（大厂主按钮质感）。

CTk 不支持渐变填充，用 PIL 画圆角渐变图 + CTkLabel 承载，
悬停时切换亮版图，点击回调。
"""

from __future__ import annotations

import sys
from typing import Callable

import customtkinter as ctk
from PIL import Image, ImageDraw

from .theme import ACCENT, ACCENT_2, ACCENT_HOVER, ACCENT_INK, BODY

_SS = 4  # 超采样


def _rgb(value) -> tuple:
    """主题色（#RRGGBB）→ (r, g, b)。"""
    if isinstance(value, str):
        h = value.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    return tuple(value)


def _gradient_pill(w: int, h: int, c1, c2, text: str,
                   text_color, hover: bool = False) -> Image.Image:
    c1, c2, text_color = _rgb(c1), _rgb(c2), _rgb(text_color)
    sw, sh = w * _SS, h * _SS
    img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    grad = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    for x in range(sw):
        k = x / max(1, sw - 1)
        col = tuple(int(a + (b - a) * k) for a, b in zip(c1, c2))
        for y in range(sh):
            grad.putpixel((x, y), (*col, 255))
    mask = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, sw - 1, sh - 1],
                                           radius=sh // 2, fill=255)
    img.paste(grad, (0, 0), mask)
    if hover:  # 悬停整体提亮
        white = Image.new("RGBA", (sw, sh), (255, 255, 255, 26))
        img.paste(Image.alpha_composite(img, white).convert("RGBA"), (0, 0), mask)
    d = ImageDraw.Draw(img)
    from PIL import ImageFont

    fnt = None
    if sys.platform == "darwin":
        # 裸文件名 PIL 在 macOS 解析不到系统字体，必须给绝对路径
        candidates = ["/System/Library/Fonts/PingFang.ttc",
                      "/System/Library/Fonts/STHeiti Light.ttc",
                      "/System/Library/Fonts/Hiragino Sans GB.ttc"]
    elif sys.platform == "win32":
        candidates = [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf",
                      "msyh.ttc"]
    else:
        candidates = ["/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                      "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]
    for name in candidates:
        try:
            fnt = ImageFont.truetype(name, int(13.5 * _SS))
            break
        except Exception:
            continue
    if fnt is None:
        fnt = ImageFont.load_default()
    bbox = d.textbbox((0, 0), text, font=fnt)
    d.text(((sw - (bbox[2] - bbox[0])) / 2, (sh - (bbox[3] - bbox[1])) / 2 - bbox[1]),
           text, font=fnt, fill=text_color)
    return img.resize((w, h), Image.LANCZOS)


class GradientButton:
    """渐变胶囊主按钮（视觉重心，只用于最重要的动作）。"""

    def __init__(self, master, text: str, width: int = 170, height: int = 48,
                 command: Callable[[], None] | None = None):
        self.command = command
        self.text = text          # 文案烘在图里，留一份引用供测试/辅助功能读取
        pil = _gradient_pill(width, height, ACCENT, ACCENT_2, text, ACCENT_INK)
        pil_hover = _gradient_pill(width, height, ACCENT_HOVER, ACCENT,
                                   text, ACCENT_INK, hover=True)
        self._img = ctk.CTkImage(light_image=pil, dark_image=pil, size=(width, height))
        self._img_hover = ctk.CTkImage(light_image=pil_hover, dark_image=pil_hover,
                                       size=(width, height))
        self.widget = ctk.CTkLabel(master, image=self._img, text="",
                                   fg_color="transparent", cursor="hand2")
        self.widget.bind("<Button-1>", lambda _e: self._click())
        self.widget.bind("<Enter>", lambda _e: self.widget.configure(image=self._img_hover))
        self.widget.bind("<Leave>", lambda _e: self.widget.configure(image=self._img))

    def _click(self) -> None:
        if self.command:
            self.command()

    def pack(self, **kw) -> None:
        self.widget.pack(**kw)

    def grid(self, **kw) -> None:
        self.widget.grid(**kw)
