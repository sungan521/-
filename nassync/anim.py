"""同步动画渲染器：PIL 逐帧绘制，2x 超采样 + 高斯模糊辉光。

画面构成（居中徽章式，大构图）：
  - 径向辉光（高斯模糊，无色带）
  - 三层轨道粒子环（不同速度方向，闪烁呼吸）
  - 虚线弧环（同步时加速变亮）
  - 进度弧（同步时显示，带发光弧头）
  - 螺旋飞行的「传输包」+ 辉光拖尾
  - 外围星光（常驻）
  - 中心圆盘 + 同步双箭头徽标（同步时旋转）

energy: 0=暂停 0.25=空闲 0.6=轻度 1.0=全速同步
progress: -1 不显示进度弧；0..1 显示
alert: True 主色偏红（出错）
"""

from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFilter

SS = 1.5  # 超采样（2x 画质差别不大，CPU 省 44%）

MINT = (94, 234, 212)
SKY = (125, 211, 252)
CORAL = (251, 113, 133)
CORE_BG = (12, 15, 16)

_GLOW_LUT = [int(v * 0.62) for v in range(256)]   # 辉光压暗 LUT，预建一次


def _mix(c1, c2, k: float):
    return tuple(int(a + (b - a) * k) for a, b in zip(c1, c2))


def _ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


