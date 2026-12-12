"""Headless full-UI composite: chrome + home.py text (mocked canvas) → /tmp/full.png"""
import sys, types
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import tkinter as tk
from PIL import Image, ImageTk
import nassync.skin as skin
import nassync.home as home

root = tk.Tk()
root.withdraw()

# record PhotoImage → PIL
_orig_init = ImageTk.PhotoImage.__init__
def _init(self, image=None, **kw):
    _orig_init(self, image, **kw)
    self._pil = image
ImageTk.PhotoImage.__init__ = _init

records = []
_by_id = {}
_orig_create = tk.Canvas.create_image
def _create(self, x, y, **kw):
    rec = {"photo": kw.get("image"), "x": x, "y": y, "anchor": kw.get("anchor", "c")}
    records.append(rec)
    item = _orig_create(self, x, y, **kw)
    _by_id[item] = rec
    return item
tk.Canvas.create_image = _create

_orig_conf = tk.Canvas.itemconfigure
def _conf(self, item, cnf=None, **kw):
    if isinstance(cnf, dict) and "image" in cnf:
        if item in _by_id:
            _by_id[item]["photo"] = cnf["image"]
    elif "image" in kw:
        if item in _by_id:
            _by_id[item]["photo"] = kw["image"]
    return _orig_conf(self, item, cnf, **kw)
tk.Canvas.itemconfigure = _conf

class MockService:
    phase = "idle"
    current_file = ""
    last_error = ""
    last_summary = ""
    last_status = ""
    last_files = 20945
    last_bytes = 44.4e9
    tx_up, tx_down = 12, 3
    last_skipped = []
    last_elapsed = 51.0
    pair_stats = {}
    def seconds_to_next(self):
        return 272
    def ts_status(self):
        return ("内置模式 · 已连接", True, "embedded")
    def sync_now(self):
        pass
    def toggle_pause(self):
        pass

w = home.HomeWindow.__new__(home.HomeWindow)
w.service = MockService()
w.on_settings = lambda: None
w._last_pairs_key = ""
w._net_snapshot = ("内置模式 · 已连接 · 100.95.107.86 · 2 台设备在线", "#1E9E3C")
w._items = {}
w._text_spec = {}
w._item_photos = {}
w._issues_shown = False
w.root = root
import customtkinter as ctk
ctk.set_appearance_mode("light")
w._build()
w._poll()          # 填充动态文案（root 随即销毁，不再循环）

# composite
chrome = skin.render_home_chrome(getattr(w, "_bg_rows", 3)).convert("RGBA")
for rec in records:
    photo, x, y, anchor = rec["photo"], rec["x"], rec["y"], rec["anchor"]
    img = getattr(photo, "_pil", None)
    if img is None:
        continue
    iw, ih = img.size
    if anchor == "w":
        pos = (int(x), int(y - ih / 2))
    elif anchor == "e":
        pos = (int(x - iw), int(y - ih / 2))
    elif anchor == "nw":
        pos = (int(x), int(y))
    else:
        pos = (int(x - iw / 2), int(y - ih / 2))
    chrome.alpha_composite(img, pos)
chrome.convert("RGB").save("/tmp/full.png")
print(f"composited {len(records)} items → /tmp/full.png  size={chrome.size}")
root.destroy()
