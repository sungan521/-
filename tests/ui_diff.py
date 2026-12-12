"""Render skin chrome and diff colors vs target.

Target css (x, y) <-> mine canvas (x, y-43).
Target img px: (2x-12.5, 2y).
"""
import sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
from PIL import Image
from nassync.skin import render_home_chrome

TARGET = __import__("os").environ.get("NASSYNC_UI_TARGET", "/Users/zelda/Library/Application Support/Xiaomi MiMo/attachments/images/mimo-paste-1797076091564-a4e77x.png")
TSH = 43

def tpx(tgt, cx, cy):
    x = min(max(int(round(cx * 2 - 12.5)), 0), tgt.size[0] - 1)
    y = min(max(int(round(cy * 2)), 0), tgt.size[1] - 1)
    return tgt.getpixel((x, y))

def mpx(mine, cx, cy):
    x = min(max(int(round(cx)), 0), mine.size[0] - 1)
    y = min(max(int(round(cy - TSH)), 0), mine.size[1] - 1)
    return mine.getpixel((x, y))

def d(a, b):
    return sum(abs(p - q) for p, q in zip(a, b))

mine = render_home_chrome().convert("RGB")
mine.save("/tmp/mine8.png")
tgt = Image.open(TARGET).convert("RGB")
print(f"mine {mine.size} target {tgt.size}")

POINTS = [  # css 坐标（目标图窗口坐标）
    ("左上bg", 30, 60), ("右上bg", 890, 60), ("左下bg", 30, 585), ("右下bg", 890, 585),
    ("英雄左", 360, 72), ("英雄下", 700, 150),
    ("玻璃空区1", 250, 110), ("玻璃空区2", 250, 300), ("玻璃空区3", 250, 430),
    ("导航行右", 250, 269), ("卡间空隙", 620, 310), ("底部条", 600, 578),
]
total = 0
fails = []
for name, x, y in POINTS:
    a = mpx(mine, x, y)
    b = tpx(tgt, x, y)
    dd = d(a, b)
    total += dd
    mark = "OK " if dd < 24 else "XX "
    line = f"{mark}{name:8s} Δ={dd:3d}  mine=#{a[0]:02X}{a[1]:02X}{a[2]:02X}  tgt=#{b[0]:02X}{b[1]:02X}{b[2]:02X}"
    print(line)
    if dd >= 24:
        fails.append(line)
print(f"total={total} fails={len(fails)}")

if "--grid" in sys.argv:
    print("\n-- grid css(y=43+..) --")
    gtotal = 0; n = 0
    for cy in range(55, 595, 30):
        row = []
        for cx in range(20, 910, 55):
            a = mpx(mine, cx, cy); b = tpx(tgt, cx, cy)
            dd = d(a, b); gtotal += dd; n += 1
            flag = " " if dd < 24 else "*"
            row.append(f"{flag}{dd}")
        print(f"y={cy:3d}: " + " ".join(f"{v:>4}" for v in row))
    print(f"grid avg Δ={gtotal/n:.1f}")
