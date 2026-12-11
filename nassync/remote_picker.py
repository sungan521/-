"""NAS 远端目录浏览器：列目录、逐层进入、选中确认，替代手打路径。

所有网络操作在后台线程执行，主线程只跑一个轮询器收结果，
避免 Tk 跨线程调用，也避免多个任务互相踩结果盒。
"""

from __future__ import annotations

import threading
from tkinter import messagebox

import customtkinter as ctk

from .webdav import WebDavClient, WebDavError

# 视觉统一取自 theme 设计令牌
from .theme import (
    ACCENT, ACCENT_HOVER, BG, BORDER as LINE, DANGER, SURFACE as CARD,
    SURFACE_2 as ROW, SURFACE_3 as ROW_SEL, TEXT, TEXT_2 as TEXT_DIM,
)

FONT = ("Microsoft YaHei UI", 12)
FONT_DIM = ("Microsoft YaHei UI", 11)
FONT_BOLD = ("Microsoft YaHei UI", 13, "bold")


class RemoteBrowserDialog:
    """弹出远端目录浏览器。

    结束后 self.result：
      - 选中：相对 WebDAV 根的路径（根目录为 ""）
      - 取消：None
    """

    def __init__(self, master, client: WebDavClient, initial: str = "",
                 wait: bool = True):
        self.client = client
        self.path = initial.strip("/")
        self.result: str | None = None
        self._busy = False
        self._selected: str | None = None
        self._task_result: tuple | None = None   # (kind, payload)，工作线程写、轮询器读

        self.win = ctk.CTkToplevel(master)
        self.win.title("选择 NAS 目录")
        self.win.geometry("540x600")
        self.win.minsize(480, 480)
        self.win.configure(fg_color=BG)
        self.win.transient(master.winfo_toplevel())
        self.win.grab_set()
        self.win.focus_force()
        from .branding import polish_window

        polish_window(self.win)

        self._build()
        self.win.after(80, self._poll)   # 唯一轮询器
        self.refresh()
        if wait:
            self.win.wait_window()

    # ================= 布局 =================

    def _build(self) -> None:
        ctk.CTkLabel(self.win, text="选择要同步到的 NAS 目录", font=FONT_BOLD,
                     text_color=TEXT, fg_color="transparent").pack(anchor="w", padx=20, pady=(18, 2))

        # 路径输入行（支持手动输入/粘贴）
        path_row = ctk.CTkFrame(self.win, fg_color="transparent")
        path_row.pack(fill="x", padx=20, pady=(10, 4))
        self.var_path = ctk.StringVar(value="/" + self.path)
        self.entry_path = ctk.CTkEntry(
            path_row, textvariable=self.var_path, height=34, corner_radius=8,
            fg_color="#1B1D1F", border_color=LINE, text_color=TEXT, font=FONT,
        )
        self.entry_path.pack(side="left", fill="x", expand=True)
        self.entry_path.bind("<Return>", lambda _e: self._goto())
        ctk.CTkButton(path_row, text="跳转", width=64, height=34, corner_radius=8,
                      fg_color="transparent", hover_color="#2C3134",
                      border_width=1, border_color=LINE, text_color=TEXT_DIM,
                      font=FONT, command=self._goto).pack(side="left", padx=(8, 0))
        ctk.CTkButton(path_row, text="↻", width=38, height=34, corner_radius=8,
                      fg_color="transparent", hover_color="#2C3134",
                      border_width=1, border_color=LINE, text_color=TEXT_DIM,
                      font=FONT, command=self.refresh).pack(side="left", padx=(6, 0))

        # 目录列表
        self.listbox = ctk.CTkScrollableFrame(self.win, fg_color=CARD,
                                              corner_radius=12, border_width=1,
                                              border_color=LINE)
        self.listbox.pack(fill="both", expand=True, padx=20, pady=8)

        # 工具行
        tools = ctk.CTkFrame(self.win, fg_color="transparent")
        tools.pack(fill="x", padx=20, pady=(2, 2))
        ctk.CTkButton(tools, text="⬆ 上一级", width=96, height=32, corner_radius=8,
                      fg_color="transparent", hover_color="#2C3134", border_width=1,
                      border_color=LINE, text_color=TEXT_DIM, font=FONT,
                      command=self._up).pack(side="left")
        ctk.CTkButton(tools, text="＋ 新建文件夹", width=116, height=32, corner_radius=8,
                      fg_color="transparent", hover_color="#2C3134", border_width=1,
                      border_color=LINE, text_color=TEXT_DIM, font=FONT,
                      command=self._new_folder).pack(side="left", padx=8)

        self.lbl_status = ctk.CTkLabel(tools, text="", font=FONT_DIM,
                                       text_color=TEXT_DIM, fg_color="transparent")
        self.lbl_status.pack(side="right")

        # 提示 + 底部操作
        ctk.CTkLabel(self.win, text="提示：也可以直接在上方输入新目录名——同步到不存在的目录时会自动创建",
                     font=FONT_DIM, text_color="#5C666B",
                     fg_color="transparent").pack(anchor="w", padx=20)

        bar = ctk.CTkFrame(self.win, fg_color="transparent")
        bar.pack(fill="x", padx=20, pady=(6, 18))
        self.lbl_cur = ctk.CTkLabel(bar, text=f"当前目录：/{self.path}", font=FONT_DIM,
                                    text_color=TEXT_DIM, fg_color="transparent")
        self.lbl_cur.pack(side="left")
        ctk.CTkButton(bar, text="取消", width=96, height=38, corner_radius=10,
                      fg_color="transparent", hover_color="#2C3134", border_width=1,
                      border_color=LINE, text_color=TEXT_DIM, font=FONT,
                      command=self._cancel).pack(side="right", padx=(8, 0))
        ctk.CTkButton(bar, text="选择此目录", width=130, height=38, corner_radius=10,
                      fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#062A22",
                      font=FONT_BOLD, command=self._select).pack(side="right")

    # ================= 任务调度 =================

    def _run_task(self, kind: str, fn) -> None:
        """fn() 在工作线程跑，结果放进 _task_result 由轮询器取走。"""
        def work():
            try:
                payload = fn()
            except WebDavError as e:
                payload = e
            self._task_result = (kind, payload)

        threading.Thread(target=work, daemon=True).start()

    def _poll(self) -> None:
        if self._task_result is not None:
            kind, payload = self._task_result
            self._task_result = None
            self._busy = False
            if isinstance(payload, WebDavError):
                self._set_status(str(payload), bad=True)
                if kind == "mkdir":
                    messagebox.showerror("新建文件夹失败", str(payload), parent=self.win)
            elif kind == "list":
                self._populate(payload)
            elif kind == "mkdir":
                self.refresh()
        if self.win.winfo_exists():
            self.win.after(80, self._poll)

    # ================= 列表 =================

    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        self._set_status("加载中…")
        self.var_path.set("/" + self.path)
        self.lbl_cur.configure(text=f"当前目录：/{self.path}")
        path = self.path

        def fetch():
            entries = self.client.list_dir(path)
            return sorted(
                (e.path for e in entries if e.is_dir),
                key=lambda p: p.rsplit("/", 1)[-1].lower(),
            )

        self._run_task("list", fetch)

    def _populate(self, folders: list[str]) -> None:
        for w in self.listbox.winfo_children():
            w.destroy()
        self._set_status(f"{len(folders)} 个文件夹" if folders else "此目录下没有子文件夹")

        for fpath in folders:
            name = fpath.rsplit("/", 1)[-1]
            row = ctk.CTkFrame(self.listbox, fg_color=ROW, corner_radius=8)
            row.pack(fill="x", pady=3, padx=2)
            icon = ctk.CTkLabel(row, text="📁", width=26, font=("Segoe UI Emoji", 14),
                                text_color=TEXT_DIM, fg_color="transparent")
            icon.pack(side="left", padx=(12, 2), pady=9)
            label = ctk.CTkLabel(row, text=name, font=FONT, text_color=TEXT,
                                 fg_color="transparent", anchor="w")
            label.pack(side="left", fill="x", expand=True, pady=9)

            for w in (row, icon, label):
                w.bind("<Double-Button-1>", lambda _e, p=fpath: self._enter(p))
                w.bind("<Button-1>", lambda _e, p=fpath, r=row: self._highlight(p, r))

    def _highlight(self, path: str, row: ctk.CTkFrame) -> None:
        self._selected = path
        for w in self.listbox.winfo_children():
            w.configure(fg_color=ROW)
        row.configure(fg_color=ROW_SEL)

    # ================= 导航 =================

    def _enter(self, path: str) -> None:
        self.path = path.strip("/")
        self._selected = None
        self.refresh()

    def _up(self) -> None:
        if not self.path:
            return
        self.path = self.path.rsplit("/", 1)[0] if "/" in self.path else ""
        self._selected = None
        self.refresh()

    def _goto(self) -> None:
        raw = self.var_path.get().strip().replace("\\", "/")
        self.path = raw.strip("/")
        self._selected = None
        self.refresh()

    # ================= 新建文件夹 =================

    def _new_folder(self) -> None:
        name = _ask_text(self.win, "新建文件夹", "文件夹名称：")
        if not name:
            return
        name = name.strip().strip("/")
        if not name:
            return
        target = f"{self.path}/{name}" if self.path else name
        self._set_status("创建中…")
        self._busy = True

        def create():
            self.client.ensure_dir(target)
            return target

        self._run_task("mkdir", create)

    # ================= 结果 =================

    def _select(self) -> None:
        self.result = self._selected if self._selected is not None else self.path
        self.win.grab_release()
        self.win.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.win.grab_release()
        self.win.destroy()

    def _set_status(self, text: str, bad: bool = False) -> None:
        self.lbl_status.configure(text=text, text_color=DANGER if bad else TEXT_DIM)


