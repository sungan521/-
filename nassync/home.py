"""主界面 v4：横排布局 · 侧栏导航 · 深空薄荷。

左侧栏：品牌 / 状态小卡 / 导航（状态总览·同步文件夹·组网管理·设置）
右侧内容区：四页原地切换（不弹窗），文字宽裕、信息完整。
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from .anim import SyncAnimator
from .config import AppConfig, SyncPair, WebDavConfig, load_config, save_config
from .theme import (
    ACCENT, ACCENT_2, ACCENT_HOVER, ACCENT_INK, ACCENT_SOFT, BG, BODY, BODY_SM,
    DANGER, DISPLAY, DANGER_HOVER, BORDER, BORDER_LIGHT, RADIUS_MD, RADIUS_PILL,
    SPACE_LG, SPACE_MD, SPACE_SM, SPACE_XL, SURFACE, SURFACE_2, SURFACE_3,
    TEXT, TEXT_2, TEXT_3, TITLE, WARN,
)
from .widgets import GradientButton

WIN_W, WIN_H = 940, 600
SIDEBAR_W = 232

PHASE_TEXT = {"idle": "已同步", "syncing": "同步中", "paused": "已暂停",
              "error": "同步出错", "empty": "尚未配置"}
PHASE_COLOR = {"idle": ACCENT, "syncing": ACCENT, "paused": WARN,
               "error": DANGER, "empty": TEXT_2}

NAV_ITEMS = [("status", "状态总览"), ("pairs", "同步文件夹"),
             ("net", "组网管理"), ("settings", "设置")]


def _bg_image(w: int, h: int) -> Image.Image:
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    top, bottom = (24, 30, 32), (15, 18, 20)
    for y in range(h):
        k = y / max(1, h - 1)
        d.line([(0, y), (w, y)],
               fill=tuple(int(a + (b - a) * k) for a, b in zip(top, bottom)))
    glow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(glow).ellipse([w // 3, -h // 2, w * 2, h // 2], fill=30)
    glow = glow.filter(__import__("PIL.ImageFilter", fromlist=["GaussianFilter"]).GaussianBlur(70))
    tint = Image.new("RGB", (w, h), (30, 66, 62))
    return Image.composite(Image.blend(img, tint, 0.16), img, glow)


class HomeWindow:
    def __init__(self, service, on_settings: Callable[[], None] | None = None):
        self.service = service
        self.on_settings = on_settings   # 兼容旧接口；现改为页内切换
        self.animator = SyncAnimator((300, 216))
        self.t0 = time.time()
        self.energy = 0.25
        self._photo = None
        self._bg_photo = None
        self._chips_key = ""
        self._net_checked = 0.0
        self._stats_checked = 0.0
        self._pane = "status"
        self._nav_buttons: dict[str, ctk.CTkButton] = {}

        ctk.set_appearance_mode("dark")
        self.root = ctk.CTk()
        self.root.title("NAS 同步助手")
        self.root.geometry(f"{WIN_W}x{WIN_H}")
        self.root.resizable(False, False)
        self.root.configure(fg_color=BG)
        self.root.overrideredirect(True)

        self._build()
        self._center()
        try:
            from .branding import polish_window

            polish_window(self.root)
        except Exception:
            pass
        threading.Thread(target=self._bg_worker, daemon=True).start()
        self.root.after(50, self._tick)

    # ================= 骨架 =================

    def _build(self) -> None:
        # 可拖动的标题条（横贯顶部，高 40）
        bar = ctk.CTkFrame(self.root, fg_color="transparent", height=40)
        bar.pack(fill="x", side="top")
        bar.pack_propagate(False)
        from .branding import app_icon

        _img = app_icon(20)
        self._bar_icon = ctk.CTkImage(light_image=_img, dark_image=_img, size=(20, 20))
        ic = ctk.CTkLabel(bar, image=self._bar_icon, text="", fg_color="transparent")
        ic.pack(side="left", padx=(18, 8), pady=10)
        ti = ctk.CTkLabel(bar, text="NAS 同步助手", font=TITLE, text_color=TEXT,
                          fg_color="transparent")
        ti.pack(side="left")
        ve = ctk.CTkLabel(bar, text="v1.0", font=("Microsoft YaHei UI", 9),
                          text_color=TEXT_3, fg_color="transparent")
        ve.pack(side="left", padx=6)
        for w in (bar, ti, ic, ve):
            w.bind("<Button-1>", self._start_move)
            w.bind("<B1-Motion>", self._do_move)
        b = dict(width=32, height=32, corner_radius=16, fg_color="transparent",
                 hover_color=SURFACE_3, text_color=TEXT_2, font=("Segoe UI Symbol", 12))
        b_close = dict(b, hover_color=DANGER_HOVER, text_color=DANGER)
        ctk.CTkButton(bar, text="✕", command=self._close, **b_close).pack(side="right", padx=(2, 14), pady=4)
        ctk.CTkButton(bar, text="─", command=self._minimize, **b).pack(side="right", padx=2, pady=4)

        body = ctk.CTkFrame(self.root, fg_color="transparent")
        body.pack(fill="both", expand=True)

        # ---- 侧栏 ----
        side = ctk.CTkFrame(body, fg_color=SURFACE, width=SIDEBAR_W, corner_radius=0)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        self.lbl_side_status = ctk.CTkLabel(side, text="● 就绪", font=("Microsoft YaHei UI", 14, "bold"),
                                            text_color=ACCENT, fg_color="transparent")
        self.lbl_side_status.pack(anchor="w", padx=18, pady=(22, 2))
        self.lbl_side_sub = ctk.CTkLabel(side, text="等待首轮同步…", font=BODY_SM,
                                         text_color=TEXT_3, fg_color="transparent",
                                         wraplength=190, justify="left")
        self.lbl_side_sub.pack(anchor="w", padx=18, pady=(0, 16))

        for key, label in NAV_ITEMS:
            btn = ctk.CTkButton(
                side, text=label, height=38, corner_radius=RADIUS_MD,
                fg_color="transparent", hover_color=SURFACE_3,
                text_color=TEXT_2, font=BODY, anchor="w",
                command=lambda k=key: self.show_pane(k))
            btn.pack(fill="x", padx=12, pady=3)
            self._nav_buttons[key] = btn

        self.lbl_side_hint = ctk.CTkLabel(side, text="本地改动 · 即时同步\nNAS 状态 · 实时可见",
                                          font=("Microsoft YaHei UI", 10),
                                          text_color=TEXT_3, fg_color="transparent",
                                          justify="left")
        self.lbl_side_hint.pack(side="bottom", anchor="w", padx=18, pady=16)

        # ---- 内容区（四页） ----
        content = ctk.CTkFrame(body, fg_color="transparent", corner_radius=0)
        content.pack(side="left", fill="both", expand=True)
        self.panes: dict[str, ctk.CTkFrame] = {}
        for key, _ in NAV_ITEMS:
            pane = ctk.CTkFrame(content, fg_color="transparent", corner_radius=0)
            pane.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.panes[key] = pane
        self._build_status(self.panes["status"])
        self._build_pairs(self.panes["pairs"])
        self._build_net(self.panes["net"])
        self._build_settings(self.panes["settings"])
        self.show_pane("status")

    # ---------- 状态总览 ----------

    def _build_status(self, pane) -> None:
        hero = ctk.CTkFrame(pane, fg_color="transparent")
        hero.pack(fill="x", padx=24, pady=(18, 0))
        self.canvas = ctk.CTkCanvas(hero, width=300, height=216, bg=BG,
                                    highlightthickness=0)
        self.canvas.pack(side="left", padx=(0, 18))

        col = ctk.CTkFrame(hero, fg_color="transparent")
        col.pack(side="left", fill="both", expand=True)
        self.lbl_status = ctk.CTkLabel(col, text="就绪", font=DISPLAY,
                                       text_color=TEXT, fg_color="transparent",
                                       anchor="w")
        self.lbl_status.pack(anchor="w")
        self.lbl_sub = ctk.CTkLabel(col, text="", font=BODY, text_color=TEXT_2,
                                    fg_color="transparent", anchor="w",
                                    wraplength=330, justify="left")
        self.lbl_sub.pack(anchor="w", pady=(6, 0))
        self.progress_bar = ctk.CTkProgressBar(col, width=320, height=6,
                                               corner_radius=3, fg_color=SURFACE_2,
                                               progress_color=ACCENT)
        self.progress_bar.set(0)
        self.progress_bar.pack(anchor="w", pady=(14, 0))

        acts = ctk.CTkFrame(col, fg_color="transparent")
        acts.pack(anchor="w", pady=(18, 0))
        self.btn_sync = GradientButton(acts, "立即同步", width=150, height=44,
                                       command=self.service.sync_now)
        self.btn_sync.pack(side="left")
        self.btn_pause = ctk.CTkButton(acts, text="暂停", width=104, height=44,
                                       corner_radius=RADIUS_PILL, fg_color="transparent",
                                       hover_color=SURFACE_3, border_width=1,
                                       border_color=BORDER_LIGHT, text_color=TEXT_2,
                                       font=("Microsoft YaHei UI", 13, "bold"),
                                       command=self._toggle_pause)
        self.btn_pause.pack(side="left", padx=10)

        # 数据卡片
        stats = ctk.CTkFrame(pane, fg_color="transparent")
        stats.pack(fill="x", padx=24, pady=(16, 0))
        self.stat_cards = {}
        for i, (key, label) in enumerate((("pairs", "同步对"), ("files", "已同步文件"),
                                          ("last", "上次同步"), ("skip", "待处理"))):
            stats.grid_columnconfigure(i, weight=1, uniform="stat")
            card = ctk.CTkFrame(stats, fg_color=SURFACE, corner_radius=RADIUS_MD,
                                border_width=1, border_color=BORDER, height=76)
            card.grid(row=0, column=i, sticky="nsew", padx=5)
            card.grid_propagate(False)
            val = ctk.CTkLabel(card, text="—", font=("Microsoft YaHei UI", 18, "bold"),
                               text_color=TEXT, fg_color="transparent")
            val.pack(pady=(12, 0))
            lab = ctk.CTkLabel(card, text=label, font=("Microsoft YaHei UI", 10),
                               text_color=TEXT_3, fg_color="transparent")
            lab.pack(pady=(2, 0))
            self.stat_cards[key] = val

        # 文件夹明细
        ctk.CTkLabel(pane, text="同步明细", font=("Microsoft YaHei UI", 12, "bold"),
                     text_color=TEXT_2, fg_color="transparent").pack(anchor="w", padx=28, pady=(16, 4))
        self.detail_box = ctk.CTkScrollableFrame(pane, fg_color=SURFACE,
                                                 corner_radius=RADIUS_MD,
                                                 border_width=1, border_color=BORDER,
                                                 height=170)
        self.detail_box.pack(fill="both", padx=24, pady=(0, 16))

    def _refresh_details(self) -> None:
        now = time.time()
        if now - getattr(self, "_details_checked", 0) < 5:
            return
        self._details_checked = now
        for w in self.detail_box.winfo_children():
            w.destroy()
        try:
            cfg = load_config()
            counts = self.service.db.pair_counts()
        except Exception:
            return
        from .engine import pair_id_of

        if not cfg.pairs:
            ctk.CTkLabel(self.detail_box, text="还没有同步文件夹 —— 到「同步文件夹」页添加",
                         font=BODY_SM, text_color=TEXT_3,
                         fg_color="transparent").pack(pady=24)
            return
        for p in cfg.pairs:
            pid = pair_id_of(p)
            row = ctk.CTkFrame(self.detail_box, fg_color=SURFACE_2,
                               corner_radius=RADIUS_MD)
            row.pack(fill="x", pady=4, padx=2)
            col = ctk.CTkFrame(row, fg_color="transparent")
            col.pack(side="left", fill="x", expand=True, padx=12, pady=8)
            name = p.local_path.rstrip("\\/").split("\\")[-1].split("/")[-1] or p.local_path
            badge = "已启用" if p.enabled else "已停用"
            ctk.CTkLabel(col, text=f"{name}   ·  {badge}",
                         font=("Microsoft YaHei UI", 12, "bold"),
                         text_color=TEXT if p.enabled else TEXT_3,
                         fg_color="transparent", anchor="w").pack(anchor="w")
            dir_txt = {"both": "双向", "upload": "仅上传", "download": "仅下载"}.get(p.direction, "双向")
            ctk.CTkLabel(col, text=f"{p.local_path}  ↔  {p.normalized_remote() or '/'}   ·   {dir_txt}   ·   {counts.get(pid, 0)} 个文件",
                         font=BODY_SM, text_color=TEXT_3,
                         fg_color="transparent", anchor="w").pack(anchor="w", pady=(2, 0))

    # ---------- 同步文件夹 ----------

    def _build_pairs(self, pane) -> None:
        head = ctk.CTkFrame(pane, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 8))
        ctk.CTkLabel(head, text="同步文件夹", font=("Microsoft YaHei UI", 18, "bold"),
                     text_color=TEXT, fg_color="transparent").pack(side="left")
        ctk.CTkLabel(head, text="双向同步 · 可从 NAS 或本地任一侧开始添加",
                     font=BODY_SM, text_color=TEXT_3,
                     fg_color="transparent").pack(side="left", padx=12)
        self.btn_add_pair = GradientButton(head, "＋ 添加", width=110, height=36,
                                           command=self._add_pair)
        self.btn_add_pair.pack(side="right")

        self.pairs_list = ctk.CTkScrollableFrame(pane, fg_color=SURFACE,
                                                 corner_radius=RADIUS_MD,
                                                 border_width=1, border_color=BORDER)
        self.pairs_list.pack(fill="both", padx=24, pady=(4, 20))

    def _refresh_pairs_page(self) -> None:
        for w in self.pairs_list.winfo_children():
            w.destroy()
        cfg = load_config()
        if not cfg.pairs:
            ctk.CTkLabel(self.pairs_list, text="点击右上角「＋ 添加」建立第一对同步",
                         font=BODY, text_color=TEXT_3,
                         fg_color="transparent").pack(pady=40)
            return
        for idx, p in enumerate(cfg.pairs):
            row = ctk.CTkFrame(self.pairs_list, fg_color=SURFACE_2,
                               corner_radius=RADIUS_MD)
            row.pack(fill="x", pady=5, padx=3)
            col = ctk.CTkFrame(row, fg_color="transparent")
            col.pack(side="left", fill="x", expand=True, padx=14, pady=10)
            name = p.local_path.rstrip("\\/").split("\\")[-1].split("/")[-1] or p.local_path
            ctk.CTkLabel(col, text=name, font=("Microsoft YaHei UI", 12, "bold"),
                         text_color=TEXT, fg_color="transparent",
                         anchor="w").pack(anchor="w")
            dir_txt = {"both": "双向", "upload": "仅上传", "download": "仅下载"}.get(p.direction, "双向")
            ctk.CTkLabel(col, text=f"{p.local_path}  ↔  {p.normalized_remote() or '/'}   ·   {dir_txt}",
                         font=BODY_SM, text_color=TEXT_3,
                         fg_color="transparent", anchor="w").pack(anchor="w", pady=(2, 0))
            sw_var = ctk.BooleanVar(value=p.enabled)
            ctk.CTkSwitch(row, text="", variable=sw_var, width=36,
                          command=lambda i=idx, v=sw_var: self._toggle_pair(i, v),
                          progress_color=ACCENT, button_color=ACCENT,
                          fg_color="#3A4044").pack(side="right", padx=8)
            ctk.CTkButton(row, text="✕", width=32, height=28, corner_radius=8,
                          fg_color="transparent", hover_color="#44272A",
                          text_color=DANGER, font=BODY,
                          command=lambda i=idx: self._del_pair(i)).pack(side="right", padx=4)

    def _toggle_pair(self, idx: int, var) -> None:
        cfg = load_config()
        if idx < len(cfg.pairs):
            cfg.pairs[idx].enabled = bool(var.get())
            save_config(cfg)
            self.service.reload_config()
            self._chips_key = ""

    def _del_pair(self, idx: int) -> None:
        cfg = load_config()
        if idx < len(cfg.pairs):
            del cfg.pairs[idx]
            save_config(cfg)
            self.service.reload_config()
            self._refresh_pairs_page()

    def _add_pair(self) -> None:
        win = ctk.CTkToplevel(self.root)
        win.title("添加同步文件夹")
        win.geometry("520x300")
        win.configure(fg_color=BG)
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()
        win.lift()
        try:
            from .branding import polish_window

            polish_window(win)
        except Exception:
            pass
        ctk.CTkLabel(win, text="想从哪一侧开始？", font=TITLE, text_color=TEXT,
                     fg_color="transparent").pack(pady=(26, 2))
        ctk.CTkLabel(win, text="每对各自独立：本地目录只和 NAS 上的同名目录同步，互不影响",
                     font=BODY_SM, text_color=TEXT_3,
                     fg_color="transparent").pack(pady=(0, 16))
        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(pady=4)

        def card(parent, title, desc, command):
            c = ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=RADIUS_MD,
                             border_width=1, border_color=BORDER, width=216, height=140)
            c.pack(side="left", padx=10)
            c.pack_propagate(False)
            inner = ctk.CTkFrame(c, fg_color="transparent")
            inner.pack(expand=True)
            ctk.CTkLabel(inner, text=title, font=("Microsoft YaHei UI", 13, "bold"),
                         text_color=TEXT, fg_color="transparent").pack(pady=(0, 4))
            ctk.CTkLabel(inner, text=desc, font=BODY_SM, text_color=TEXT_3,
                         fg_color="transparent", wraplength=190,
                         justify="center").pack(padx=8)
            for w in (c, inner):
                w.bind("<Button-1>", lambda _e: command())
            for ch in inner.winfo_children():
                ch.bind("<Button-1>", lambda _e: command())

        card(row, "☁ → 本机", "选择 NAS 上的文件夹\n本地建同名目录同步",
             lambda: (win.destroy(), self._add_from_nas()))
        card(row, "本机 → ☁", "选择本地的文件夹\nNAS 建同名目录同步",
             lambda: (win.destroy(), self._add_from_local()))
        ctk.CTkButton(win, text="取消", width=100, height=32, corner_radius=8,
                      fg_color="transparent", hover_color=SURFACE_3, border_width=1,
                      border_color=BORDER, text_color=TEXT_3, font=BODY,
                      command=win.destroy).pack(pady=(14, 18))

    def _connect_client(self, ok_cb) -> None:
        cfg = load_config()
        if not cfg.webdav.url:
            self._toast("请先在「设置」里填写 NAS 连接")
            return
        from .webdav import connect_with_fallback

        def work():
            try:
                client, _u = connect_with_fallback(
                    [cfg.webdav.url, cfg.webdav.url_backup],
                    cfg.webdav.username, cfg.webdav.password,
                    verify_ssl=cfg.webdav.verify_ssl)
            except Exception as e:
                from tkinter import messagebox

                def fail(msg=str(e)):
                    messagebox.showerror(
                        "连接失败",
                        "连不上 NAS，添加同步对无法继续（本地文件夹还没有保存）。\n\n"
                        f"{msg[:120]}\n\n"
                        "请检查：\n"
                        "· 本机与 NAS 在同一网络，或 Tailscale 已连接\n"
                        "· 「设置」里的 NAS 地址与端口正确（适配器模式走 5010）",
                        parent=self.root)

                self.root.after(0, fail)
                return
            self.root.after(0, lambda: ok_cb(client))

        threading.Thread(target=work, daemon=True).start()

    def _confirm_pair(self, local: str, remote: str,
                      default_dir: str = "both") -> str | None:
        """建对前确认：展示映射、可改 NAS 路径、选方向。返回 direction 或 None（取消）。

        规则：每对只对应 NAS 上一个专属目录；不支持镜像整个根目录（会把 NAS 上
        所有目录都拉进本地、把本地内容散落到根目录）。
        """
        result: dict = {"dir": None}
        win = ctk.CTkToplevel(self.root)
        win.title("确认同步对")
        win.geometry("560x380")
        win.configure(fg_color=BG)
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()
        win.lift()
        try:
            from .branding import polish_window

            polish_window(win)
        except Exception:
            pass

        ctk.CTkLabel(win, text="将建立同步对", font=TITLE, text_color=TEXT,
                     fg_color="transparent").pack(pady=(20, 8))
        box = ctk.CTkFrame(win, fg_color=SURFACE, corner_radius=RADIUS_MD,
                           border_width=1, border_color=BORDER)
        box.pack(fill="x", padx=24, pady=4)
        for k, v in (("本地", local), ("NAS", remote)):
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=7)
            ctk.CTkLabel(row, text=k, font=BODY_SM, text_color=TEXT_3,
                         fg_color="transparent", width=34, anchor="w").pack(side="left")
            ctk.CTkLabel(row, text=v, font=BODY, text_color=TEXT,
                         fg_color="transparent", anchor="w").pack(side="left", fill="x", expand=True)

        erow = ctk.CTkFrame(win, fg_color="transparent")
        erow.pack(fill="x", padx=24, pady=(10, 0))
        ctk.CTkLabel(erow, text="NAS 目录", font=BODY_SM, text_color=TEXT_3,
                     fg_color="transparent").pack(side="left")
        var_remote = ctk.StringVar(value=remote)
        ctk.CTkEntry(erow, textvariable=var_remote, height=32, corner_radius=8,
                     fg_color=SURFACE_2, border_color=BORDER, text_color=TEXT,
                     font=BODY).pack(side="left", fill="x", expand=True, padx=(8, 0))
        ctk.CTkLabel(win, text="默认与本地同名；NAS 上不存在会自动创建。不支持填根目录 /。",
                     font=BODY_SM, text_color=TEXT_3, fg_color="transparent").pack(anchor="w", padx=24)

        ctk.CTkLabel(win, text="同步方向", font=BODY_SM, text_color=TEXT_3,
                     fg_color="transparent").pack(anchor="w", padx=24, pady=(12, 0))
        var_dir = ctk.StringVar(value=default_dir)
        drow = ctk.CTkFrame(win, fg_color="transparent")
        drow.pack(fill="x", padx=24)
        for val, label in (("both", "双向同步"), ("upload", "仅上传备份"),
                           ("download", "仅下载")):
            ctk.CTkRadioButton(drow, text=label, variable=var_dir, value=val,
                               font=BODY, text_color=TEXT, fg_color=ACCENT,
                               border_color=BORDER, hover_color=ACCENT,
                               fg_color_selected=ACCENT).pack(side="left", padx=(0, 16))

        bar = ctk.CTkFrame(win, fg_color="transparent")
        bar.pack(fill="x", padx=24, pady=18)

        def ok():
            r = var_remote.get().strip().replace("\\", "/").strip("/")
            if not r:
                from tkinter import messagebox
                messagebox.showwarning(
                    "不能同步到根目录",
                    "同步到根目录会把 NAS 上所有目录都拉进本地文件夹，"
                    "本地内容也会散落到根目录。\n请填写一个具体目录名（NAS 上不存在会自动创建）。",
                    parent=win)
                return
            result["dir"] = var_dir.get()
            result["remote"] = "/" + r
            win.grab_release()
            win.destroy()

        ctk.CTkButton(bar, text="创建同步对", width=130, height=36, corner_radius=10,
                      fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      text_color=ACCENT_INK, font=("Microsoft YaHei UI", 13, "bold"),
                      command=ok).pack(side="right")
        ctk.CTkButton(bar, text="取消", width=96, height=36, corner_radius=10,
                      fg_color="transparent", hover_color=SURFACE_3,
                      border_width=1, border_color=BORDER, text_color=TEXT_3, font=BODY,
                      command=lambda: (win.grab_release(), win.destroy())).pack(side="right", padx=8)
        self.root.wait_window(win)
        return result

    def _add_from_local(self) -> None:
        from tkinter import filedialog

        local = filedialog.askdirectory(title="选择要同步的本地文件夹", parent=self.root)
        if not local:
            return
        # 规则：NAS 侧同名建目录，绝不镜像根目录
        name = Path(local).name
        remote = "/" + name
        picked = self._confirm_pair(local, remote)
        if picked is None:
            return
        cfg = load_config()
        cfg.pairs.append(SyncPair(local_path=local, remote_path=picked["remote"],
                                  enabled=True, direction=picked["dir"]))
        save_config(cfg)
        self.service.reload_config()
        self._refresh_pairs_page()
        self._toast(f"已添加：{name} → {picked['remote']}")

    def _add_from_nas(self) -> None:
        from tkinter import filedialog

        def got(client):
            from .remote_picker import RemoteBrowserDialog

            dlg = RemoteBrowserDialog(self.root, client)
            if dlg.result is None:
                return
            remote = dlg.result
            if not remote:
                self._toast("不能同步整个根目录，请先进入或新建一个具体文件夹")
                return
            name = remote.rsplit("/", 1)[-1] or "NAS同步"
            parent = filedialog.askdirectory(
                title="选择本地存放位置（将以该文件夹名建立子目录）", parent=self.root)
            if not parent:
                return
            local = str(Path(parent) / name)
            try:
                Path(local).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                self._toast(f"无法建立本地目录：{e}")
                return
            picked = self._confirm_pair(local, "/" + remote, default_dir="download")
            if picked is None:
                return
            cfg = load_config()
            cfg.pairs.append(SyncPair(local_path=local, remote_path=picked["remote"],
                                      enabled=True, direction=picked["dir"]))
            save_config(cfg)
            self.service.reload_config()
            self._refresh_pairs_page()

        self._connect_client(got)

    # ---------- 组网管理 ----------

    def _build_net(self, pane) -> None:
        head = ctk.CTkFrame(pane, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 8))
        ctk.CTkLabel(head, text="组网管理", font=("Microsoft YaHei UI", 18, "bold"),
                     text_color=TEXT, fg_color="transparent").pack(side="left")
        ctk.CTkLabel(head, text="Tailscale 私有网络 · 数据端到端加密",
                     font=BODY_SM, text_color=TEXT_3,
                     fg_color="transparent").pack(side="left", padx=12)

        card = ctk.CTkFrame(pane, fg_color=SURFACE, corner_radius=RADIUS_MD,
                            border_width=1, border_color=BORDER)
        card.pack(fill="x", padx=24, pady=(4, 0))
        self.net_big = ctk.CTkLabel(card, text="检测中…", font=("Microsoft YaHei UI", 16, "bold"),
                                    text_color=TEXT, fg_color="transparent")
        self.net_big.pack(anchor="w", padx=18, pady=(14, 0))
        self.net_detail = ctk.CTkLabel(card, text="", font=BODY_SM, text_color=TEXT_2,
                                       fg_color="transparent", anchor="w",
                                       wraplength=600, justify="left")
        self.net_detail.pack(anchor="w", padx=18, pady=(4, 14))

        ctk.CTkLabel(pane, text="设备列表", font=("Microsoft YaHei UI", 12, "bold"),
                     text_color=TEXT_2, fg_color="transparent").pack(anchor="w", padx=28, pady=(14, 4))
        self.dev_box = ctk.CTkScrollableFrame(pane, fg_color=SURFACE,
                                              corner_radius=RADIUS_MD,
                                              border_width=1, border_color=BORDER)
        self.dev_box.pack(fill="both", expand=True, padx=24, pady=(0, 16))

    def _refresh_net_page(self) -> None:
        try:
            from . import tailscale as ts

            st = ts.status_cached()
            mode_text, mode_ok, _ = self.service.ts_status()
        except Exception:
            return
        if st.connected or mode_ok:
            ip = st.self_device.ip if st.self_device else ""
            self.net_big.configure(text=mode_text, text_color=ACCENT)
            self.net_detail.configure(
                text=f"本机 {st.self_device.hostname if st.self_device else ''} · {ip} · "
                     f"备用地址 nas.tail47e5b0.ts.net · 外网自动走加密隧道")
        elif not st.installed:
            self.net_big.configure(text="未安装 Tailscale", text_color=TEXT_2)
            self.net_detail.configure(text="外网访问需要组网；点下方说明了解方案")
        else:
            self.net_big.configure(text=f"{mode_text}", text_color=DANGER)
            self.net_detail.configure(text="点击右下角连接或查看组网面板了解详情")

        for w in self.dev_box.winfo_children():
            w.destroy()
        devices = ([st.self_device] if st.self_device else []) + st.peers
        if not devices:
            ctk.CTkLabel(self.dev_box, text="暂无设备", font=BODY_SM,
                         text_color=TEXT_3, fg_color="transparent").pack(pady=20)
            return
        for dev in devices:
            row = ctk.CTkFrame(self.dev_box, fg_color=SURFACE_2, corner_radius=RADIUS_MD)
            row.pack(fill="x", pady=4, padx=2)
            dot = ctk.CTkLabel(row, text="●", width=14, font=("Segoe UI", 9),
                               text_color=ACCENT if dev.online else TEXT_3,
                               fg_color="transparent")
            dot.pack(side="left", padx=(12, 4), pady=9)
            nm = dev.hostname + ("（本机）" if dev.is_self else "")
            ctk.CTkLabel(row, text=nm, font=("Microsoft YaHei UI", 12, "bold"),
                         text_color=TEXT, fg_color="transparent",
                         width=170, anchor="w").pack(side="left", padx=6)
            ctk.CTkLabel(row, text=dev.ip or "—", font=BODY_SM, text_color=TEXT_2,
                         fg_color="transparent", width=130, anchor="w").pack(side="left")
            stt = "在线" if dev.online else "离线"
            ctk.CTkLabel(row, text=stt, font=BODY_SM,
                         text_color=ACCENT if dev.online else TEXT_3,
                         fg_color="transparent").pack(side="right", padx=14)

    # ---------- 设置 ----------

    def _build_settings(self, pane) -> None:
        head = ctk.CTkFrame(pane, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 8))
        ctk.CTkLabel(head, text="设置", font=("Microsoft YaHei UI", 18, "bold"),
                     text_color=TEXT, fg_color="transparent").pack(side="left")
        ctk.CTkLabel(head, text="保存后立即生效", font=BODY_SM,
                     text_color=TEXT_3, fg_color="transparent").pack(side="left", padx=12)

        scroll = ctk.CTkScrollableFrame(pane, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=24, pady=(0, 8))

        cfg = load_config()
        conn = ctk.CTkFrame(scroll, fg_color=SURFACE, corner_radius=RADIUS_MD,
                            border_width=1, border_color=BORDER)
        conn.pack(fill="x", pady=6)
        ctk.CTkLabel(conn, text="NAS 连接", font=("Microsoft YaHei UI", 13, "bold"),
                     text_color=TEXT, fg_color="transparent").grid(row=0, column=0,
                                                                  sticky="w", padx=16, pady=(12, 0))
        ctk.CTkLabel(conn, text="支持 WebDAV 的 NAS / 私有云；主备地址自动切换",
                     font=BODY_SM, text_color=TEXT_3,
                     fg_color="transparent").grid(row=1, column=0, sticky="w", padx=16)
        conn.grid_columnconfigure(1, weight=1)
        self.var_url = ctk.StringVar(value=cfg.webdav.url)
        self.var_url_backup = ctk.StringVar(value=cfg.webdav.url_backup)
        self.var_user = ctk.StringVar(value=cfg.webdav.username)
        self.var_pass = ctk.StringVar(value=cfg.webdav.password)
        self.var_verify_ssl = ctk.BooleanVar(value=cfg.webdav.verify_ssl)
        rows = [("服务器地址", self.var_url, ""),
                ("备用地址", self.var_url_backup, "如 Tailscale 通道地址，可留空"),
                ("用户名", self.var_user, ""),
                ("密码", self.var_pass, "")]
        for i, (lab, var, ph) in enumerate(rows, start=2):
            ctk.CTkLabel(conn, text=lab, font=BODY, text_color=TEXT_2,
                         fg_color="transparent").grid(row=i, column=0, sticky="w", padx=16, pady=6)
            ctk.CTkEntry(conn, textvariable=var, height=34, corner_radius=RADIUS_MD,
                         fg_color=BG, border_color=BORDER_LIGHT, border_width=1,
                         text_color=TEXT, font=BODY, show="*" if lab == "密码" else "",
                         placeholder_text=ph).grid(row=i, column=1, sticky="ew", padx=16, pady=6)
        ctk.CTkSwitch(conn, text="校验 HTTPS 证书（IP 直连自动跳过自签校验）",
                      variable=self.var_verify_ssl, font=BODY_SM, text_color=TEXT_3,
                      progress_color=ACCENT, button_color=ACCENT,
                      fg_color="#3A4044").grid(row=6, column=0, columnspan=2,
                                                sticky="w", padx=16, pady=(2, 12))

        adv = ctk.CTkFrame(scroll, fg_color=SURFACE, corner_radius=RADIUS_MD,
                           border_width=1, border_color=BORDER)
        adv.pack(fill="x", pady=6)
        ctk.CTkLabel(adv, text="高级设置", font=("Microsoft YaHei UI", 13, "bold"),
                     text_color=TEXT, fg_color="transparent").grid(row=0, column=0,
                                                                  sticky="w", padx=16, pady=(12, 0))
        adv.grid_columnconfigure(1, weight=1)
        self.var_interval = ctk.StringVar()
        self.var_autostart = ctk.BooleanVar(value=cfg.autostart)
        self.var_ts_authkey = ctk.StringVar(value=cfg.ts_authkey)
        self.var_ts_proxy = ctk.StringVar(value=cfg.ts_proxy)
        adv_rows = [("全量扫描间隔", None), ("组网 Auth Key", self.var_ts_authkey),
                    ("组网代理", self.var_ts_proxy)]
        ctk.CTkLabel(adv, text="全量扫描间隔", font=BODY, text_color=TEXT_2,
                     fg_color="transparent").grid(row=1, column=0, sticky="w", padx=16, pady=10)
        presets = [("1 分钟", 60), ("3 分钟", 180), ("5 分钟", 300), ("15 分钟", 900)]
        self._interval_map = {label: sec for label, sec in presets}
        label = next((lb for lb, s in presets if s == cfg.interval_seconds), "5 分钟")
        self.var_interval.set(label)
        ctk.CTkOptionMenu(adv, values=list(self._interval_map), variable=self.var_interval,
                          width=130, height=32, corner_radius=RADIUS_MD,
                          fg_color=SURFACE_2, button_color=SURFACE_3,
                          button_hover_color="#454C50", dropdown_fg_color=SURFACE_2,
                          dropdown_hover_color=SURFACE_3, text_color=TEXT,
                          font=BODY, dynamic_resizing=False).grid(row=1, column=1,
                                                                  sticky="w", padx=6, pady=10)
        ctk.CTkSwitch(adv, text="开机自动启动", variable=self.var_autostart,
                      font=BODY, text_color=TEXT, progress_color=ACCENT,
                      button_color=ACCENT, fg_color="#3A4044").grid(
            row=1, column=2, sticky="w", padx=16, pady=10)
        for i, (lab, var) in enumerate([("组网 Auth Key", self.var_ts_authkey),
                                        ("组网代理", self.var_ts_proxy)], start=2):
            ctk.CTkLabel(adv, text=lab, font=BODY, text_color=TEXT_2,
                         fg_color="transparent").grid(row=i, column=0, sticky="w",
                                                      padx=16, pady=6)
            ctk.CTkEntry(adv, textvariable=var, height=32, corner_radius=RADIUS_MD,
                         fg_color=BG, border_color=BORDER_LIGHT, border_width=1,
                         text_color=TEXT, font=BODY_SM,
                         show="*" if "Key" in lab else "",
                         placeholder_text="可留空").grid(row=i, column=1, columnspan=2,
                                                          sticky="ew", padx=16, pady=6)

        bar = ctk.CTkFrame(pane, fg_color="transparent")
        bar.pack(fill="x", padx=24, pady=(6, 18))
        GradientButton(bar, "保 存", width=130, height=40,
                       command=self._save_settings).pack(side="right")
        ctk.CTkButton(bar, text="恢复默认", width=100, height=40, corner_radius=RADIUS_PILL,
                      fg_color="transparent", hover_color=SURFACE_3, border_width=1,
                      border_color=BORDER, text_color=TEXT_3, font=BODY,
                      command=self._reset_settings).pack(side="right", padx=10)

    def _save_settings(self) -> None:
        cfg = load_config()
        cfg.webdav.url = self.var_url.get().strip()
        cfg.webdav.url_backup = self.var_url_backup.get().strip()
        cfg.webdav.username = self.var_user.get().strip()
        cfg.webdav.password = self.var_pass.get()
        cfg.webdav.verify_ssl = bool(self.var_verify_ssl.get())
        cfg.interval_seconds = self._interval_map.get(self.var_interval.get(), 300)
        cfg.autostart = bool(self.var_autostart.get())
        cfg.ts_authkey = self.var_ts_authkey.get().strip()
        cfg.ts_proxy = self.var_ts_proxy.get().strip()
        save_config(cfg)
        try:
            self._set_autostart(cfg.autostart)
            self.service.reload_config()
        except Exception:
            pass
        self._toast("✓ 设置已保存并生效")
        self.show_pane("status")

    def _reset_settings(self) -> None:
        self.var_verify_ssl.set(True)
        self.var_interval.set("5 分钟")
        self.var_autostart.set(False)
        self.var_ts_authkey.set("")
        self.var_ts_proxy.set("")
        self._toast("已恢复默认（点保存生效）")

    @staticmethod
    def _set_autostart(enable: bool) -> None:
        if sys_platform() != "win32":
            return
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0,
                                winreg.KEY_SET_VALUE) as k:
                if enable:
                    if getattr(sys, "frozen", False):
                        cmd = f'"{sys.executable}"'
                    else:
                        cmd = f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}"'
                    winreg.SetValueEx(k, "NasSyncHelper", 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(k, "NasSyncHelper")
                    except FileNotFoundError:
                        pass
        except OSError:
            pass

    # ---------- 切页 / 提示 ----------

    def show_pane(self, key: str) -> None:
        self._pane = key
        for k, btn in self._nav_buttons.items():
            active = (k == key)
            btn.configure(fg_color=ACCENT_SOFT if active else "transparent",
                          text_color=ACCENT if active else TEXT_2)
        for k, pane in self.panes.items():
            if k == key:
                pane.place(relx=0, rely=0, relwidth=1, relheight=1)
                pane.lift()
            else:
                pane.place_forget()
        if key == "pairs":
            self._refresh_pairs_page()
        elif key == "net":
            self._net_checked = time.time()
            self._refresh_net_page()

    def _toast(self, text: str) -> None:
        self.lbl_side_sub.configure(text=text)
        self.root.after(2600, lambda: self.lbl_side_sub.configure(
            text=self._side_sub_text()))

    def _side_sub_text(self) -> str:
        st = self.service
        if st.phase == "syncing" and st.current_file:
            return st.current_file
        return getattr(st, "last_summary", "") or st.last_status or "等待首轮同步…"

    # ================= 背景 / 状态 =================

    def _bg_worker(self) -> None:
        try:
            bg = _bg_image(WIN_W, WIN_H)
        except Exception:
            return

        def apply():
            self._bg_photo = ImageTk.PhotoImage(bg)
            lbl = ctk.CTkLabel(self.root, image=self._bg_photo, text="")
            lbl.place(x=0, y=0, relwidth=1, relheight=1)
            lbl.lower()

        try:
            self.root.after(0, apply)
        except Exception:
            pass

    def _tick(self) -> None:
        now = time.time()
        t = now - self.t0
        st = self.service
        phase = st.phase if st.phase in PHASE_TEXT else "idle"
        target = {"paused": 0.05, "idle": 0.25, "syncing": 0.85,
                  "error": 0.7, "empty": 0.12}.get(phase, 0.25)
        self.energy += (target - self.energy) * 0.07
        progress = st.progress if phase == "syncing" and 0 <= st.progress <= 1 else -1.0
        frame = self.animator.render(t, self.energy, progress, alert=(phase == "error"))
        self._photo = ImageTk.PhotoImage(frame)
        self.canvas.create_image(150, 108, image=self._photo)

        self.lbl_status.configure(text=PHASE_TEXT.get(phase, "就绪"),
                                  text_color=PHASE_COLOR.get(phase, TEXT))
        if phase == "syncing" and st.current_file:
            sub = f"正在处理：{st.current_file}"
        elif phase == "error" and st.last_error:
            sub = st.last_error
        elif phase == "empty":
            sub = "到「同步文件夹」页添加第一对目录，即可开始自动同步"
        else:
            sub = getattr(st, "last_summary", "") or st.last_status or "所有文件都是最新的"
        self.lbl_sub.configure(text=sub)
        self.lbl_side_status.configure(
            text=f"● {PHASE_TEXT.get(phase, '就绪')}",
            text_color=PHASE_COLOR.get(phase, ACCENT))
        self.lbl_side_sub.configure(text=self._side_sub_text())

        if phase == "syncing" and 0 <= st.progress <= 1:
            self.progress_bar.set(st.progress)
        else:
            self.progress_bar.set(1.0 if phase == "idle" else 0.0)
        self.btn_pause.configure(text="继续" if phase == "paused" else "暂停")

        self._refresh_stats()
        self._refresh_details()
        if self._pane == "net" and now - self._net_checked >= 3:
            self._net_checked = now
            self._refresh_net_page()
        self.root.after(33, self._tick)

    def _refresh_stats(self) -> None:
        now = time.time()
        if now - self._stats_checked < 5:
            return
        self._stats_checked = now
        try:
            cfg = load_config()
            counts = self.service.db.pair_counts()
            self.stat_cards["pairs"].configure(text=str(len([p for p in cfg.pairs if p.enabled])))
            self.stat_cards["files"].configure(text=f"{sum(counts.values()):,}")
            last = getattr(self.service, "last_status", "") or "—"
            self.stat_cards["last"].configure(text=last.replace("已同步 ", "") if "已同步" in last else "同步中…")
            n = len(getattr(self.service, "last_skipped", []) or [])
            self.stat_cards["skip"].configure(text=str(n), text_color=DANGER if n else TEXT)
        except Exception:
            pass

    # ================= 窗口行为 =================

    def _start_move(self, e) -> None:
        self.root._dx = e.x_root - self.root.winfo_x()
        self.root._dy = e.y_root - self.root.winfo_y()

    def _do_move(self, e) -> None:
        self.root.geometry(f"+{e.x_root - self.root._dx}+{e.y_root - self.root._dy}")

    def _center(self) -> None:
        self.root.update_idletasks()
        x = (self.root.winfo_screenwidth() - WIN_W) // 2
        y = (self.root.winfo_screenheight() - WIN_H) // 3
        self.root.geometry(f"{WIN_W}x{WIN_H}+{x}+{y}")

    def _minimize(self) -> None:
        self.root.overrideredirect(False)
        self.root.iconify()

    def _restore_frameless(self, _e=None) -> None:
        if self.root.state() != "iconic":
            self.root.overrideredirect(True)

    def _close(self) -> None:
        self.root.withdraw()

    def _toggle_pause(self) -> None:
        self.service.toggle_pause()

    def show(self) -> None:
        self.root.deiconify()
        self.root.overrideredirect(True)
        self.root.lift()
        self.root.focus_force()
        try:
            from .transitions import fade_in

            fade_in(self.root, 220)
        except Exception:
            pass

    def show_threadsafe(self) -> None:
        try:
            self.root.after(0, self.show)
        except Exception:
            pass

    def destroy(self) -> None:
        try:
            self.root.destroy()
        except Exception:
            pass

    def destroy_threadsafe(self) -> None:
        try:
            self.root.after(0, self.destroy)
        except Exception:
            pass

    def run(self) -> None:
        self.root.bind("<Map>", self._restore_frameless)
        self.root.mainloop()


def sys_platform() -> str:
    import sys

    return sys.platform
