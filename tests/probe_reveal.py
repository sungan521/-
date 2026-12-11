"""终极验证：① Win32 API 返回值 ② 双击事件绑定 ③ 截屏确认文件被选中。"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import customtkinter as ctk
from PIL import ImageGrab

from nassync.issues import IssuesWindow

# 准备刁钻测试文件：空格 + 中文 + 全角括号 + 子目录
d = Path(os.environ["TEMP"]) / "定位测试 目录（副本）"
(d / "子目录 也带空格").mkdir(parents=True, exist_ok=True)
f = d / "子目录 也带空格" / "带空格 测试（副本）.txt"
f.write_text("reveal-probe", encoding="utf-8")

# ① Win32 系统调用返回值（可断言的成功证据）
ok_api = IssuesWindow._reveal_win_select(f)
print("① SHOpenFolderAndSelectItems 返回:", ok_api, "(True=系统确认定位成功)")
assert ok_api, "Win32 API 定位失败"

# ② 完整 _reveal 链路
ok = IssuesWindow._reveal(str(d), str(f.relative_to(d)).replace("\\", "/"))
print("② _reveal 返回:", ok)
assert ok

time.sleep(2)
shot = ImageGrab.grab()
out = Path(__file__).resolve().parents[1] / "probe_reveal_screen.png"
shot.save(out)
print("③ 截屏已存:", out)

# ④ 双击事件绑定是否真的触发 _reveal
root = ctk.CTk()
root.geometry("1x1+-100+-100")
root.update()
calls = []
orig = IssuesWindow._reveal
IssuesWindow._reveal = staticmethod(lambda *a, **k: calls.append(a) or True)
try:
    w = IssuesWindow(root, [(str(d), str(f.relative_to(d)).replace("\\", "/"), "测试")])
    w.win.geometry("720x300+-100+-100")
    w.win.update()
    row = w.listbox.winfo_children()[0]
    for widget in [row] + list(row.winfo_children()):
        try:
            widget.event_generate("<Double-Button-1>", x=6, y=6)
        except Exception:
            pass
    root.update()
    print("④ 双击事件触发 _reveal 次数:", len(calls), "（>0 = 绑定生效）")
finally:
    IssuesWindow._reveal = orig
    w.win.destroy()
    root.destroy()
