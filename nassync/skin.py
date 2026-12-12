"""流霞粉紫 · 静态真玻璃界面背景烘焙。

对齐 design-demos/第二季-静态真玻璃.html 的 B 变体（验收图
mimo-paste-1797076091564-a4e77x.png）。坐标＝HTML 窗口坐标 y-43
（原生标题栏占位，画布即内容区）。2x 超采样渲染。
"""

from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

# ---- 布局常量（HTML 坐标 − 43，单位 pt） ----
TITLE_H = 43
WIN_W, WIN_H = 920, 600 - TITLE_H  # 920×557

# 左侧浮空玻璃卡（HTML 26,62 252 宽；实测内容流高 392）
CARD_X, CARD_Y, CARD_W, CARD_H = 26, 62 - TITLE_H, 252, 392
CARD_PAD_X, CARD_PAD_T = 16, 18
BRAND_X, BRAND_Y = CARD_X + CARD_PAD_X, CARD_Y + CARD_PAD_T          # 42, 37
STATUS_X, STATUS_Y = CARD_X + CARD_PAD_X, 126 - TITLE_H               # 42, 83
STATUS_W, STATUS_H = CARD_W - 2 * CARD_PAD_X, 74                      # 220×74
NAV_X, NAV_Y = CARD_X + CARD_PAD_X, 212 - TITLE_H                     # 42, 169
NAV_W, NAV_H, NAV_GAP = STATUS_W, 34, 3
MINI_X, MINI_Y = CARD_X + CARD_PAD_X, 368 - TITLE_H                   # 42, 325
MINI_W, MINI_H = STATUS_W, 71

# 说明牌（HTML 26,508）
NOTE_X, NOTE_Y, NOTE_W, NOTE_H = 26, 508 - TITLE_H, 252, 55           # 465

# 右列内容（HTML left306 right22 top54 bottom16 → 306..898 × 54..584）
CONTENT_X, CONTENT_W = 306, 592
HERO_X, HERO_Y = 306, 54 - TITLE_H                                    # 306, 11
HERO_W, HERO_H = 592, 120
STAT_Y, STAT_H = 184 - TITLE_H, 56                                    # 141
STAT_GAP = 9
STAT_PILL_W = (CONTENT_W - 4 * STAT_GAP) / 5                          # 111.2
CARDS_Y = 253 - TITLE_H                                               # 210
CARD_H_ROW, CARD_GAP = 53, 10
RIBBON_Y = 584 - TITLE_H - 27                                         # 514
ACTIONS_Y = 480 - TITLE_H                                             # 功能按钮（目标图空区）
CHIP_W, CHIP_H = 82, 60

K = 2  # 超采样倍率


# ================= 基础绘制 =================

def _grad_linear(w: int, h: int, stops: list[tuple[tuple[int, int, int], float]],
                 angle_deg: float) -> Image.Image:
    """CSS linear-gradient(angle, c0 p0, ...)；angle 0deg=向上，顺时针。"""
    img = Image.new("RGB", (w, h))
    px = img.load()
    a = math.radians(angle_deg)
    dx, dy = math.sin(a), -math.cos(a)          # 渐变方向（屏幕坐标 y 向下）
    length = abs(w * math.sin(a)) + abs(h * math.cos(a))
    cx, cy = w / 2, h / 2
    # 归一化 stops（百分比）
    pts = sorted(((p, c) for c, p in stops), key=lambda t: t[0])
    for y in range(h):
        for x in range(w):
            t = ((x - cx) * dx + (y - cy) * dy) / length + 0.5
            t = min(1.0, max(0.0, t))
            if t <= pts[0][0]:
                c = pts[0][1]
            elif t >= pts[-1][0]:
                c = pts[-1][1]
            else:
                for i in range(len(pts) - 1):
                    p0, c0 = pts[i]
                    p1, c1 = pts[i + 1]
                    if p0 <= t <= p1:
                        f = (t - p0) / max(1e-6, p1 - p0)
                        c = tuple(int(c0[k] + (c1[k] - c0[k]) * f) for k in range(3))
                        break
            px[x, y] = c
    return img


