"""问题清单窗口：过长文件名的「改名前后对照」+ 打开文件夹 + 应用改名。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable

import customtkinter as ctk

from .rename import suggest_basename
from .theme import (
    ACCENT, ACCENT_HOVER, ACCENT_INK, BG, BORDER, BODY, BODY_SM, DANGER,
    DANGER_HOVER, RADIUS_MD, SURFACE, SURFACE_2, SURFACE_3, TEXT, TEXT_2, TEXT_3,
    TITLE,
)

FONT_ROW = BODY_SM


class IssuesWindow:
    """items: [(local_root, rel, detail), ...]，rel 相对 local_root。"""

    _instance: "IssuesWindow | None" = None

    @classmethod
    def open(cls, master, items, on_changed: Callable[[], None] | None = None):
        if cls._instance and cls._instance.win.winfo_exists():
            cls._instance.win.lift()
            cls._instance.win.focus_force()
            return cls._instance
        cls._instance = cls(master, items, on_changed)
        return cls._instance

    def __init__(self, master, items, on_changed: Callable[[], None] | None = None):
        # 直接持有 service 的列表：这里改了，主界面的角标数量立刻同步
        self.items = items
        self.on_changed = on_changed

        self.win = ctk.CTkToplevel(master)
        self.win.title("待处理文件")
        self.win.geometry("720x520")
        self.win.minsize(640, 420)
        self.win.configure(fg_color=BG)
        self.win.transient(master.winfo_toplevel())
        from .branding import polish_window

        polish_window(self.win)
        self._build()
        self._rebuild()

    def _build(self) -> None:
        head = ctk.CTkFrame(self.win, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(18, 2))
        ctk.CTkLabel(head, text="待处理文件", font=TITLE, text_color=TEXT,
                     fg_color="transparent").pack(side="left")
        ctk.CTkButton(head, text="✕", width=36, height=28, corner_radius=8,
                      fg_color="transparent", hover_color="#44272A", text_color=DANGER,
                      font=("Segoe UI Symbol", 12), command=self.win.destroy).pack(side="right")

        ctk.CTkLabel(
            self.win,
            text="NAS 文件系统限制单个文件名约 83 个汉字。处理方式二选一："
                 "① 点「应用改名」一键按建议改短；② 点「打开文件夹」（或直接双击此行）"
                 "在资源管理器里定位到文件、按 F2 手动改名。两种都会在本地生效，"
                 "改完自动同步到 NAS，无需其他操作。",
            font=BODY_SM, text_color=TEXT_3, fg_color="transparent",
            wraplength=660, justify="left",
        ).pack(anchor="w", padx=22, pady=(2, 8))

        self.listbox = ctk.CTkScrollableFrame(self.win, fg_color=SURFACE,
                                              corner_radius=12, border_width=1,
                                              border_color=BORDER)
        self.listbox.pack(fill="both", expand=True, padx=22, pady=4)

        foot = ctk.CTkFrame(self.win, fg_color="transparent")
        foot.pack(fill="x", padx=22, pady=(6, 18))
        self.lbl_count = ctk.CTkLabel(foot, text="", font=BODY_SM,
                                      text_color=TEXT_3, fg_color="transparent")
        self.lbl_count.pack(side="left")
        ctk.CTkButton(foot, text="关闭", width=100, height=36, corner_radius=10,
                      fg_color="transparent", hover_color=SURFACE_3, border_width=1,
                      border_color=BORDER, text_color=TEXT_2, font=BODY,
                      command=self.win.destroy).pack(side="right")

    def _rebuild(self) -> None:
        for w in self.listbox.winfo_children():
            w.destroy()
        self.lbl_count.configure(text=f"共 {len(self.items)} 个文件")
        if not self.items:
            ctk.CTkLabel(self.listbox, text="✓ 没有待处理的文件", font=BODY,
                         text_color=ACCENT, fg_color="transparent").pack(pady=40)
            return

        for idx, (local_root, rel, detail) in enumerate(self.items):
            name = rel.rsplit("/", 1)[-1]
            sug = suggest_basename(name)
            row = ctk.CTkFrame(self.listbox, fg_color=SURFACE_2, corner_radius=RADIUS_MD)
            row.pack(fill="x", pady=4, padx=2)

            # 双击行 → 直接在资源管理器里定位到文件
            def _on_double(_e, lr=local_root, r=rel):
                self._reveal(lr, r)
            row.bind("<Double-Button-1>", _on_double)

            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, padx=12, pady=8)
            lbls = []
            lbls.append(ctk.CTkLabel(info, text=f"原：{name}", font=FONT_ROW, text_color=TEXT_2,
                                     fg_color="transparent", anchor="w",
                                     wraplength=420, justify="left"))
            lbls.append(ctk.CTkLabel(info, text=f"改：{sug}", font=FONT_ROW, text_color=ACCENT,
                                     fg_color="transparent", anchor="w",
                                     wraplength=420, justify="left"))
            nbytes = len(name.encode("utf-8"))
            lbls.append(ctk.CTkLabel(info, text=f"文件名 {nbytes} 字节 · {rel.rsplit('/', 1)[0] if '/' in rel else '根目录'}",
                                     font=("Microsoft YaHei UI", 9), text_color=TEXT_3,
                                     fg_color="transparent", anchor="w"))
            for lb in lbls:
                lb.pack(anchor="w")
                lb.bind("<Double-Button-1>", _on_double)
            info.bind("<Double-Button-1>", _on_double)

            btns = ctk.CTkFrame(row, fg_color="transparent")
            btns.pack(side="right", padx=10, pady=8)
            ctk.CTkButton(btns, text="打开文件夹", width=88, height=28, corner_radius=8,
                          fg_color="transparent", hover_color=SURFACE_3, border_width=1,
                          border_color=BORDER, text_color=TEXT_2, font=FONT_ROW,
                          command=lambda r=rel, lr=local_root: self._reveal(lr, r)).pack(side="left", padx=3)
            ctk.CTkButton(btns, text="应用改名", width=80, height=28, corner_radius=8,
                          fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=ACCENT_INK,
                          font=FONT_ROW,
                          command=lambda i=idx: self._apply(i)).pack(side="left", padx=3)

    # ---------- 动作 ----------

    @staticmethod
    def _reveal_win_select(path: Path) -> bool:
        """Win32 系统调用定位文件并选中（绕开 explorer 的参数解析）。

        返回 True 表示系统确认定位成功（HRESULT == S_OK）。
        """
        try:
            import ctypes
            from ctypes import wintypes

            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            ole32 = ctypes.WinDLL("ole32", use_last_error=True)
            # Shell API 需要 COM 初始化；失败通常就是缺这一步
            ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED

            il_create = shell32.ILCreateFromPathW
            il_create.argtypes = [wintypes.LPCWSTR]
            il_create.restype = ctypes.c_void_p
            open_select = shell32.SHOpenFolderAndSelectItems
            open_select.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                    ctypes.c_void_p, ctypes.c_uint]
            open_select.restype = ctypes.c_long   # HRESULT
            il_free = shell32.ILFree
            il_free.argtypes = [ctypes.c_void_p]

            pidl = il_create(str(path))
            if not pidl:
                return False
            try:
                hr = open_select(pidl, 0, None, 0)
                return hr == 0
            finally:
                il_free(pidl)
        except Exception:
            return False

    @staticmethod
    def _reveal(local_root: str, rel: str) -> bool:
        """资源管理器中定位到文件（选中状态，可直接按 F2 改名）。"""
        path = Path(local_root) / rel
        plat = sys_platform()
        if plat == "darwin":
            # Finder 中定位并选中
            subprocess.Popen(["open", "-R", str(path)])
            return True
        if plat != "win32":
            subprocess.Popen(["xdg-open", str(path.parent)])
            return True
        if not path.exists():
            os.startfile(str(path.parent))  # noqa: S606
            return True
        # ① 首选 Win32 系统调用（返回值可验证，不受参数解析影响）
        if IssuesWindow._reveal_win_select(path):
            return True
        # ② 兜底：explorer 经典命令行（整条命令行给出，别拆参数）
        try:
            target = os.path.normpath(str(path))
            subprocess.Popen(f'explorer /select,"{target}"')
        except Exception:
            os.startfile(str(path.parent))  # noqa: S606
        return True

    def _apply(self, idx: int) -> None:
        local_root, rel, _detail = self.items[idx]
        p = Path(local_root) / rel
        if not p.exists():
            self.items.pop(idx)
            self._rebuild()
            return
        new_name = suggest_basename(p.name)
        if new_name == p.name:
            self.lbl_count.configure(text="该文件名无需修改", text_color=TEXT_3)
            return
        target = p.with_name(new_name)
        if target.exists():
            self.lbl_count.configure(text=f"✗ 目标名已存在：{new_name}", text_color=DANGER)
            return
        try:
            p.rename(target)
        except OSError as e:
            self.lbl_count.configure(text=f"✗ 改名失败：{e}", text_color=DANGER)
            return
        self.items.pop(idx)
        self._rebuild()
        self.lbl_count.configure(text="✓ 已改名，稍后自动同步到 NAS", text_color=ACCENT)
        if self.on_changed:
            self.on_changed()


def sys_platform() -> str:
    import sys

    return sys.platform
