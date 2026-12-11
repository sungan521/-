"""双击绑定验证：把事件打到真实鼠标命中的内部控件（CTk 是复合控件）。"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import customtkinter as ctk

from nassync.issues import IssuesWindow

d = Path(os.environ["TEMP"]) / "定位测试 目录（副本）"
rel = "子目录 也带空格/带空格 测试（副本）.txt"

root = ctk.CTk()
root.geometry("1x1+-100+-100")
root.update()

calls = []
orig = IssuesWindow._reveal
IssuesWindow._reveal = staticmethod(lambda *a, **k: calls.append(a) or True)

try:
    w = IssuesWindow(root, [(str(d), rel, "测试")])
    w.win.geometry("720x300+-100+-100")
    w.win.update()

    def walk(widget):
        yield widget
        try:
            children = widget.winfo_children()
        except Exception:
            return
        for ch in children:
            yield from walk(ch)

    hits = []
    errors = set()
    for widget in walk(w.win):
        cls = widget.winfo_class()
        for target in (widget, getattr(widget, "_canvas", None), getattr(widget, "_label", None)):
            if target is None:
                continue
            try:
                # Tk 不接受 <Double-Button-1> 合成：连发两次单击让 Tk 自己判定为双击
                target.event_generate("<Button-1>", x=6, y=6)
                target.event_generate("<Button-1>", x=6, y=6)
                hits.append(cls)
            except Exception as e:
                errors.add(f"{cls}: {e}")
    root.update()
    print("发送事件对到控件数:", len(hits))
    for e in list(errors)[:5]:
        print("  异常:", e)
    print("双击触发 _reveal 次数:", len(calls), "（>0 = 绑定生效）")
    if calls:
        print("触发参数示例:", calls[0])
finally:
    IssuesWindow._reveal = orig
    w.win.destroy()
    root.destroy()
