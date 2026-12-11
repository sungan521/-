"""组网面板：Tailscale 的「自己的界面」——状态徽章、设备列表、连接/断开。

官方客户端只当后台服务，界面操作全在这里。
"""

from __future__ import annotations

import threading
import time
import webbrowser
from typing import Callable

import customtkinter as ctk
from PIL import ImageTk

from . import tailscale as ts
from .anim import NetworkAnimator

# 视觉统一取自 theme 设计令牌
from .theme import (
    ACCENT, ACCENT_HOVER, BG, BORDER as LINE, DANGER, SURFACE as CARD,
    SURFACE_2 as ROW, TEXT, TEXT_2 as TEXT_DIM,
)

ROW_NAS = "#243A36"

FONT = ("Microsoft YaHei UI", 12)
FONT_DIM = ("Microsoft YaHei UI", 11)
FONT_BOLD = ("Microsoft YaHei UI", 13, "bold")
FONT_STATUS = ("Microsoft YaHei UI", 18, "bold")

STATE_TEXT = {
    "Running": "已连接",
    "Stopped": "已断开",
    "NeedsLogin": "需要登录",
    "NeedsMachineAuth": "等待授权",
    "Starting": "连接中…",
    "NotInstalled": "未安装 Tailscale",
}


class NetPanel:
    """组网状态窗口。单例式：多次打开复用同一实例。"""

    _instance: "NetPanel | None" = None

    @classmethod
    def open(cls, master, nas_hint: str = "", mode_text: str = "") -> "NetPanel":
        if cls._instance and cls._instance.win.winfo_exists():
            cls._instance.win.lift()
            cls._instance.win.focus_force()
            cls._instance.refresh()
            return cls._instance
        cls._instance = cls(master, nas_hint, mode_text)
        return cls._instance

    def __init__(self, master, nas_hint: str = "", mode_text: str = ""):
        self.nas_hint = nas_hint          # 用于高亮 NAS 行（主机名或 100.x IP）
        self.mode_text = mode_text        # 如「系统模式 · 已连接」
        self.animator = NetworkAnimator((240, 132))
        self.t0 = time.time()
        self._photo = None
        self._status: ts.NetStatus | None = None
        self._toggle_result: str | None = None

        self.win = ctk.CTkToplevel(master)
        self.win.title("组网状态")
        self.win.geometry("520x660")
        self.win.minsize(480, 560)
        self.win.configure(fg_color=BG)
        self.win.transient(master.winfo_toplevel())
        from .branding import polish_window

        polish_window(self.win)

        self._build()
        self.win.after(60, self._tick)
        self.refresh()

    # ================= 布局 =================

    def _build(self) -> None:
        head = ctk.CTkFrame(self.win, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(18, 4))
        ctk.CTkLabel(head, text="组网状态", font=("Microsoft YaHei UI", 18, "bold"),
                     text_color=TEXT, fg_color="transparent").pack(side="left")
        ctk.CTkButton(head, text="✕", width=36, height=28, corner_radius=8,
                      fg_color="transparent", hover_color="#44272A", text_color=DANGER,
                      font=("Segoe UI Symbol", 12), command=self.win.destroy).pack(side="right")

        # 状态卡
        card = ctk.CTkFrame(self.win, fg_color=CARD, corner_radius=14,
                            border_width=1, border_color=LINE)
        card.pack(fill="x", padx=22, pady=8)

        self.canvas = ctk.CTkCanvas(card, width=240, height=132,
                                    bg=CARD, highlightthickness=0)
        self.canvas.pack(pady=(8, 0))

        self.lbl_state = ctk.CTkLabel(card, text="检测中…", font=FONT_STATUS,
                                      text_color=TEXT, fg_color="transparent")
        self.lbl_state.pack(pady=(0, 2))
        self.lbl_self = ctk.CTkLabel(card, text="", font=FONT_DIM,
                                     text_color=TEXT_DIM, fg_color="transparent")
        self.lbl_self.pack(pady=(0, 12))

        # 设备列表
        ctk.CTkLabel(self.win, text="设备", font=FONT_BOLD, text_color=TEXT_DIM,
                     fg_color="transparent").pack(anchor="w", padx=26, pady=(10, 2))
        self.listbox = ctk.CTkScrollableFrame(self.win, fg_color=CARD, corner_radius=12,
                                              border_width=1, border_color=LINE, height=230)
        self.listbox.pack(fill="both", expand=True, padx=22, pady=4)

        # 操作行
        bar = ctk.CTkFrame(self.win, fg_color="transparent")
        bar.pack(fill="x", padx=22, pady=(8, 20))
        ctk.CTkButton(bar, text="管理后台 ↗", width=110, height=36, corner_radius=10,
                      fg_color="transparent", hover_color="#2C3134", border_width=1,
                      border_color=LINE, text_color=TEXT_DIM, font=FONT,
                      command=self._open_admin).pack(side="left")
        self.btn_toggle = ctk.CTkButton(bar, text="连接", width=110, height=36,
                                        corner_radius=10, fg_color=ACCENT,
                                        hover_color=ACCENT_HOVER, text_color="#062A22",
                                        font=FONT_BOLD, command=self._toggle)
        self.btn_toggle.pack(side="right", padx=(8, 0))
        ctk.CTkButton(bar, text="刷新", width=90, height=36, corner_radius=10,
                      fg_color="transparent", hover_color="#2C3134", border_width=1,
                      border_color=LINE, text_color=TEXT_DIM, font=FONT,
                      command=self.refresh).pack(side="right")

    # ================= 动画 =================

    def _tick(self) -> None:
        if not self.win.winfo_exists():
            return
        t = time.time() - self.t0
        st = getattr(self, "_status", None)
        online = st.online_count() if st else 0
        connected = bool(st and st.connected)
        frame = self.animator.render(t, online=online, connected=connected)
        self._photo = ImageTk.PhotoImage(frame)
        self.canvas.create_image(120, 66, image=self._photo)

        # 收「连接/断开」的后台结果
        if getattr(self, "_toggle_result", None) is not None:
            err, self._toggle_result = self._toggle_result, None
            if err:
                self.lbl_self.configure(text=err)
            self.refresh()

        self.win.after(40, self._tick)

    # ================= 数据 =================

    def refresh(self) -> None:
        # 本地 CLI 查询很快（百毫秒级），直接同步执行，免去跨线程回调
        st = ts.status_cached(refresh=True)
        self._status = st
        self._render_status(st)

    def _render_status(self, st: ts.NetStatus) -> None:
        state_text = STATE_TEXT.get(st.state, st.state)
        if not st.installed:
            state_text = "未安装 Tailscale"
        self.lbl_state.configure(text=state_text,
                                 text_color=ACCENT if st.connected else TEXT_DIM)
        if st.self_device:
            info = f"本机 {st.self_device.hostname} · {st.self_device.ip or '无地址'}"
            if self.mode_text:
                info = f"{self.mode_text} · {info}"
            self.lbl_self.configure(text=info)
        elif self.mode_text or st.error:
            self.lbl_self.configure(text=(self.mode_text + " · " if self.mode_text else "") + (st.error or ""))

        self.btn_toggle.configure(
            text="断开" if st.connected else "连接",
            fg_color=DANGER if st.connected else ACCENT,
            text_color="#2A0E12" if st.connected else "#062A22",
            hover_color="#C93A3F" if st.connected else ACCENT_HOVER,
        )

        for w in self.listbox.winfo_children():
            w.destroy()
        devices = ([st.self_device] if st.self_device else []) + st.peers
        for dev in devices:
            self._add_device_row(dev)

    def _add_device_row(self, dev: ts.Device) -> None:
        is_nas = bool(self.nas_hint) and (
            self.nas_hint in dev.hostname or self.nas_hint in dev.ip)
        row = ctk.CTkFrame(self.listbox, fg_color=ROW_NAS if is_nas else ROW,
                           corner_radius=8)
        row.pack(fill="x", pady=3, padx=2)

        dot_color = ACCENT if dev.online else "#5C666B"
        ctk.CTkLabel(row, text="●", width=14, font=("Segoe UI", 9),
                     text_color=dot_color, fg_color="transparent").pack(side="left", padx=(12, 4))
        name = dev.hostname + ("（本机）" if dev.is_self else "")
        ctk.CTkLabel(row, text=name, font=FONT, text_color=TEXT,
                     fg_color="transparent", anchor="w", width=150).pack(side="left", padx=4)
        ctk.CTkLabel(row, text=dev.ip, font=FONT_DIM, text_color=TEXT_DIM,
                     fg_color="transparent", width=100).pack(side="left", padx=4)
        status = "在线" if dev.online else "离线"
        if is_nas:
            status = "NAS · " + status
        ctk.CTkLabel(row, text=status, font=FONT_DIM,
                     text_color=ACCENT if dev.online else TEXT_DIM,
                     fg_color="transparent").pack(side="right", padx=12)

    # ================= 操作 =================

    def _toggle(self) -> None:
        st = getattr(self, "_status", None)
        will_connect = not (st and st.connected)
        self.btn_toggle.configure(state="disabled", text="请稍候…")
        self._toggle_result = None

        def work():
            try:
                if will_connect:
                    ts.connect()
                else:
                    ts.disconnect()
                self._toggle_result = ""
            except RuntimeError as e:
                self._toggle_result = str(e)

        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _open_admin() -> None:
        webbrowser.open("https://login.tailscale.com/admin/machines")