def _grad(w: int, h: int, colors: list[tuple[int, int, int]], vertical: bool = False) -> Image.Image:
    """均匀多段渐变（水平/垂直）。"""
    n = len(colors) - 1
    stops = [(colors[i], i / n) for i in range(n + 1)]
    return _grad_linear(w, h, stops, 180 if vertical else 90)


def _radial_alpha(w: int, h: int, alpha: int, extent: float = 0.7) -> Image.Image:
    """CSS radial-gradient(circle, rgba(...,a), transparent 70%) 的 alpha 遮罩。
    circle 默认 farthest-corner：半径＝中心到角的距离。"""
    m = Image.new("L", (w, h), 0)
    px = m.load()
    cx, cy = w / 2, h / 2
    r100 = math.hypot(cx, cy)              # farthest-corner
    r_zero = extent * r100
    for y in range(h):
        dy2 = (y - cy) ** 2
        for x in range(w):
            d = math.sqrt((x - cx) ** 2 + dy2)
            if d < r_zero:
                px[x, y] = int(alpha * (1 - d / r_zero))
    return m


def _blob(canvas: Image.Image, cx: float, cy: float, w: float, h: float,
          color: tuple[int, int, int], alpha: int) -> None:
    """CSS 径向光晕斑：纯色 + 径向 alpha，叠加到 RGBA 画布。"""
    w_i, h_i = int(w), int(h)
    mask = _radial_alpha(w_i, h_i, alpha)
    layer = Image.new("RGBA", (w_i, h_i), (*color, 0))
    layer.putalpha(mask)
    canvas.alpha_composite(layer, (int(cx - w / 2), int(cy - h / 2)))


def _round_mask(size: tuple[int, int], radius: float) -> Image.Image:
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], int(radius), fill=255)
    return m


def _blit(img: Image.Image, rect, radius: float, fill, outline=None, width: int = 1) -> None:
    """PIL13 的 Draw 不做 alpha 混合——半透明圆角块须画在独立层再合成。"""
    x0, y0, x1, y1 = (int(math.floor(v)) for v in rect)
    pad = int(width) + 2
    box = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    layer = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    lx0, ly0 = pad, pad
    lx1 = lx0 + (x1 - x0)
    ly1 = ly0 + (y1 - y0)
    d.rounded_rectangle([lx0, ly0, lx1, ly1], int(radius), fill=fill, outline=outline, width=width)
    img.alpha_composite(layer, (box[0], box[1]))


def _soft_shadow(size: tuple[int, int], rect, radius: float, blur: float,
                 color: tuple[int, int, int], alpha: int) -> Image.Image:
    """CSS box-shadow 近似：blur≈2×stddev，故 PIL 模糊半径取 blur/2。"""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(rect, int(radius), fill=(*color, alpha))
    return layer.filter(ImageFilter.GaussianBlur(max(1.0, blur / 2)))


