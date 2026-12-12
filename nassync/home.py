"""主界面：无边框状态窗 + 同步动画 + 隐藏式设置入口。

视觉遵循 nassync.theme 设计令牌（Fluent/HIG 风格）。
"""

from __future__ import annotations

import threading
import time
from typing import Callable

import customtkinter as ctk
from PIL import ImageTk

from .anim import SyncAnimator
from .config import load_config
from .theme import (
    ACCENT, ACCENT_HOVER, ACCENT_INK, BG, BODY, BODY_SM, DANGER, DISPLAY,
    DANGER_HOVER, RADIUS_MD, RADIUS_PILL, SPACE_LG, SPACE_MD, SPACE_SM, SPACE_XL,
    SURFACE, SURFACE_2, SURFACE_3, BORDER, BORDER_LIGHT, TEXT, TEXT_2, TEXT_3, TITLE, WARN,
)
from .widgets import GradientButton

FONT_CHIP = BODY_SM
FONT_BTN = ("Microsoft YaHei UI", 13, "bold")
FONT_ICON = ("Segoe UI Symbol", 12)

PHASE_TEXT = {
    "idle": "已同步",
    "syncing": "同步中",
    "paused": "已暂停",
    "error": "同步出错",
    "empty": "尚未配置",
}
PHASE_COLOR = {
    "idle": TEXT,
    "syncing": ACCENT,
    "paused": WARN,
    "error": DANGER,
    "empty": TEXT_2,
}


