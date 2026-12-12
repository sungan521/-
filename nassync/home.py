"""主界面 v3：深空薄荷 · 玻璃质感（原生控件文字，字体锐利）。

设计语言（大厂质感）：
- 深空底色 + 单一薄荷强调色，只在最关键的动作/状态上出现
- 背景渐变 PIL 烘焙（纯图形零文字），文字全部原生控件渲染（跨平台清晰）
- 大字阶状态标题（按状态着色）、数据卡片、胶囊、渐变主按钮
"""

from __future__ import annotations

import threading
import time
from typing import Callable

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from .anim import SyncAnimator
from .config import load_config
from .theme import (
    ACCENT, ACCENT_2, ACCENT_HOVER, ACCENT_INK, BG, BODY, BODY_SM, DANGER,
    DISPLAY, DANGER_HOVER, BORDER, RADIUS_MD, RADIUS_PILL, SPACE_LG, SPACE_MD,
    SPACE_SM, SPACE_XL, SURFACE, SURFACE_2, SURFACE_3, TEXT, TEXT_2, TEXT_3,
    TITLE, WARN,
)
from .widgets import GradientButton

WIN_W, WIN_H = 480, 700

PHASE_TEXT = {"idle": "已同步", "syncing": "同步中", "paused": "已暂停",
              "error": "同步出错", "empty": "尚未配置"}
PHASE_COLOR = {"idle": TEXT, "syncing": ACCENT, "paused": WARN,
               "error": DANGER, "empty": TEXT_2}