class SyncAnimator:
    def __init__(self, size: tuple[int, int] = (420, 300)):
        self.w, self.h = size
        self.sw, self.sh = int(size[0] * SS), int(size[1] * SS)
        # 光晕遮罩只算一次（80px 高斯模糊很贵，不能每帧重算）
        self._aura_mask = self._build_aura_mask()

    def _build_aura_mask(self) -> Image.Image:
        cx, cy = self.sw / 2, self.sh / 2 - 6 * SS
        mask = Image.new("L", (self.sw, self.sh), 0)
        md = ImageDraw.Draw(mask)
        r = int(180 * SS)          # 取能量最大时的半径
        md.ellipse([cx - r, cy - r, cx + r, cy + r], fill=40)
        return mask.filter(ImageFilter.GaussianBlur(40 * SS))

    # ------------------------------------------------------------------

    def render(self, t: float, energy: float = 0.25, progress: float = -1.0,
               alert: bool = False) -> Image.Image:
        e = _ease(energy)
        accent = MINT if not alert else CORAL
        accent2 = SKY if not alert else _mix(CORAL, (255, 196, 120), 0.55)

        img = Image.new("RGBA", (self.sw, self.sh), (0, 0, 0, 0))
        glow = Image.new("RGBA", (self.sw, self.sh), (0, 0, 0, 0))

        cx, cy = self.sw / 2, self.sh / 2 - 6 * SS

        # ① 径向辉光（柔和底色）
        self._aura(img, cx, cy, e, accent)

        def paint(d: ImageDraw.ImageDraw) -> None:
            self._sparkles(d, cx, cy, t, e, accent2, faint=False)
            self._ring_dots(d, cx, cy, t, e, accent, accent2)
            self._dash_ring(d, cx, cy, t, e, accent, dim=(progress >= 0))
            if progress >= 0:
                self._progress_arc(d, cx, cy, progress, e, accent)
            if e > 0.4:
                self._packets(d, cx, cy, t, e, accent, accent2)

        # ② 辉光层：同样的形状模糊后压暗，形成光晕
        paint(ImageDraw.Draw(glow))
        glow = glow.filter(ImageFilter.GaussianBlur(1.8 * SS))
        glow.putalpha(glow.getchannel("A").point(_GLOW_LUT))
        img.alpha_composite(glow)

        # ③ 清晰层：光晕垫底 → 光环/进度 → 核心盘（ImageDraw 直写像素，
        #    被后画的不透明图形覆盖会「擦掉」，所以顺序很关键）
        d = ImageDraw.Draw(img)
        self._core_halo(d, cx, cy, e, accent)
        paint(d)
        self._core_body(d, cx, cy, t, e, accent)

        return img.resize((self.w, self.h), Image.BILINEAR)

    # ----------------- 各图层 -----------------

    def _aura(self, img: Image.Image, cx, cy, e, accent) -> None:
        """真实径向渐变：复用预计算的模糊遮罩，按能量调强度。"""
        tint = _mix(accent, (24, 34, 36), 0.84)
        factor = (16 + 24 * e) / 40.0
        mask = self._aura_mask.point(lambda v: int(v * factor))
        aura = Image.new("RGBA", (self.sw, self.sh), (*tint, 0))
        aura.putalpha(mask)
        img.alpha_composite(aura)

    def _sparkles(self, d, cx, cy, t, e, accent2, faint: bool = True) -> None:
        n = 9
        for i in range(n):
            base = i * 2.399
            rad = (132 + 42 * math.sin(i * 1.7)) * SS
            a = base + t * (0.055 + 0.02 * i) * (0.45 + e)
            x = cx + rad * math.cos(a)
            y = cy + rad * math.sin(a) * 0.88
            tw = 0.5 + 0.5 * math.sin(t * (1.05 + 0.12 * i) + i * 2.1)
            size = (1.0 + 1.5 * tw) * SS
            alpha = int((34 + 58 * tw) * (0.5 + 0.5 * e))
            d.ellipse([x - size, y - size, x + size, y + size], fill=(*accent2, alpha))

    def _ring_dots(self, d, cx, cy, t, e, accent, accent2) -> None:
        rings = [
            (150, 56, 0.16, 1.0, 0.0),
            (124, 42, -0.12, 0.9, 1.7),
            (100, 32, 0.22, 0.82, 3.1),
        ]
        for r_base, n, speed, size_k, phase in rings:
            r = r_base * SS
            for i in range(n):
                ang = t * speed * (0.35 + 1.5 * e) * math.tau + i * math.tau / n + phase
                x = cx + r * math.cos(ang)
                y = cy + r * math.sin(ang) * 0.93
                tw = 0.5 + 0.5 * math.sin(t * (1.3 + 0.2 * e) + i * 1.31 + phase * 2)
                size = (1.05 + 1.15 * tw) * size_k * SS
                alpha = int((34 + 72 * tw) * (0.42 + 0.58 * e))
                col = accent if (i % 3) else accent2
                d.ellipse([x - size, y - size, x + size, y + size], fill=(*col, alpha))

    def _dash_ring(self, d, cx, cy, t, e, accent, dim: bool = False) -> None:
        r = 92 * SS
        width = max(2, int((1.5 + 1.3 * e) * SS))
        segs = 5
        span = 42
        rot = t * (7 + 36 * e)
        alpha = int((52 + 118 * e) * (0.42 if dim else 1.0))
        for k in range(segs):
            a0 = rot + k * (360 / segs)
            d.arc([cx - r, cy - r, cx + r, cy + r], a0, a0 + span,
                  fill=(*accent, alpha), width=width)

    def _progress_arc(self, d, cx, cy, progress, e, accent) -> None:
        r = 72 * SS
        width = max(4, int(5.2 * SS))
        span = 360 * max(0.0, min(1.0, progress))
        d.arc([cx - r, cy - r, cx + r, cy + r], 0, 360, fill=(*accent, 46), width=width)
        if span <= 0.5:
            return
        d.arc([cx - r, cy - r, cx + r, cy + r], -90, -90 + span,
              fill=(*accent, 245), width=width)
        ang = math.radians(-90 + span)
        hx, hy = cx + r * math.cos(ang), cy + r * math.sin(ang)
        hs = width * 1.25
        d.ellipse([hx - hs, hy - hs, hx + hs, hy + hs], fill=(*accent, 255))

    def _packets(self, d, cx, cy, t, e, accent, accent2) -> None:
        """沿螺旋轨道由外向内飞行的传输包 + 渐隐拖尾。"""
        count = 3
        for p in range(count):
            phase = p / count
            cyc = (t * (0.26 + 0.09 * p) + phase) % 1.0
            k = cyc
            col = accent if p % 2 == 0 else accent2
            for tr in range(12, -1, -1):
                kt = k - tr * 0.017
                if kt < 0:
                    continue
                rt = (152 - 82 * kt) * SS
                at = (phase * math.tau + kt * 2.6 + t * 0.32 * (0.5 + e))
                tx = cx + rt * math.cos(at)
                ty = cy + rt * math.sin(at) * 0.93
                fade = 1 - tr / 13
                size = (1.3 + 3.9 * fade ** 1.5) * SS
                alpha = int(250 * fade ** 1.15 *
                            math.sin(math.pi * min(1.0, kt * 1.12)) * (0.4 + 0.6 * e))
                if alpha <= 6:
                    continue
                d.ellipse([tx - size, ty - size, tx + size, ty + size], fill=(*col, alpha))
                if tr == 0:
                    cs = size * 0.48
                    d.ellipse([tx - cs, ty - cs, tx + cs, ty + cs],
                              fill=(240, 255, 252, min(255, alpha + 40)))

    def _core_halo(self, d, cx, cy, e, accent) -> None:
        """核心外圈柔光（必须画在进度环之前，否则会把它盖掉）。"""
        for i in range(5, 0, -1):
            r = (56 + i * 4) * SS
            a = int(6 + 16 * e * (1 - i / 6))
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*accent, a))

    def _core_body(self, d, cx, cy, t, e, accent) -> None:
        r = 50 * SS
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*CORE_BG, 252))
        d.ellipse([cx - r, cy - r, cx + r, cy + r],
                  outline=(*accent, int(80 + 110 * e)), width=max(1, int(1.6 * SS)))
        # 呼吸内环
        breathe = 0.5 + 0.5 * math.sin(t * (0.75 + 1.5 * e))
        r2 = (36 + 3.5 * breathe) * SS
        d.ellipse([cx - r2, cy - r2, cx + r2, cy + r2],
                  outline=(*accent, int(24 + 46 * breathe * (0.4 + e))),
                  width=max(1, int(1.1 * SS)))
        # 同步徽标
        spin = t * (10 + 150 * e) if e > 0.02 else t * 1.6
        self._sync_glyph(d, cx, cy, spin, accent, e)

    def _sync_glyph(self, d, cx, cy, angle_deg, accent, e) -> None:
        r = 23 * SS
        width = max(2, int((2.3 + 1.0 * e) * SS))
        alpha = int(185 + 65 * e)
        for k in (0, 180):
            a0 = angle_deg + k + 20
            a1 = angle_deg + k + 160
            d.arc([cx - r, cy - r, cx + r, cy + r], a0, a1,
                  fill=(*accent, alpha), width=width)
            self._arrow_head(d, cx, cy, r, a1, width, (*accent, alpha))

    @staticmethod
    def _arrow_head(d, cx, cy, r, end_deg, width, fill) -> None:
        rad = math.radians(end_deg)
        px, py = cx + r * math.cos(rad), cy + r * math.sin(rad)
        tx, ty = -math.sin(rad), math.cos(rad)
        nx, ny = math.cos(rad), math.sin(rad)
        hw = width * 1.6
        p1 = (px + tx * hw * 1.15, py + ty * hw * 1.15)
        p2 = (px - tx * hw * 0.35 + nx * hw * 0.85, py - ty * hw * 0.35 + ny * hw * 0.85)
        p3 = (px - tx * hw * 0.35 - nx * hw * 0.85, py - ty * hw * 0.35 - ny * hw * 0.85)
        d.polygon([p1, p2, p3], fill=fill)


