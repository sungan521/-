"""主界面：流霞粉紫 · 浮空真玻璃（静态）——对齐设计稿 design-demos/第二季-静态真玻璃.html（B）。

背景（玻璃卡/渐变带/胶囊/卡片/按钮）由 nassync.skin 2x 超采样烘焙；
文字全部 PIL 精渲染成图叠放（Hiragino W3/W6 + SF 兜底），无 Tk 控件底块。
"""

from __future__ import annotations

import threading
import time
from typing import Callable

import customtkinter as ctk
from PIL import ImageTk

from .config import load_config
from .skin import (
    ACTIONS_Y, BRAND_X, BRAND_Y, CARD_H_ROW, CARD_W, CARD_X, CARDS_Y, CHIP_H,
    CHIP_W, HERO_H, HERO_W, HERO_X, HERO_Y, MINI_H, MINI_W, MINI_X, MINI_Y,
    NAV_H, NAV_W, NAV_X, NAV_Y, NOTE_X, NOTE_Y, RIBBON_Y, STAT_H, STAT_Y,
    STATUS_H, STATUS_W, STATUS_X, STATUS_Y, WIN_H, WIN_W, render_home_chrome,
    text_png,
)
from .theme import DANGER

PHASE_TEXT = {
    "idle": "已同步",
    "syncing": "同步中",
    "paused": "已暂停",
    "error": "同步出错",
    "empty": "尚未配置",
}
NAV_ITEMS = ["状态总览", "同步文件夹", "组网管理", "设置"]