# ---- 文字精渲染（PIL 出图；跨平台字体级联 + 缺字兜底） ----
_FONT_CANDIDATES = {
    "bold": [
        "/System/Library/Fonts/Hiragino Sans GB.ttc",   # macOS W6（index 2）
        "C:/Windows/Fonts/msyhbd.ttc",                 # Windows 微软雅黑粗体
        "C:/Windows/Fonts/seguisb.ttf",
        "C:/Windows/Fonts/seguisym.ttf",               # ⚙ ↔ 等符号
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    ],
    "regular": [
        "/System/Library/Fonts/Hiragino Sans GB.ttc",   # macOS W3（index 0）
        "C:/Windows/Fonts/msyh.ttc",                   # Windows 微软雅黑
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/seguisym.ttf",               # ⚙ ↔ 等符号
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
}
_FACES = {"regular": 0, "bold": 2}   # Hiragino ttc 的字面索引；其它字体一律 0
_font_cache: dict = {}


def _font(size: int, weight: str = "regular"):
    key = (int(size), weight)
    if key not in _font_cache:
        fnt = None
        for path in _FONT_CANDIDATES.get(weight, _FONT_CANDIDATES["regular"]):
            try:
                idx = _FACES.get(weight, 0) if "Hiragino" in path else 0
                fnt = ImageFont.truetype(path, int(size), index=idx)
                break
            except Exception:
                continue
        if fnt is None:
            try:
                fnt = ImageFont.load_default()
            except Exception:
                fnt = None
        _font_cache[key] = fnt
    return _font_cache[key]


def _sf_font(size: int):
    key = ("sf", int(size))
    if key not in _font_cache:
        try:
            _font_cache[key] = ImageFont.truetype("/System/Library/Fonts/SFNS.ttf", int(size))
        except Exception:
            _font_cache[key] = _font(size)
    return _font_cache[key]


def _sym_font(size: int):
    key = ("sym", int(size))
    if key not in _font_cache:
        fnt = None
        for path in ("/System/Library/Fonts/Apple Symbols.ttf",
                     "C:/Windows/Fonts/seguisym.ttf"):
            try:
                fnt = ImageFont.truetype(path, int(size))
                break
            except Exception:
                continue
        _font_cache[key] = fnt if fnt is not None else _sf_font(size)
    return _font_cache[key]


_NONCHAR = chr(0xFDD0)


def _has_glyph(fnt, ch: str) -> bool:
    """字形存在＝渲染结果不是 .notdef 豆腐块（比较实际像素）。"""
    ref = Image.Image()._new(fnt.getmask(_NONCHAR))
    m = Image.Image()._new(fnt.getmask(ch))
    return ref.size != m.size or ref.tobytes() != m.tobytes()


def _pick_font(px: int, ch: str, weight: str):
    """缺字级联：Hiragino → SFNS → Apple Symbols。全缺返回 None。"""
    for fnt in (_font(px, weight), _sf_font(px), _sym_font(px)):
        if _has_glyph(fnt, ch):
            return fnt
    return None


def text_png(text: str, size: float, color: str, weight: str = "regular",
             tracking: float = 0.0, opacity: float = 1.0) -> Image.Image | None:
    """2x 超采样渲染一行文字 → 1x 透明 PNG（缺字自动切 SF 字体）。"""
    return text_run_png([(text, color, weight)], size, tracking, opacity)


def text_run_png(runs: list[tuple[str, str, str]], size: float,
                 tracking: float = 0.0, opacity: float = 1.0) -> Image.Image | None:
    """一行混排（多段不同颜色/字重）→ 1x 透明 PNG。runs=[(text, color, weight), ...]"""
    if not any(t for t, _c, _w in runs):
        return None
    S = 2
    px = int(size * S)
    tr = tracking * S   # CSS letter-spacing 为绝对 px，2x 下乘 2
    chars: list[tuple[str, str, str]] = []
    for t, c, w in runs:
        for ch in t:
            chars.append((ch, c, w))
    f_cache = {}
    widths = []
    for ch, _c, w in chars:
        if ch.isspace():
            fnt = f_cache.get(w) or _font(px, w)
            f_cache[w] = fnt
            widths.append(fnt.getlength(ch))
        else:
            use = _pick_font(px, ch, w) or _font(px, w)
            widths.append(use.getlength(ch))
    total = int(sum(widths) + tr * max(0, len(chars) - 1)) + px
    bbox = _font(px).getbbox("国Ay")
    h = bbox[3] - bbox[1] + int(px * 0.5)
    img = Image.new("RGBA", (max(1, total), max(1, h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x = px * 0.15
    base_y = int(px * 0.2) - bbox[1]
    for (ch, color, weight), w in zip(chars, widths):
        if ch.isspace():
            x += w + tr
            continue
        use = _pick_font(px, ch, weight)
        if use is None:
            x += w + tr
            continue
        rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5)) if color.startswith("#") else (255, 255, 255)
        d.text((x, base_y), ch, font=use, fill=(*rgb, 255))
        x += w + tr
    out = img.resize((max(1, img.width // S), max(1, img.height // S)), Image.LANCZOS)
    if opacity < 1.0:
        a = out.getchannel("A").point(lambda v: int(v * opacity))
        out.putalpha(a)
    # 裁到墨迹边界：anchor="w" 即「墨迹左端/垂直居中」，与测量值对齐
    bbox = out.getchannel("A").getbbox()
    if bbox:
        out = out.crop(bbox)
    return out


# ================= 整窗背景烘焙 =================

def render_home_chrome(n_card_rows: int = 3) -> Image.Image:
    """渲染整窗静态背景（WIN_W×WIN_H RGBA，内部 2x 超采样）。
    n_card_rows：右侧明细卡行数（随同步对数量变化，1..3）。"""
    W, H = WIN_W * K, WIN_H * K
    S = K

    # 窗底：linear-gradient(180deg,#FBEFF5,#F6E4F0)
    img = _grad(W, H, [(0xFB, 0xEF, 0xF5), (0xF6, 0xE4, 0xF0)], vertical=True).convert("RGBA")

    # 背景光晕（.bgfx .blob：circle farthest-corner 到 70% 透明）
    # b1 420² @(-60,-80) → 中心(150,130)；b2 360² @(60,120) → (240,300)；b3 520×420 @(right -90,top -110) → 中心(750,100)
    _blob(img, 150 * S, (130 - TITLE_H) * S, 420 * S, 420 * S, (255, 140, 110), 128)
    _blob(img, 240 * S, (300 - TITLE_H) * S, 360 * S, 360 * S, (232, 88, 168), 92)
    _blob(img, 750 * S, (100 - TITLE_H) * S, 520 * S, 420 * S, (139, 92, 246), 89)

    # ---- 英雄带：linear-gradient(122deg,#FF7A6B 0%,#E858A8 44%,#8B5CF6 100%) ----
    hero = _grad_linear(HERO_W * S, HERO_H * S,
                        [((0xFF, 0x7A, 0x6B), 0.0), ((0xE8, 0x58, 0xA8), 0.44),
                         ((0x8B, 0x5C, 0xF6), 1.0)], 122).convert("RGBA")
    img.alpha_composite(_soft_shadow(
        (W, H), [HERO_X * S, (HERO_Y + 18) * S,
                 (HERO_X + HERO_W) * S, (HERO_Y + HERO_H + 18) * S],
        18 * S, 42 * S, (200, 60, 140), 82))
    himg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    himg.paste(hero, (HERO_X * S, HERO_Y * S),
               _round_mask((HERO_W * S, HERO_H * S), 18 * S))
    img.alpha_composite(himg)

    # 英雄带右上三胶囊：rgba(255,255,255,.16) + 1px rgba(255,255,255,.26)
    chip_y = HERO_Y + (HERO_H - CHIP_H) / 2
    for i in range(3):
        cx = HERO_X + HERO_W - 22 - CHIP_W - (2 - i) * (CHIP_W + 9)
        _blit(img, [cx * S, chip_y * S, (cx + CHIP_W) * S, (chip_y + CHIP_H) * S], 12 * S,
              (255, 255, 255, 41), (255, 255, 255, 66), 1 * S)

    # ---- 统计五格：rgba(255,255,255,.8) + 1px rgba(232,88,168,.18) ----
    for i in range(5):
        x = CONTENT_X + i * (STAT_PILL_W + STAT_GAP)
        _blit(img, [x * S, STAT_Y * S, (x + STAT_PILL_W) * S, (STAT_Y + STAT_H) * S], 12 * S,
              (255, 255, 255, 204), (232, 88, 168, 46), 1 * S)

    # ---- 明细卡 ×N：rgba(255,255,255,.85) + 1px rgba(232,88,168,.16) + 7px 渐变圆点 ----
    for i in range(max(1, min(3, n_card_rows))):
        y = CARDS_Y + i * (CARD_H_ROW + CARD_GAP)
        _blit(img, [CONTENT_X * S, y * S, (CONTENT_X + CONTENT_W) * S, (y + CARD_H_ROW) * S], 13 * S,
              (255, 255, 255, 217), (232, 88, 168, 41), 1 * S)
        dot = _grad_linear(7 * S, 7 * S,
                           [((0xFF, 0x7A, 0x6B), 0.0), ((0x8B, 0x5C, 0xF6), 1.0)], 135)
        dy = y + 17.5 - 3.5
        img.paste(dot.convert("RGBA"), ((CONTENT_X + 15) * S, int(dy * S)),
                  _round_mask((7 * S, 7 * S), 4 * S))

    # ---- 按钮（功能保留；目标图此区为空） ----
    grad_btn = _grad_linear(176 * S, 46 * S,
                            [((0xFF, 0x8A, 0x76), 0.0), ((0xE8, 0x58, 0xA8), 0.5),
                             ((0x8B, 0x5C, 0xF6), 1.0)], 100).convert("RGBA")
    img.alpha_composite(_soft_shadow(
        (W, H), [HERO_X * S, (ACTIONS_Y + 10) * S, (HERO_X + 176) * S, (ACTIONS_Y + 62) * S],
        23 * S, 24 * S, (140, 50, 110), 70))
    img.paste(grad_btn, (HERO_X * S, ACTIONS_Y * S), _round_mask((176 * S, 46 * S), 23 * S))
    _blit(img, [(HERO_X + 192) * S, ACTIONS_Y * S,
                (HERO_X + 310) * S, (ACTIONS_Y + 46) * S], 23 * S,
          (255, 255, 255, 245), (232, 200, 222, 255))

    # ---- 浮空玻璃卡（背景穿层 + 磨砂克隆光晕 + 白纱 + 高光条） ----
    cr = [CARD_X * S, CARD_Y * S, (CARD_X + CARD_W) * S, (CARD_Y + CARD_H) * S]
    # 背景穿层：先取卡片处真实背景（此时阴影未画），再叠 rgba(255,255,255,.16)
    base = img.convert("RGB").crop(tuple(cr))
    card = base.convert("RGBA")
    veil_bg = Image.new("RGBA", card.size, (255, 255, 255, 41))
    card.alpha_composite(veil_bg)

    # 磨砂层（.frost inset -70px；fb1/fb2/fb3；blur 26px saturate 1.5）
    ext = 70 * S
    fw, fh = card.size[0] + 2 * ext, card.size[1] + 2 * ext
    frost = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
    # frost 局部坐标＝卡外扩 70 后的坐标系；fb 位置按 CSS 折算
    # fb1 420² @ frost(-130,-10) → 局部中心 (80,200)
    _blob(frost, 80 * S, 200 * S, 420 * S, 420 * S, (255, 140, 110), 153)
    # fb2 360² @ frost(-10,190) → 局部中心 (170,370)
    _blob(frost, 170 * S, 370 * S, 360 * S, 360 * S, (232, 88, 168), 115)
    # fb3 520×420 @ frost(214,-40) → 局部中心 (474,170)
    _blob(frost, 474 * S, 170 * S, 520 * S, 420 * S, (139, 92, 246), 115)
    frost = ImageEnhance.Color(frost.filter(ImageFilter.GaussianBlur(13 * S))).enhance(1.5)
    card.alpha_composite(frost.crop((ext, ext, ext + card.size[0], ext + card.size[1])))

    # 白纱 veil：linear-gradient(160deg, rgba(255,255,255,.28), rgba(255,255,255,.12) 60%, rgba(255,255,255,.2))
    veil = _grad_linear(card.size[0], card.size[1],
                        [((255, 255, 255), 0.0), ((255, 255, 255), 0.6),
                         ((255, 255, 255), 1.0)], 160).convert("RGBA")
    va = _grad_linear(card.size[0], card.size[1],
                      [((0x47, 0x47, 0x47), 0.0), ((0x1F, 0x1F, 0x1F), 0.6),
                       ((0x33, 0x33, 0x33), 1.0)], 160)  # 灰度当 alpha 用
    veil.putalpha(va.convert("L"))
    card.alpha_composite(veil)

    # 高光条 sheen：105deg 白 14% 带，宽 72，skewX(-16deg)，位于 left 34
    sheen = Image.new("RGBA", card.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sheen)
    x0 = 34 * S
    sd.polygon([(x0, -20 * S), (x0 + 72 * S, -20 * S),
                (x0 + 72 * S - 40 * S, card.size[1] + 20 * S),
                (x0 - 40 * S, card.size[1] + 20 * S)], fill=(255, 255, 255, 14))
    sheen = sheen.filter(ImageFilter.GaussianBlur(10 * S))
    card.alpha_composite(sheen)

    # 内描边 inset 高光 + 外框 1px rgba(255,255,255,.6)
    edge = Image.new("RGBA", card.size, (0, 0, 0, 0))
    ed = ImageDraw.Draw(edge)
    ed.rounded_rectangle([0, 0, card.size[0] - 1, card.size[1] - 1], 22 * S,
                         outline=(255, 255, 255, 153), width=1 * S)
    ed.line([12 * S, 1 * S, card.size[0] - 12 * S, 1 * S], fill=(255, 255, 255, 140), width=1 * S)
    ed.line([12 * S, card.size[1] - 2 * S, card.size[0] - 12 * S, card.size[1] - 2 * S],
            fill=(0, 0, 0, 46), width=1 * S)
    card.alpha_composite(edge)
    # 外影：0 28px 52px rgba(0,0,0,.36) + 0 3px 10px rgba(0,0,0,.2)
    # CSS 中阴影在元素背后——盖在右列左缘（z-index 6>2）但不进卡片内部
    img.alpha_composite(_soft_shadow(
        (W, H), [cr[0], cr[1] + 28 * S, cr[2], cr[3] + 28 * S],
        22 * S, 52 * S, (0, 0, 0), 92))
    img.alpha_composite(_soft_shadow(
        (W, H), [cr[0], cr[1] + 3 * S, cr[2], cr[3] + 3 * S],
        22 * S, 10 * S, (0, 0, 0), 51))
    cmask = _round_mask((CARD_W * S, CARD_H * S), 22 * S)
    img.paste(card, (CARD_X * S, CARD_Y * S), cmask)

    # ---- 玻璃卡内层控件（实色，不嵌套玻璃） ----
    # 状态块 rgba(232,88,168,.18)
    _blit(img, [STATUS_X * S, STATUS_Y * S,
                (STATUS_X + STATUS_W) * S, (STATUS_Y + STATUS_H) * S], 13 * S,
          (232, 88, 168, 46))
    # 导航行：未选 rgba(255,255,255,.52)；选中 linear-gradient(100deg,#E858A8,#8B5CF6)
    for i in range(4):
        y = NAV_Y + i * (NAV_H + NAV_GAP)
        if i == 0:
            sel = _grad_linear(NAV_W * S, NAV_H * S,
                               [((0xE8, 0x58, 0xA8), 0.0), ((0x8B, 0x5C, 0xF6), 1.0)], 100)
            img.paste(sel.convert("RGBA"),
                      (NAV_X * S, int(y * S)),
                      _round_mask((NAV_W * S, NAV_H * S), 10 * S))
        else:
            _blit(img, [NAV_X * S, y * S, (NAV_X + NAV_W) * S, (y + NAV_H) * S], 10 * S,
                  (255, 255, 255, 133))
        # 小图标 14×14 r5：linear-gradient(135deg,#FF9A7B,#8B5CF6)
        ic = _grad_linear(14 * S, 14 * S,
                          [((0xFF, 0x9A, 0x7B), 0.0), ((0x8B, 0x5C, 0xF6), 1.0)], 135)
        img.paste(ic.convert("RGBA"),
                  ((NAV_X + 11) * S, int((y + (NAV_H - 14) / 2) * S)),
                  _round_mask((14 * S, 14 * S), 5 * S))
    # 快览 rgba(255,255,255,.45)
    _blit(img, [MINI_X * S, MINI_Y * S,
                (MINI_X + MINI_W) * S, (MINI_Y + MINI_H) * S], 11 * S,
          (255, 255, 255, 115))

    # ---- 说明牌：rgba(255,255,255,.6) + 1px rgba(232,88,168,.16) ----
    _blit(img, [NOTE_X * S, NOTE_Y * S,
                (NOTE_X + NOTE_W) * S, (NOTE_Y + NOTE_H) * S], 13 * S,
          (255, 255, 255, 153), (232, 88, 168, 41))

    return img.resize((WIN_W, WIN_H), Image.LANCZOS)