class NetworkAnimator:
    """组网面板的小徽章：中心节点 + 按在线设备数点亮的轨道光点。"""

    def __init__(self, size: tuple[int, int] = (260, 150)):
        self.w, self.h = size
        self.sw, self.sh = int(size[0] * SS), int(size[1] * SS)

    def render(self, t: float, online: int = 0, connected: bool = True) -> Image.Image:
        e = 1.0 if connected else 0.12
        accent = MINT if connected else (110, 122, 128)

        img = Image.new("RGBA", (self.sw, self.sh), (0, 0, 0, 0))
        glow = Image.new("RGBA", (self.sw, self.sh), (0, 0, 0, 0))

        cx, cy = self.sw / 2, self.sh / 2

        def paint(d: ImageDraw.ImageDraw) -> None:
            # 轨道光点：一颗 = 一个在线设备（含自己）
            n = max(0, min(12, online))
            for i in range(n):
                r = (34 + 8 * (i % 3)) * SS
                speed = 0.5 + 0.06 * i
                ang = t * speed * (0.3 + 0.7 * e) + i * 2.399
                x = cx + r * math.cos(ang)
                y = cy + r * math.sin(ang) * 0.72
                tw = 0.5 + 0.5 * math.sin(t * 1.7 + i * 1.3)
                size = (1.6 + 1.4 * tw) * SS
                d.ellipse([x - size, y - size, x + size, y + size],
                          fill=(*accent, int((120 + 90 * tw) * (0.4 + 0.6 * e))))
            # 中心节点
            core = 13 * SS
            d.ellipse([cx - core, cy - core, cx + core, cy + core],
                      fill=(*accent, int(210 * (0.35 + 0.65 * e))))
            d.ellipse([cx - core, cy - core, cx + core, cy + core],
                      outline=(*accent, int(160 * (0.35 + 0.65 * e))), width=int(1.4 * SS))
            breathe = 0.5 + 0.5 * math.sin(t * (1.1 + e))
            ring = (core + (4 + 3 * breathe) * SS)
            d.ellipse([cx - ring, cy - ring, cx + ring, cy + ring],
                      outline=(*accent, int((30 + 60 * breathe) * (0.3 + 0.7 * e))),
                      width=max(1, int(1.1 * SS)))

        paint(ImageDraw.Draw(glow))
        glow = glow.filter(ImageFilter.GaussianBlur(2.2 * SS))
        glow.putalpha(glow.getchannel("A").point(_GLOW_LUT))
        img.alpha_composite(glow)
        paint(ImageDraw.Draw(img))

        return img.resize((self.w, self.h), Image.BILINEAR)


def render_strip(modes: list[tuple[str, float, float]], path: str,
                 size: tuple[int, int] = (420, 300)) -> None:
    """调试用：多帧拼横条存盘。"""
    from PIL import ImageDraw

    an = SyncAnimator(size)
    tiles = []
    for i, (label, e, p) in enumerate(modes):
        frame = an.render(t=i * 1.7 + 0.6, energy=e, progress=p)
        tile = Image.new("RGB", size, (27, 29, 31))
        tile.paste(frame, (0, 0), frame)
        ImageDraw.Draw(tile).text((10, 8), label, fill=(180, 190, 195))
        tiles.append(tile)
    strip = Image.new("RGB", (size[0] * len(tiles), size[1]))
    for i, tile in enumerate(tiles):
        strip.paste(tile, (i * size[0], 0))
    strip.save(path)