def _ask_text(master, title: str, prompt: str) -> str | None:
    """自研小输入框：挂在浏览器窗口下，显式抢焦点，避免被模态框压住。"""
    win = ctk.CTkToplevel(master)
    win.title(title)
    win.geometry("380x190")
    win.configure(fg_color=BG)
    win.resizable(False, False)
    win.transient(master)
    win.grab_set()
    win.lift()
    win.focus_force()

    ctk.CTkLabel(win, text=prompt, font=FONT, text_color=TEXT_DIM,
                 fg_color="transparent").pack(anchor="w", padx=20, pady=(22, 4))
    var = ctk.StringVar()
    ent = ctk.CTkEntry(win, textvariable=var, height=36, corner_radius=8,
                       fg_color="#1B1D1F", border_color=LINE, text_color=TEXT,
                       font=FONT)
    ent.pack(fill="x", padx=20, pady=4)
    ent.focus_set()

    box: dict[str, str | None] = {"v": None}

    def ok(_=None):
        box["v"] = var.get()
        win.grab_release()
        win.destroy()

    def cancel():
        box["v"] = None
        win.grab_release()
        win.destroy()

    bar = ctk.CTkFrame(win, fg_color="transparent")
    bar.pack(pady=16)
    ctk.CTkButton(bar, text="确定", width=90, height=34, corner_radius=8,
                  fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#062A22",
                  font=FONT, command=ok).pack(side="left", padx=6)
    ctk.CTkButton(bar, text="取消", width=90, height=34, corner_radius=8,
                  fg_color="transparent", hover_color="#2C3134", border_width=1,
                  border_color=LINE, text_color=TEXT_DIM, font=FONT,
                  command=cancel).pack(side="left", padx=6)
    win.bind("<Return>", ok)
    win.bind("<Escape>", lambda _e: cancel())
    master.wait_window(win)
    return box["v"]