class HomeWindow:
    def __init__(self, service, on_settings: Callable[[], None]):
        self.service = service
        self.on_settings = on_settings
        self.animator = SyncAnimator((420, 300))
        self.t0 = time.time()
        self.energy = 0.25
        self._photo = None
        self._img_item = None
        self._last_chips_key = ""
        self._net_snapshot = None   # 后台线程算好的组网状态（文字, 颜色）

        ctk.set_appearance_mode("dark")
        self.root = ctk.CTk()
        self.root.title("NAS 同步助手")
        self.root.geometry("460x660")
        self.root.resizable(False, False)
        self.root.configure(fg_color=BG)
        self.root.overrideredirect(True)

        self._build()
        self._center()
        from .branding import polish_window

        polish_window(self.root)
        threading.Thread(target=self._net_refresher, daemon=True).start()
        self.root.after(50, self._tick)

    # ================= 布局 =================

    def _build(self) -> None:
        # ---- 标题栏 ----
        bar = ctk.CTkFrame(self.root, fg_color=BG, height=48, corner_radius=0)
        bar.pack(fill="x", side="top")
        bar.pack_propagate(False)

        from .branding import app_icon

        _img = app_icon(22)
        self._bar_icon = ctk.CTkImage(light_image=_img, dark_image=_img, size=(22, 22))
        icon_lbl = ctk.CTkLabel(bar, image=self._bar_icon, text="", fg_color="transparent")
        icon_lbl.pack(side="left", padx=(SPACE_XL, SPACE_SM), pady=13)
        title = ctk.CTkLabel(bar, text="NAS 同步助手", font=TITLE,
                             text_color=TEXT, fg_color="transparent")
        title.pack(side="left")
        for w in (bar, title, icon_lbl):
            w.bind("<Button-1>", self._start_move)
            w.bind("<B1-Motion>", self._do_move)

        btn = dict(width=34, height=34, corner_radius=17,
                   fg_color="transparent", hover_color=SURFACE_3,
                   text_color=TEXT_2, font=FONT_ICON)
        btn_close = dict(btn, hover_color=DANGER_HOVER, text_color=DANGER)
        ctk.CTkButton(bar, text="✕", command=self._close, **btn_close).pack(side="right", padx=(2, 16), pady=7)
        ctk.CTkButton(bar, text="─", command=self._minimize, **btn).pack(side="right", padx=2, pady=7)
        ctk.CTkButton(bar, text="⚙", command=self._open_settings, **btn).pack(side="right", padx=(16, 2), pady=7)

        # ---- 动画 ----
        self.canvas = ctk.CTkCanvas(self.root, width=420, height=290,
                                    bg=BG, highlightthickness=0)
        self.canvas.pack(pady=(SPACE_SM, 0))

        # ---- 状态文案 ----
        self.lbl_status = ctk.CTkLabel(self.root, text="就绪", font=DISPLAY,
                                       text_color=TEXT, fg_color="transparent")
        self.lbl_status.pack(pady=(SPACE_SM, 0))
        self.lbl_sub = ctk.CTkLabel(self.root, text="", font=BODY,
                                    text_color=TEXT_2, fg_color="transparent")
        self.lbl_sub.pack(pady=(6, 0))

        # ---- 进度条（同步时显示） ----
        self.progress_bar = ctk.CTkProgressBar(
            self.root, width=300, height=6, corner_radius=3,
            fg_color=SURFACE_2, progress_color=ACCENT,
        )
        self.progress_bar.set(0)
        self.progress_bar.pack(pady=(12, 0))

        # ---- 文件夹胶囊 ----
        self.chips_box = ctk.CTkFrame(self.root, fg_color="transparent")
        self.chips_box.pack(fill="x", padx=28, pady=(SPACE_LG, 0))

        # ---- 组网状态条 ----
        self.net_bar = ctk.CTkFrame(self.root, fg_color=SURFACE, corner_radius=RADIUS_MD,
                                    height=38, cursor="hand2",
                                    border_width=1, border_color=BORDER)
        self.net_bar.pack(fill="x", padx=28, pady=(SPACE_MD, 0))
        self.net_dot = ctk.CTkLabel(self.net_bar, text="●", width=14,
                                    font=("Segoe UI", 9), text_color=TEXT_3,
                                    fg_color="transparent")
        self.net_dot.pack(side="left", padx=(14, 6), pady=8)
        self.lbl_net = ctk.CTkLabel(self.net_bar, text="组网状态检测中…", font=FONT_CHIP,
                                    text_color=TEXT_2, fg_color="transparent",
                                    cursor="hand2")
        self.lbl_net.pack(side="left", pady=8)
        self.lbl_net_arrow = ctk.CTkLabel(self.net_bar, text="›", font=("Segoe UI", 16),
                                          text_color=TEXT_3, fg_color="transparent",
                                          cursor="hand2")
        self.lbl_net_arrow.pack(side="right", padx=14, pady=8)
        for w in (self.net_bar, self.lbl_net, self.net_dot, self.lbl_net_arrow):
            w.bind("<Button-1>", self._open_netpanel)

        # ---- 待处理问题入口（有过长文件名时出现） ----
        self.btn_issues = ctk.CTkButton(
            self.root, text="", width=300, height=30, corner_radius=RADIUS_PILL,
            fg_color=SURFACE_2, hover_color=SURFACE_3, border_width=1,
            border_color=BORDER, text_color=DANGER, font=FONT_CHIP,
            command=self._open_issues,
        )
        self._issues_shown = False

        # ---- 操作按钮 ----
        actions = ctk.CTkFrame(self.root, fg_color="transparent")
        self.actions = actions
        actions.pack(pady=(SPACE_XL, 0))
        self.btn_sync = GradientButton(actions, "立即同步", width=176, height=48,
                                       command=self.service.sync_now)
        self.btn_sync.pack(side="left", padx=8)
        self.btn_pause = ctk.CTkButton(
            actions, text="暂停", width=118, height=48, corner_radius=RADIUS_PILL,
            fg_color="transparent", hover_color=SURFACE_3, border_width=1,
            border_color=BORDER_LIGHT, text_color=TEXT_2, font=FONT_BTN,
            command=self._toggle_pause,
        )
        self.btn_pause.pack(side="left", padx=8)

        self.lbl_hint = ctk.CTkLabel(self.root, text="右上角 ⚙ 可管理同步设置",
                                     font=ctk.CTkFont(size=10), text_color=TEXT_3,
                                     fg_color="transparent")
        self.lbl_hint.pack(side="bottom", pady=(0, 4))

        self.lbl_warn = ctk.CTkLabel(self.root, text="", font=ctk.CTkFont(size=10),
                                     text_color=DANGER, fg_color="transparent",
                                     wraplength=400)
        self.lbl_warn.pack(side="bottom", pady=(0, 6))

    # ================= 动画与状态 =================

    def _tick(self) -> None:
        if self.root.state() != "normal" or not self.root.winfo_viewable():
            # 缩到托盘/最小化时不开动画，省 CPU
            self.root.after(500, self._tick)
            return
        t = time.time() - self.t0
        st = self.service
        phase = st.phase if st.phase in PHASE_TEXT else "idle"

        target = {"paused": 0.05, "idle": 0.25, "syncing": 0.85,
                  "error": 0.7, "empty": 0.12}.get(phase, 0.25)
        self.energy += (target - self.energy) * 0.07

        progress = st.progress if phase == "syncing" and 0 <= st.progress <= 1 else -1.0
        frame = self.animator.render(t, self.energy, progress, alert=(phase == "error"))
        self._photo = ImageTk.PhotoImage(frame)
        if self._img_item is None:
            self._img_item = self.canvas.create_image(210, 145, image=self._photo)
        else:
            self.canvas.itemconfig(self._img_item, image=self._photo)

        # 标题按状态着色
        self.lbl_status.configure(text=PHASE_TEXT.get(phase, "就绪"),
                                  text_color=PHASE_COLOR.get(phase, TEXT))

        # 文案
        if phase == "syncing" and st.current_file:
            sub = st.current_file
        elif phase == "error" and st.last_error:
            err = st.last_error.replace("https://", "").replace("http://", "")
            sub = err if len(err) <= 46 else err[:45] + "…"
        elif phase == "empty":
            sub = "添加一组文件夹后即可自动同步"
        else:
            sub = getattr(st, "last_summary", "") or st.last_status or "所有文件都是最新的"
        self.lbl_sub.configure(text=sub)

        # 进度条
        if phase == "syncing" and 0 <= st.progress <= 1:
            self.progress_bar.set(st.progress)
        else:
            self.progress_bar.set(1.0 if phase == "idle" else 0.0)

        self.btn_pause.configure(text="继续" if phase == "paused" else "暂停")

        self._refresh_net()
        self._refresh_issues()
        self._refresh_chips()
        # 空闲 10fps 足够，同步/出错才上 20fps
        self.root.after(100 if self.energy < 0.3 else 50, self._tick)

    def _refresh_issues(self) -> None:
        now = time.time()
        if now - getattr(self, "_issues_checked", 0) < 4:
            return
        self._issues_checked = now
        items = getattr(self.service, "last_skipped", []) or []
        if items and not self._issues_shown:
            self.btn_issues.configure(text=f"⚠  {len(items)} 个文件名过长 · 去处理 ›")
            self.btn_issues.pack(pady=(8, 0), before=self.actions)
            self._issues_shown = True
            self.root.geometry("460x700")
        elif items and self._issues_shown:
            self.btn_issues.configure(text=f"⚠  {len(items)} 个文件名过长 · 去处理 ›")
        elif not items and self._issues_shown:
            self.btn_issues.pack_forget()
            self._issues_shown = False
            self.root.geometry("460x660")

    def _open_issues(self) -> None:
        from .issues import IssuesWindow

        IssuesWindow.open(self.root, getattr(self.service, "last_skipped", []),
                          on_changed=self.service.sync_now)

    def _refresh_net(self) -> None:
        snap = self._net_snapshot
        if not snap:
            return
        text, color = snap
        self.lbl_net.configure(text=text, text_color=color)
        self.net_dot.configure(text_color=color)

    def _refresh_chips(self) -> None:
        now = time.time()
        if now - getattr(self, "_chips_checked", 0) < 5:
            return
        self._chips_checked = now
        cfg = load_config()
        key = "|".join(f"{p.local_path}:{p.enabled}" for p in cfg.pairs)
        if key == self._last_chips_key:
            return
        self._last_chips_key = key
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
            chip = ctk.CTkFrame(self.chips_box, fg_color=SURFACE_2, corner_radius=RADIUS_PILL,
                                border_width=1, border_color=BORDER)
            chip.pack(side="left", padx=4)
            dot = ctk.CTkLabel(chip, text="●", width=12, font=("Segoe UI", 8),
                               text_color=ACCENT, fg_color="transparent")
            dot.pack(side="left", padx=(12, 2), pady=6)
            ctk.CTkLabel(chip, text=name, font=FONT_CHIP, text_color=TEXT_2,
                         fg_color="transparent").pack(side="left", padx=(0, 12), pady=6)

    # ================= 窗口行为 =================

    def _start_move(self, e) -> None:
        self.root._dx = e.x_root - self.root.winfo_x()
        self.root._dy = e.y_root - self.root.winfo_y()

    def _do_move(self, e) -> None:
        self.root.geometry(f"+{e.x_root - self.root._dx}+{e.y_root - self.root._dy}")

    def _center(self) -> None:
        self.root.update_idletasks()
        w, h = 460, 660
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 3
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _minimize(self) -> None:
        self.root.overrideredirect(False)
        self.root.iconify()

    def _restore_frameless(self, _e=None) -> None:
        if self.root.state() == "iconic":
            return
        self.root.overrideredirect(True)

    def _close(self) -> None:
        self.root.withdraw()

    def _toggle_pause(self) -> None:
        self.service.toggle_pause()

    def _net_refresher(self) -> None:
        """后台线程：刷新 Tailscale 状态并生成组网状态快照（子进程不占 UI 线程）。"""
        from . import tailscale as ts

        try:
            from .util import detect_rival_sync

            rival = detect_rival_sync()
            if rival:
                self.root.after(0, lambda: self.lbl_warn.configure(
                    text=f"⚠ 检测到{rival}正在同步同一文件夹——两套同步会互相打架，建议退出它"))
        except Exception:
            pass
        while True:
            try:
                ts.status_cached(refresh=True)
                try:
                    mode_text, mode_ok, mode_kind = self.service.ts_status()
                    st = ts.status_cached()
                    if not st.installed and mode_kind == "none":
                        text, color = "组网：不可用（点此查看方案）", TEXT_3
                    elif st.connected or mode_ok:
                        ip = st.self_device.ip if st.self_device else ""
                        online = sum(1 for p in st.peers if p.online)
                        text = f"{mode_text} · {ip} · {online} 台设备在线"
                        color = ACCENT
                    else:
                        text, color = f"{mode_text}（点此查看）", DANGER
                except Exception:
                    text, color = "组网状态：获取失败", TEXT_3
                self._net_snapshot = (text, color)
            except Exception:
                pass
            time.sleep(10)

    def _open_netpanel(self, _e=None) -> None:
        from .netpanel import NetPanel

        mode_text = (self._net_snapshot or ("", ""))[0]
        NetPanel.open(self.root, nas_hint="nas", mode_text=mode_text)

    def _open_settings(self) -> None:
        # 必须回到主线程开窗（Tk 只能主线程操作）
        self._last_chips_key = ""  # 设置保存后刷新胶囊
        self.root.after(0, self.on_settings)

    def show(self) -> None:
        self.root.deiconify()
        self.root.overrideredirect(True)
        self.root.lift()
        self.root.focus_force()
        try:
            from .transitions import fade_in

            fade_in(self.root, 200)
        except Exception:
            pass

    def show_threadsafe(self) -> None:
        """托盘线程调用：投递回主线程。"""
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