class HomeWindow:
    def __init__(self, service, on_settings: Callable[[], None]):
        self.service = service
        self.on_settings = on_settings
        self._last_pairs_key = ""
        self._net_snapshot = None
        self._items: dict[str, int] = {}
        self._text_spec: dict = {}
        self._item_photos: dict = {}

        ctk.set_appearance_mode("light")
        self.root = ctk.CTk()
        self.root.title("NAS 同步助手")
        self.root.geometry(f"{WIN_W}x{WIN_H}")
        self.root.resizable(False, False)
        self.root.configure(fg_color="#FBEFF5")
        self.root.overrideredirect(True)

        self._build()
        self._center()
        from .branding import polish_window

        polish_window(self.root)
        threading.Thread(target=self._net_refresher, daemon=True).start()
        self.root.after(60, self._poll)

    # ================= 画布构建 =================

    def _text(self, key: str, x: float, y: float, text, size: float,
              color: str, weight: str = "normal", anchor: str = "w",
              tracking: float = 0.0, opacity: float = 1.0) -> int:
        self._text_spec[key] = (size, color, weight, anchor, tracking, opacity)
        photo = self._render(key, text)
        item = self.canvas.create_image(x, y, image=photo, anchor=anchor)
        self._items[key] = item
        self._item_photos[item] = photo
        return item

    def _render(self, key: str, text):
        from PIL import Image as _I
        from .skin import text_run_png

        size, color, weight, _anchor, tracking, opacity = self._text_spec[key]
        runs = text if isinstance(text, list) else [(text, color, "bold" if weight == "bold" else "regular")]
        img = text_run_png(runs, size, tracking, opacity)
        if img is None:
            img = _I.new("RGBA", (2, 2), (0, 0, 0, 0))
        return ImageTk.PhotoImage(img, master=self.root)

    def _set_text(self, key: str, text) -> None:
        photo = self._render(key, text)
        item = self._items[key]
        self._item_photos[item] = photo
        self.canvas.itemconfigure(item, image=photo)

    def _build(self) -> None:
        from .branding import app_icon

        self._bg_rows = self._row_count()
        self._bg_photo = ImageTk.PhotoImage(render_home_chrome(self._bg_rows), master=self.root)
        self.canvas = ctk.CTkCanvas(self.root, width=WIN_W, height=WIN_H,
                                    bg="#FBEFF5", highlightthickness=0)
        self.canvas.place(x=0, y=0)
        self._bg_item = self.canvas.create_image(0, 0, anchor="nw", image=self._bg_photo)
        self.canvas.bind("<Button-1>", self._start_move)
        self.canvas.bind("<B1-Motion>", self._do_move)

        # ---- 玻璃卡：品牌（图标 30 + 两行字） ----
        brand_icon = ImageTk.PhotoImage(app_icon(30), master=self.root)
        self._item_photos["brand"] = brand_icon
        self.canvas.create_image(BRAND_X + 15, BRAND_Y + 15, image=brand_icon)
        self._text("brand_t", BRAND_X + 40, 48.5, "NAS 同步助手", 12.5, "#7C2A63", "bold")
        self._text("brand_s", BRAND_X + 40, 66, "N A S　S Y N C", 8.5, "#46203E",
                   tracking=1.0, opacity=0.75)

        # ---- 英雄带右下吉祥物贴纸（验收图元素） ----
        from pathlib import Path as _P
        from PIL import Image as _IM
        mascot = ImageTk.PhotoImage(
            _IM.open(_P(__file__).parent / "assets/mascot.png"), master=self.root)
        self._item_photos["mascot"] = mascot
        self.canvas.create_image(867, 80, image=mascot, anchor="nw")

        # ---- 玻璃卡：状态块 ----
        self._text("k", STATUS_X + 12, 100, "实 时 状 态", 8, "#B0629A", tracking=2.4)
        self._text("status", STATUS_X + 12, 119.5, "已同步", 18, "#A83378", "bold")
        self._text("sub", STATUS_X + 12, 144, "", 8.5, "#B0629A")

        # ---- 玻璃卡：导航（图标已烘焙；文字白/深） ----
        for i, name in enumerate(NAV_ITEMS):
            y = 186 + i * 37
            col = "#FFFFFF" if i == 0 else "#8E3D74"
            it = self._text(f"nav{i}", NAV_X + 35, y, name, 11.5, col,
                            "bold" if i == 0 else "normal")
            self.canvas.tag_bind(it, "<Button-1>", lambda _e, idx=i: self._on_nav(idx))

        # ---- 玻璃卡：快览 ----
        for i, k in enumerate(["文件总数", "下轮同步", "本地改动"]):
            y = 343.5 + i * 18
            self._text(f"mk{i}", MINI_X + 11, y, k, 9.5, "#A2558C")
            self._text(f"mv{i}", MINI_X + MINI_W - 11, y, "", 9.5, "#7C2A63", "bold",
                       anchor="e")

        # ---- 说明牌 ----
        self._text("note", NOTE_X + 14, 486,
                   "玻璃内的柔光 = 背景光晕的模糊副本 · 无任何动效 ·", 9.5, "#A2558C")
        self._text("note2", NOTE_X + 14, 502.5, "静态即高级", 9.5, "#A2558C")

        # ---- 英雄带文字 ----
        self._text("hk", HERO_X + 22, 37.5, "S Y N C　·　实 时 状 态", 9.5, "#FFFFFF",
                   tracking=3.0, opacity=0.85)
        self._text("hero", HERO_X + 22, 70.5, "已同步", 31, "#FFFFFF", "bold")
        self._text("hsub", HERO_X + 22, 104.5, "所有文件都是最新的", 10.5, "#FFFFFF",
                   opacity=0.88)

        # ---- 英雄带右上三胶囊（数值 + 标签） ----
        for i in range(3):
            cx = 653.5 + i * 91
            self._text(f"hc{i}", cx, 61.5, "", 14, "#FFFFFF", "bold", anchor="center")
            self._text(f"hk{i}", cx, 85, "", 8.5, "#FFFFFF", anchor="center",
                       tracking=1.5, opacity=0.85)

        # ---- 统计五格 ----
        for i in range(5):
            x = 361.6 + i * 120.2
            self._text(f"sv{i}", x, 159, "—", 13, "#D6499C", "bold", anchor="center")
            self._text(f"sk{i}", x, 180.5, "", 8, "#B97EAC", anchor="center", tracking=1.5)

        # ---- 明细卡文字 ----
        for i in range(3):
            y = CARDS_Y + i * (CARD_H_ROW + 10)
            self._text(f"cn{i}", 337, y + 19, "", 12, "#46203E", "bold")
            self._text(f"cs{i}", 883, y + 19, "", 9.5, "#D6499C", "bold", anchor="e")
            self._text(f"cd2{i}", 337, y + 37, "", 9, "#A2779A")

        # ---- 按钮（功能保留，置于卡片下方空区） ----
        it = self._text("btn_sync", HERO_X + 88, 461, "立即同步", 13, "#FFFFFF",
                        "bold", anchor="center")
        self.canvas.tag_bind(it, "<Button-1>", lambda _e: self.service.sync_now())
        it = self._text("btn_pause", HERO_X + 251, 461, "暂停", 13, "#8E3D74",
                        "bold", anchor="center")
        self.canvas.tag_bind(it, "<Button-1>", lambda _e: self._toggle_pause())

        # ---- 底部信息条（混排：普通 + 紫粗） ----
        self._text("ribbon", 312, 533, [], 10, "#A2558C")
        self._text("ribbon_r", 892, 533, "", 10, "#A2558C", anchor="e")

        # ---- 问题入口 / 警示 ----
        self._text("issues", HERO_X, WIN_H - 30, "", 10, DANGER, "bold")
        self.canvas.itemconfigure(self._items["issues"], state="hidden")
        self.canvas.tag_bind(self._items["issues"], "<Button-1>", lambda _e: self._open_issues())
        self._text("warn", HERO_X, WIN_H - 10, "", 10, DANGER)
        self.canvas.itemconfigure(self._items["warn"], state="hidden")
        self._issues_shown = False

        self._refresh_pairs()

    def _on_nav(self, idx: int) -> None:
        if idx in (1, 3):
            self._open_settings()
        elif idx == 2:
            self._open_netpanel()

    # ================= 状态轮询 =================

    def _poll(self) -> None:
        st = self.service
        phase = st.phase if st.phase in PHASE_TEXT else "idle"
        self._set_text("status", PHASE_TEXT.get(phase, "已同步"))
        self._set_text("hero", PHASE_TEXT.get(phase, "已同步"))

        import datetime
        now_s = datetime.datetime.now().strftime("%H:%M")
        elapsed = getattr(st, "last_elapsed", 0) or 0
        skipped = len(getattr(st, "last_skipped", []) or [])
        if phase == "syncing" and st.current_file:
            sub = st.current_file
            hsub = sub
        elif phase == "error" and st.last_error:
            sub = st.last_error.replace("https://", "").replace("http://", "")
            hsub = sub
        elif phase == "empty":
            sub = "添加一组文件夹后即可自动同步"
            hsub = sub
        else:
            sub = f"今天 {now_s} · {elapsed:.0f}s · 跳过 {skipped}"
            hsub = f"所有文件都是最新的 · 今天 {now_s} · 本轮 {elapsed:.0f}s"
        self._set_text("sub", sub if len(sub) <= 24 else sub[:23] + "…")
        self._set_text("hsub", hsub if len(hsub) <= 44 else hsub[:43] + "…")
        self._set_text("btn_pause", "继续" if phase == "paused" else "暂停")

        self._refresh_pairs()
        self._refresh_mini()
        self._refresh_issues()
        self.root.after(500, self._poll)

    def _refresh_mini(self) -> None:
        st = self.service
        cfg = load_config()
        files = getattr(st, "last_files", 0)
        pairs = [p for p in cfg.pairs if p.enabled]
        self._set_text("mv0", f"{files:,}" if files else f"{len(pairs)} 对")
        secs = max(0, int(getattr(st, "seconds_to_next", lambda: cfg.interval_seconds)()))
        self._set_text("mv1", f"{secs // 60} 分 {secs % 60} 秒" if secs else "即将")
        self._set_text("mv2", "即时同步")
        fb = getattr(st, "last_bytes", 0)
        size_txt = f"{fb / 1e9:.1f} GB" if fb >= 1e9 else (f"{fb / 1e6:.0f} MB" if fb else "")
        files_txt = f"{files:,}" if files else "—"
        up, down = getattr(st, "tx_up", 0), getattr(st, "tx_down", 0)
        skipped = len(getattr(st, "last_skipped", []) or [])
        # 英雄带三胶囊：文件 / 容量 / 传收
        self._set_text("hc0", files_txt)
        self._set_text("hk0", "文 件")
        self._set_text("hc1", size_txt or "—")
        self._set_text("hk1", "容 量")
        self._set_text("hc2", f"{up} / {down}")
        self._set_text("hk2", "传 / 收")
        # 五格
        vals = [files_txt, size_txt or "—",
                f"{getattr(st, 'last_elapsed', 0):.0f}s" if getattr(st, "last_elapsed", 0) else "—",
                str(skipped), "1" if st.phase == "error" else "0"]
        ks = ["文 件", "容 量", "上 轮", "跳 过", "错 误"]
        for i in range(5):
            self._set_text(f"sv{i}", vals[i])
            self._set_text(f"sk{i}", ks[i])
        # 底部条（混排：正文 #A2558C + 紫粗 #8B5CF6）
        t, b, r = "#A2558C", "#8B5CF6", "regular"
        self._set_text("ribbon", [
            ("下轮自动同步 ", t, r), (f"{secs // 60} 分 {secs % 60} 秒", b, "bold"),
            (" 后　　本地改动 ", t, r), ("即时同步", b, "bold"),
            ("　　今日 ", t, r), (f"{up} 传 · {down} 收", b, "bold"),
        ])
        self._set_text("ribbon_r", "⚙ 设置 · 保存即生效")

    def _refresh_issues(self) -> None:
        now = time.time()
        if now - getattr(self, "_issues_checked", 0) < 4:
            return
        self._issues_checked = now
        items = getattr(self.service, "last_skipped", []) or []
        if items:
            self._set_text("issues", f"⚠ {len(items)} 个文件名过长 · 去处理 ›")
            self.canvas.itemconfigure(self._items["issues"], state="normal")
            self._issues_shown = True
        elif self._issues_shown:
            self.canvas.itemconfigure(self._items["issues"], state="hidden")
            self._issues_shown = False

    def _row_count(self) -> int:
        cfg = load_config()
        n = sum(1 for p in cfg.pairs if p.enabled) + 1
        return max(1, min(3, n))

    def _rebg_async(self, n: int) -> None:
        """行数变化时后台重烘焙背景（约 4s），完成后换画布底图。"""
        if getattr(self, "_bg_baking", False):
            return
        self._bg_baking = True

        def work():
            img = render_home_chrome(n)

            def apply():
                self._bg_rows = n
                self._bg_photo = ImageTk.PhotoImage(img, master=self.root)
                self.canvas.itemconfigure(self._bg_item, image=self._bg_photo)
                self._bg_baking = False

            self.root.after(0, apply)

        threading.Thread(target=work, daemon=True).start()

    def _refresh_pairs(self) -> None:
        now = time.time()
        if now - getattr(self, "_pairs_checked", 0) < 5:
            return
        self._pairs_checked = now
        cfg = load_config()
        net_key = self._net_snapshot[0] if self._net_snapshot else ""
        key = "|".join(f"{p.local_path}:{p.enabled}:{p.remote_path}" for p in cfg.pairs) + "|" + net_key
        if key == self._last_pairs_key:
            return
        self._last_pairs_key = key

        def short(p):
            home = str(__import__("pathlib").Path.home())
            return p.replace(home, "~")

        rows: list[tuple[str, str, str]] = []
        for p in cfg.pairs:
            if not p.enabled:
                continue
            name = p.local_path.rstrip("\\/").split("\\")[-1].split("/")[-1] or p.local_path
            stats = getattr(self.service, "pair_stats", {}).get(p.local_path.lower(), (0, 0, ""))
            cnt = f"{stats[0]:,} 个文件" if stats[0] else "等待首轮扫描"
            sz = f"{stats[1] / 1e9:.1f} GB" if stats[1] >= 1e9 else (f"{stats[1] / 1e6:.0f} MB" if stats[1] else "")
            detail = f"{cnt}" + (f" · {sz}" if sz else "") + \
                     f" · 双向 · {short(p.local_path)} ↔ {p.normalized_remote()}"
            rows.append((name, detail, stats[2]))
        net_text = net_key or "组网状态检测中…"
        rows.append(("组网：" + (net_text.split("·")[0].strip() or "—"),
                     f"{net_text} · 备用 nas.tail47e5b0.ts.net",
                     "NAS 37ms" if "已连接" in net_text else ""))
        rows = rows[:3]
        if len(rows) != getattr(self, "_bg_rows", 3):
            self._rebg_async(len(rows))

        for i in range(3):
            if i < len(rows):
                name, detail, st = rows[i]
                self._set_text(f"cn{i}", name)
                self._set_text(f"cs{i}", st)
                self._set_text(f"cd2{i}", detail if len(detail) <= 56 else detail[:55] + "…")
                for k in ("cn", "cs", "cd2"):
                    self.canvas.itemconfigure(self._items[f"{k}{i}"], state="normal")
            else:
                for k in ("cn", "cs", "cd2"):
                    self.canvas.itemconfigure(self._items[f"{k}{i}"], state="hidden")

    # ================= 行为 =================

    def _start_move(self, e) -> None:
        self.root._dx = e.x_root - self.root.winfo_x()
        self.root._dy = e.y_root - self.root.winfo_y()

    def _do_move(self, e) -> None:
        self.root.geometry(f"+{e.x_root - self.root._dx}+{e.y_root - self.root._dy}")

    def _center(self) -> None:
        self.root.update_idletasks()
        x = (self.root.winfo_screenwidth() - WIN_W) // 2
        y = (self.root.winfo_screenheight() - WIN_H) // 2
        self.root.geometry(f"{WIN_W}x{WIN_H}+{x}+{y}")

    def _close(self) -> None:
        self.root.withdraw()

    def _minimize(self) -> None:
        try:
            self.root.iconify()
        except Exception:
            self.root.overrideredirect(False)
            self.root.iconify()
            self.root.after(200, lambda: self.root.overrideredirect(True))

    def _toggle_pause(self) -> None:
        self.service.toggle_pause()

    def _net_refresher(self) -> None:
        from . import tailscale as ts

        try:
            from .util import detect_rival_sync

            rival = detect_rival_sync()
            if rival:
                text = f"⚠ 检测到{rival}正在同步同一文件夹——建议退出它"

                def _warn(t=text):
                    self._set_text("warn", t)
                    self.canvas.itemconfigure(self._items["warn"], state="normal")

                self.root.after(0, _warn)
        except Exception:
            pass
        while True:
            try:
                ts.status_cached(refresh=True)
                try:
                    mode_text, mode_ok, mode_kind = self.service.ts_status()
                    st = ts.status_cached()
                    if not st.installed and mode_kind == "none":
                        text = "组网：不可用"
                    elif st.connected or mode_ok:
                        ip = st.self_device.ip if st.self_device else ""
                        online = sum(1 for p in st.peers if p.online)
                        text = f"{mode_text} · {ip} · {online} 台设备在线"
                    else:
                        text = mode_text
                except Exception:
                    text = "组网状态：获取失败"
                self._net_snapshot = (text, "#1E9E3C" if "已连接" in text else "#B0629A")
            except Exception:
                pass
            time.sleep(10)

    def _open_netpanel(self, _e=None) -> None:
        from .netpanel import NetPanel

        NetPanel.open(self.root, nas_hint="nas",
                      mode_text=(self._net_snapshot or ("", ""))[0])

    def _open_settings(self) -> None:
        self._last_pairs_key = ""
        self.root.after(0, self.on_settings)

    def _open_issues(self) -> None:
        from .issues import IssuesWindow

        IssuesWindow.open(self.root, getattr(self.service, "last_skipped", []),
                          on_changed=self.service.sync_now)

    # ================= 线程安全出入口 =================

    def show_threadsafe(self) -> None:
        try:
            self.root.after(0, self.show)
        except Exception:
            pass

    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:
            pass

    def destroy_threadsafe(self) -> None:
        try:
            self.root.after(0, self.root.destroy)
        except Exception:
            pass

    def run(self) -> None:
        self.root.mainloop()