def _bg_image(w: int, h: int) -> Image.Image:
    """深空渐变底：顶部略亮、四角轻微暗角（纯图形，无文字）。"""
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    top = (26, 32, 34)
    bottom = (15, 18, 20)
    for y in range(h):
        k = y / max(1, h - 1)
        col = tuple(int(a + (b - a) * k) for a, b in zip(top, bottom))
        d.line([(0, y), (w, y)], fill=col)
    # 轻微顶部辉光
    glow = Image.new("L", (w, h), 0)
    gd = ImageDraw.Draw(glow)
    gd.ellipse([-w // 3, -h // 2, w + w // 3, h // 2], fill=36)
    glow = glow.filter(__import__("PIL.ImageFilter", fromlist=["GaussianFilter"]).GaussianBlur(60))
    tint = Image.new("RGB", (w, h), (38, 70, 66))
    img = Image.composite(Image.blend(img, tint, 0.18), img, glow)
    return img


class HomeWindow:
    def __init__(self, service, on_settings: Callable[[], None]):
        self.service = service
        self.on_settings = on_settings
        self.animator = SyncAnimator((440, 272))
        self.t0 = time.time()
        self.energy = 0.25
        self._photo = None
        self._bg_photo = None
        self._chips_key = ""
        self._net_checked = 0.0
        self._issues_checked = 0.0
        self._issues_shown = False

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

    # ================= 布局 =================

    def _build(self) -> None:
        # ---- 标题栏 ----
        bar = ctk.CTkFrame(self.root, fg_color="transparent", height=44)
        bar.pack(fill="x", side="top")
        bar.pack_propagate(False)

        from .branding import app_icon

        _img = app_icon(22)
        self._bar_icon = ctk.CTkImage(light_image=_img, dark_image=_img, size=(22, 22))
        icon_lbl = ctk.CTkLabel(bar, image=self._bar_icon, text="", fg_color="transparent")
        icon_lbl.pack(side="left", padx=(SPACE_XL, SPACE_SM), pady=11)
        title = ctk.CTkLabel(bar, text="NAS 同步助手", font=TITLE,
                             text_color=TEXT, fg_color="transparent")
        title.pack(side="left")
        ver = ctk.CTkLabel(bar, text="v1.0", font=("Microsoft YaHei UI", 9),
                           text_color=TEXT_3, fg_color="transparent")
        ver.pack(side="left", padx=6)
        for w in (bar, title, icon_lbl, ver):
            w.bind("<Button-1>", self._start_move)
            w.bind("<B1-Motion>", self._do_move)

        btn = dict(width=32, height=32, corner_radius=16,
                   fg_color="transparent", hover_color=SURFACE_3,
                   text_color=TEXT_2, font=("Segoe UI Symbol", 12))
        btn_close = dict(btn, hover_color=DANGER_HOVER, text_color=DANGER)
        ctk.CTkButton(bar, text="✕", command=self._close, **btn_close).pack(side="right", padx=(2, 14), pady=6)
        ctk.CTkButton(bar, text="─", command=self._minimize, **btn).pack(side="right", padx=2, pady=6)
        ctk.CTkButton(bar, text="⚙", command=self._open_settings, **btn).pack(side="right", padx=(14, 2), pady=6)

        # ---- 动画 ----
        self.canvas = ctk.CTkCanvas(self.root, width=440, height=272,
                                    bg=BG, highlightthickness=0)
        self.canvas.pack(pady=(SPACE_SM, 0))

        # ---- 状态 ----
        self.lbl_status = ctk.CTkLabel(self.root, text="就绪", font=DISPLAY,
                                       text_color=TEXT, fg_color="transparent")
        self.lbl_status.pack(pady=(4, 0))
        self.lbl_sub = ctk.CTkLabel(self.root, text="", font=BODY,
                                    text_color=TEXT_2, fg_color="transparent")
        self.lbl_sub.pack(pady=(6, 0))

        self.progress_bar = ctk.CTkProgressBar(
            self.root, width=320, height=6, corner_radius=3,
            fg_color=SURFACE_2, progress_color=ACCENT)
        self.progress_bar.set(0)
        self.progress_bar.pack(pady=(10, 0))

        # ---- 数据卡片 ----
        stats = ctk.CTkFrame(self.root, fg_color="transparent")
        stats.pack(pady=(SPACE_LG, 0))
        self.stat_cards = {}
        for key, label in (("pairs", "同步对"), ("last", "上次同步"), ("skip", "待处理")):
            card = ctk.CTkFrame(stats, fg_color=SURFACE, corner_radius=RADIUS_MD,
                                border_width=1, border_color=BORDER, width=128, height=72)
            card.pack(side="left", padx=6)
            card.pack_propagate(False)
            val = ctk.CTkLabel(card, text="—", font=("Microsoft YaHei UI", 17, "bold"),
                               text_color=TEXT, fg_color="transparent")
            val.pack(pady=(12, 0))
            lab = ctk.CTkLabel(card, text=label, font=("Microsoft YaHei UI", 10),
                               text_color=TEXT_3, fg_color="transparent")
            lab.pack(pady=(2, 0))
            self.stat_cards[key] = val

        # ---- 文件夹胶囊 ----
        self.chips_box = ctk.CTkFrame(self.root, fg_color="transparent")
        self.chips_box.pack(fill="x", padx=28, pady=(SPACE_MD, 0))

        # ---- 组网条 ----
        self.net_bar = ctk.CTkFrame(self.root, fg_color=SURFACE, corner_radius=RADIUS_MD,
                                    height=38, cursor="hand2",
                                    border_width=1, border_color=BORDER)
        self.net_bar.pack(fill="x", padx=28, pady=(SPACE_MD, 0))
        self.net_dot = ctk.CTkLabel(self.net_bar, text="●", width=14,
                                    font=("Segoe UI", 9), text_color=TEXT_3,
                                    fg_color="transparent")
        self.net_dot.pack(side="left", padx=(14, 6), pady=8)
        self.lbl_net = ctk.CTkLabel(self.net_bar, text="组网状态检测中…", font=BODY_SM,
                                    text_color=TEXT_2, fg_color="transparent",
                                    cursor="hand2")
        self.lbl_net.pack(side="left", pady=8)
        ctk.CTkLabel(self.net_bar, text="›", font=("Segoe UI", 16),
                     text_color=TEXT_3, fg_color="transparent",
                     cursor="hand2").pack(side="right", padx=14, pady=8)
        for w in (self.net_bar, self.lbl_net, self.net_dot):
            w.bind("<Button-1>", self._open_netpanel)

        # ---- 待处理入口 ----
        self.btn_issues = ctk.CTkButton(
            self.root, text="", width=320, height=32, corner_radius=RADIUS_PILL,
            fg_color=SURFACE_2, hover_color=SURFACE_3, border_width=1,
            border_color=BORDER, text_color=DANGER, font=BODY_SM,
            command=self._open_issues)

        # ---- 按钮 ----
        actions = ctk.CTkFrame(self.root, fg_color="transparent")
        self.actions = actions
        actions.pack(pady=(SPACE_LG, 0))
        self.btn_sync = GradientButton(actions, "立即同步", width=180, height=48,
                                       command=self.service.sync_now)
        self.btn_sync.pack(side="left", padx=8)
        self.btn_pause = ctk.CTkButton(
            actions, text="暂停", width=120, height=48, corner_radius=RADIUS_PILL,
            fg_color="transparent", hover_color=SURFACE_3, border_width=1,
            border_color=BORDER, text_color=TEXT_2,
            font=("Microsoft YaHei UI", 13, "bold"), command=self._toggle_pause)
        self.btn_pause.pack(side="left", padx=8)

        self.lbl_hint = ctk.CTkLabel(self.root, text="右上角 ⚙ 可管理同步设置",
                                     font=("Microsoft YaHei UI", 10),
                                     text_color=TEXT_3, fg_color="transparent")
        self.lbl_hint.pack(side="bottom", pady=(0, 16))

    # ================= 背景烘焙 =================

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

    # ================= 状态刷新 =================

    def _tick(self) -> None:
        t = time.time() - self.t0
        st = self.service
        phase = st.phase if st.phase in PHASE_TEXT else "idle"

        target = {"paused": 0.05, "idle": 0.25, "syncing": 0.85,
                  "error": 0.7, "empty": 0.12}.get(phase, 0.25)
        self.energy += (target - self.energy) * 0.07

        progress = st.progress if phase == "syncing" and 0 <= st.progress <= 1 else -1.0
        frame = self.animator.render(t, self.energy, progress, alert=(phase == "error"))
        self._photo = ImageTk.PhotoImage(frame)
        self.canvas.create_image(220, 136, image=self._photo)

        self.lbl_status.configure(text=PHASE_TEXT.get(phase, "就绪"),
                                  text_color=PHASE_COLOR.get(phase, TEXT))

        if phase == "syncing" and st.current_file:
            sub = st.current_file
        elif phase == "error" and st.last_error:
            sub = st.last_error[:44]
        elif phase == "empty":
            sub = "添加一组文件夹后即可自动同步"
        else:
            sub = getattr(st, "last_summary", "") or st.last_status or "所有文件都是最新的"
        self.lbl_sub.configure(text=sub)

        if phase == "syncing" and 0 <= st.progress <= 1:
            self.progress_bar.set(st.progress)
        else:
            self.progress_bar.set(1.0 if phase == "idle" else 0.0)

        self.btn_pause.configure(text="继续" if phase == "paused" else "暂停")

        self._refresh_stats()
        self._refresh_net()
        self._refresh_issues()
        self._refresh_chips()
        self.root.after(33, self._tick)

    def _refresh_stats(self) -> None:
        now = time.time()
        if now - getattr(self, "_stats_checked", 0) < 5:
            return
        self._stats_checked = now
        try:
            cfg = load_config()
            pairs = len([p for p in cfg.pairs if p.enabled])
            self.stat_cards["pairs"].configure(text=str(pairs))
            last = getattr(self.service, "last_status", "") or "—"
            self.stat_cards["last"].configure(text=last.replace("已同步 ", "") if "已同步" in last else last[:8])
            n = len(getattr(self.service, "last_skipped", []) or [])
            self.stat_cards["skip"].configure(text=str(n) if n else "0",
                                              text_color=DANGER if n else TEXT)
        except Exception:
            pass

    def _refresh_net(self) -> None:
        now = time.time()
        if now - self._net_checked < 5:
            return
        self._net_checked = now
        try:
            from . import tailscale as ts

            mode_text, mode_ok, _kind = self.service.ts_status()
            stn = ts.status_cached()
        except Exception:
            return
        if stn.connected or mode_ok:
            ip = stn.self_device.ip if stn.self_device else ""
            online = sum(1 for p in stn.peers if p.online)
            text, color = f"{mode_text} · {ip} · {online} 台设备在线", ACCENT
        elif not stn.installed:
            text, color = "组网：未安装 Tailscale（点此查看方案）", TEXT_3
        else:
            text, color = f"{mode_text}（点此查看）", DANGER
        self.lbl_net.configure(text=text, text_color=color)
        self.net_dot.configure(text_color=color)

    def _refresh_issues(self) -> None:
        now = time.time()
        if now - self._issues_checked < 5:
            return
        self._issues_checked = now
        items = getattr(self.service, "last_skipped", []) or []
        if items:
            self.btn_issues.configure(text=f"⚠  {len(items)} 个文件名过长 · 去处理 ›")
            if not self._issues_shown:
                self.btn_issues.pack(pady=(SPACE_SM, 0), before=self.actions)
                self._issues_shown = True
        elif self._issues_shown:
            self.btn_issues.pack_forget()
            self._issues_shown = False

    def _refresh_chips(self) -> None:
        now = time.time()
        if now - getattr(self, "_chips_checked", 0) < 5:
            return
        self._chips_checked = now
        cfg = load_config()
        key = "|".join(f"{p.local_path}:{p.enabled}" for p in cfg.pairs)
        if key == self._chips_key:
            return
        self._chips_key = key
        for w in self.chips_box.winfo_children():
            w.destroy()
        if not cfg.pairs:
            self.lbl_hint.configure(text="点右上角 ⚙ 配置同步文件夹")
            return
        self.lbl_hint.configure(text="右上角 ⚙ 可管理同步设置")
        for p in cfg.pairs:
            if not p.enabled:
                continue
            name = p.local_path.rstrip("\\/").split("\\")[-1].split("/")[-1] or p.local_path
            chip = ctk.CTkFrame(self.chips_box, fg_color=SURFACE_2,
                                corner_radius=RADIUS_PILL,
                                border_width=1, border_color=BORDER)
            chip.pack(side="left", padx=4)
            ctk.CTkLabel(chip, text="●", width=12, font=("Segoe UI", 8),
                         text_color=ACCENT, fg_color="transparent").pack(
                side="left", padx=(12, 2), pady=6)
            ctk.CTkLabel(chip, text=name, font=BODY_SM, text_color=TEXT_2,
                         fg_color="transparent").pack(side="left", padx=(0, 12), pady=6)

    # ================= 交互 =================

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

    def _open_settings(self) -> None:
        self._chips_key = ""
        self.root.after(0, self.on_settings)

    def _open_netpanel(self, _e=None) -> None:
        from .netpanel import NetPanel

        try:
            mode_text = self.service.ts_status()[0]
        except Exception:
            mode_text = ""
        NetPanel.open(self.root, nas_hint="nas", mode_text=mode_text)

    def _open_issues(self) -> None:
        from .issues import IssuesWindow

        IssuesWindow.open(self.root, getattr(self.service, "last_skipped", []),
                          on_changed=self.service.sync_now)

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
