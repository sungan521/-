"""设置界面（customtkinter 深色卡片式 UI）。

外观：深色底 + 绿色主色，卡片分区布局。
对外接口不变：SettingsWindow(on_saved).run()
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import customtkinter as ctk
from tkinter import filedialog

from .config import AppConfig, SyncPair, WebDavConfig, load_config, save_config
from .webdav import WebDavClient, WebDavError

# ---- 视觉规范（统一取自 theme 设计令牌） ----
from .theme import (  # noqa: E402
    ACCENT, ACCENT_HOVER, ACCENT_INK, ACCENT_SOFT, BG, DANGER, DANGER_HOVER,
    BORDER as CARD_LINE, SURFACE as CARD, SURFACE_2 as ROW, SURFACE_3,
    TEXT, TEXT_2 as TEXT_DIM, RADIUS_LG, RADIUS_PILL,
)

INTERVAL_PRESETS = [("1 分钟", 60), ("3 分钟", 180), ("5 分钟", 300), ("15 分钟", 900)]

FONT = ("Microsoft YaHei UI", 12)
FONT_DIM = ("Microsoft YaHei UI", 11)
FONT_TITLE = ("Microsoft YaHei UI", 20, "bold")
FONT_CARD = ("Microsoft YaHei UI", 13, "bold")


def _shorten(text: str, n: int = 40) -> str:
    """中间省略：保留头尾（路径/错误的头尾最有信息量）。"""
    if len(text) <= n:
        return text
    head = (n - 1) // 2
    tail = n - 1 - head
    return text[:head] + "…" + text[-tail:]


class SettingsWindow:
    def __init__(self, on_saved=None, master=None):
        self.on_saved = on_saved
        self.cfg: AppConfig = load_config()
        self.pairs: list[SyncPair] = [SyncPair.from_json(p.to_json()) for p in self.cfg.pairs]

        ctk.set_appearance_mode("dark")
        if master is not None:
            self.root = ctk.CTkToplevel(master)
            self.root.transient(master.winfo_toplevel())
        else:
            self.root = ctk.CTk()
        self.root.title("NAS 同步助手 - 设置")
        self.root.geometry("660x760")
        self.root.minsize(600, 680)
        self.root.configure(fg_color=BG)
        from .branding import polish_window

        polish_window(self.root)

        self._build()
        self._load_into_form()
        self._rebuild_pairs()

    # ================= UI 结构 =================

    def _build(self) -> None:
        outer = ctk.CTkScrollableFrame(self.root, fg_color=BG, corner_radius=0)
        outer.pack(fill="both", expand=True)
        outer.grid_columnconfigure(0, weight=1)

        # ---- 页头 ----
        head = ctk.CTkFrame(outer, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=28, pady=(24, 8))
        ctk.CTkLabel(head, text="NAS 同步助手", font=FONT_TITLE, text_color=TEXT,
                     fg_color="transparent").pack(anchor="w")
        ctk.CTkLabel(head, text="把本地文件夹和你的 NAS 保持双向同步",
                     font=FONT_DIM, text_color=TEXT_DIM, fg_color="transparent").pack(anchor="w", pady=(2, 0))

        # ---- 卡片 1：NAS 连接 ----
        # ---- 分段标签（清晰的三段式布局） ----
        tab_bar = ctk.CTkFrame(outer, fg_color=CARD, corner_radius=RADIUS_PILL,
                               border_width=1, border_color=CARD_LINE)
        tab_bar.grid(row=1, column=0, sticky="w", padx=28, pady=(6, 2))
        self._tab_active = "pairs"
        self._tab_buttons: dict[str, ctk.CTkButton] = {}
        for key, label in (("pairs", "同步文件夹"), ("conn", "NAS 连接"), ("adv", "高级")):
            btn = ctk.CTkButton(
                tab_bar, text=label, width=110, height=32, corner_radius=RADIUS_PILL,
                fg_color="transparent", hover_color=SURFACE_3, text_color=TEXT_DIM,
                font=FONT, command=lambda k=key: self._show_tab(k),
            )
            btn.pack(side="left", padx=4, pady=4)
            self._tab_buttons[key] = btn

        conn = self._card(outer, 2, "NAS 连接", "支持 WebDAV 的 NAS / 私有云；主备地址自动切换")
        conn.grid_columnconfigure(1, weight=1)

        self.var_url = ctk.StringVar()
        self.var_url_backup = ctk.StringVar()
        self.var_user = ctk.StringVar()
        self.var_pass = ctk.StringVar()
        self.var_verify_ssl = ctk.BooleanVar(value=True)
        self.var_ts_authkey = ctk.StringVar()
        self.var_ts_proxy = ctk.StringVar()

        self._form_row(conn, 2, "服务器地址", self.var_url, placeholder="https://nas.example.com:5000/dav")
        self._form_row(conn, 3, "用户名", self.var_user)
        self._form_row(conn, 4, "密码", self.var_pass, show="*")

        btn_row = ctk.CTkFrame(conn, fg_color="transparent")
        btn_row.grid(row=5, column=0, columnspan=2, sticky="e", padx=16, pady=(8, 14))
        self.lbl_conn_status = ctk.CTkLabel(btn_row, text="", font=FONT_DIM,
                                            text_color=TEXT_DIM, fg_color="transparent")
        self.lbl_conn_status.pack(side="left", padx=(0, 12))
        ctk.CTkButton(
            btn_row, text="测试连接", width=110, height=32, corner_radius=8,
            fg_color="transparent", hover_color="#33393D", border_width=1,
            border_color="#454C50", text_color=TEXT, font=FONT,
            command=self._test_conn,
        ).pack(side="left")

        # ---- 卡片 2：同步文件夹 ----
        pairs_card = self._card(outer, 3, "同步文件夹", "双向同步 · 可从 NAS 或本地任一侧开始添加")
        pairs_card.grid_columnconfigure(0, weight=1)

        self.pairs_box = ctk.CTkScrollableFrame(
            pairs_card, fg_color="transparent", corner_radius=8, height=190,
        )
        self.pairs_box.grid(row=2, column=0, sticky="ew", padx=12, pady=(4, 0))

        add_row = ctk.CTkFrame(pairs_card, fg_color="transparent")
        add_row.grid(row=3, column=0, sticky="e", padx=12, pady=(6, 14))
        self.lbl_pair_hint = ctk.CTkLabel(add_row, text="", font=FONT_DIM,
                                          text_color=TEXT_DIM, fg_color="transparent")
        self.lbl_pair_hint.pack(side="left", padx=(0, 12))
        ctk.CTkButton(
            add_row, text="＋  添加文件夹", width=130, height=32, corner_radius=8,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#0B1F12",
            font=FONT, command=self._add_pair,
        ).pack(side="left")

        # ---- 高级设置（默认折叠） ----
        adv_card = self._card(outer, 4, "")
        head = ctk.CTkFrame(adv_card, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=8, pady=(10, 2))
        adv_card.grid_columnconfigure(0, weight=1)
        self.var_adv_open = ctk.BooleanVar(value=False)
        self.btn_adv = ctk.CTkButton(
            head, text="高级设置   ▾", anchor="w", height=30, corner_radius=8,
            fg_color="transparent", hover_color="#2C3134", text_color=TEXT_DIM,
            font=FONT_CARD, command=self._toggle_adv,
        )
        self.btn_adv.pack(fill="x")

        self.adv_body = ctk.CTkFrame(adv_card, fg_color="transparent")

        ctk.CTkSwitch(
            self.adv_body, text="校验 HTTPS 证书（NAS 是自签证书时关闭）",
            variable=self.var_verify_ssl, font=FONT_DIM, text_color=TEXT_DIM,
            progress_color=ACCENT, button_color=ACCENT, fg_color="#3A4044",
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=12, pady=(6, 2))

        ctk.CTkLabel(self.adv_body, text="备用地址", font=FONT, text_color=TEXT_DIM,
                     fg_color="transparent").grid(row=1, column=0, sticky="w", padx=12, pady=6)
        ctk.CTkEntry(
            self.adv_body, textvariable=self.var_url_backup, height=32, corner_radius=8,
            fg_color="#1B1D1F", border_color="#3A4044", border_width=1,
            text_color=TEXT, font=FONT_DIM,
            placeholder_text="主地址不通时自动切换，如外网通道地址",
            placeholder_text_color="#5C666B",
        ).grid(row=1, column=1, columnspan=2, sticky="ew", padx=12, pady=6)
        self.adv_body.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(self.adv_body, text="全量扫描间隔", font=FONT, text_color=TEXT_DIM,
                     fg_color="transparent").grid(row=2, column=0, sticky="w", padx=12, pady=12)

        ctk.CTkLabel(self.adv_body, text="组网 Auth Key", font=FONT, text_color=TEXT_DIM,
                     fg_color="transparent").grid(row=3, column=0, sticky="w", padx=12, pady=6)
        ctk.CTkEntry(
            self.adv_body, textvariable=self.var_ts_authkey, show="*", height=32,
            corner_radius=8, fg_color="#1B1D1F", border_color="#3A4044",
            border_width=1, text_color=TEXT, font=FONT_DIM,
            placeholder_text="内置组网免登录密钥（tskey-auth-…，可留空）",
            placeholder_text_color="#5C666B",
        ).grid(row=3, column=1, columnspan=2, sticky="ew", padx=12, pady=6)

        ctk.CTkLabel(self.adv_body, text="组网代理", font=FONT, text_color=TEXT_DIM,
                     fg_color="transparent").grid(row=4, column=0, sticky="w", padx=12, pady=(6, 14))
        ctk.CTkEntry(
            self.adv_body, textvariable=self.var_ts_proxy, height=32,
            corner_radius=8, fg_color="#1B1D1F", border_color="#3A4044",
            border_width=1, text_color=TEXT, font=FONT_DIM,
            placeholder_text="如 http://127.0.0.1:7897（内置组网控制通道用，可留空）",
            placeholder_text_color="#5C666B",
        ).grid(row=4, column=1, columnspan=2, sticky="ew", padx=12, pady=(6, 14))
        self.var_interval = ctk.StringVar(value="5 分钟")
        self.menu_interval = ctk.CTkOptionMenu(
            self.adv_body, values=[label for label, _ in INTERVAL_PRESETS],
            variable=self.var_interval, width=130, height=32, corner_radius=8,
            fg_color="#2C3033", button_color="#3A4044", button_hover_color="#454C50",
            dropdown_fg_color="#2C3033", dropdown_hover_color="#3A4044",
            text_color=TEXT, font=FONT, dynamic_resizing=False,
        )
        self.menu_interval.grid(row=2, column=1, sticky="w", padx=6, pady=12)

        self.var_autostart = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(
            self.adv_body, text="开机自动启动", variable=self.var_autostart, font=FONT,
            text_color=TEXT, progress_color=ACCENT, button_color=ACCENT,
            fg_color="#3A4044",
        ).grid(row=2, column=2, sticky="e", padx=16, pady=12)

        # ---- 底部操作栏 ----
        bar = ctk.CTkFrame(outer, fg_color="transparent")
        bar.grid(row=5, column=0, sticky="ew", padx=28, pady=(10, 24))
        self.lbl_save_status = ctk.CTkLabel(bar, text="", font=FONT_DIM,
                                            text_color=ACCENT, fg_color="transparent")
        self.lbl_save_status.pack(side="left")
        from .widgets import GradientButton

        GradientButton(bar, "保 存", width=132, height=42,
                       command=self._save).pack(side="right", padx=(10, 0))

        # 标签体系：注册卡片并显示默认页
        self._tab_cards = {"conn": conn, "pairs": pairs_card, "adv": adv_card}
        self._show_tab("pairs")
        ctk.CTkButton(
            bar, text="取消", width=100, height=38, corner_radius=10,
            fg_color="transparent", hover_color="#33393D", border_width=1,
            border_color="#454C50", text_color=TEXT_DIM, font=FONT,
            command=self.root.destroy,
        ).pack(side="right")

    def _card(self, parent, row: int, title: str, desc: str = "") -> ctk.CTkFrame:
        card = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14,
                            border_width=1, border_color=CARD_LINE)
        card.grid(row=row, column=0, sticky="ew", padx=28, pady=8)
        if title:
            ctk.CTkLabel(card, text=title, font=FONT_CARD, text_color=TEXT,
                         fg_color="transparent").grid(row=0, column=0, sticky="w", padx=16, pady=(14, 0))
            if desc:
                ctk.CTkLabel(card, text=desc, font=FONT_DIM, text_color=TEXT_DIM,
                             fg_color="transparent").grid(row=1, column=0, sticky="w", padx=16, pady=(2, 4))
        return card

    def _toggle_adv(self) -> None:
        if self.var_adv_open.get():
            self.adv_body.grid_forget()
            self.btn_adv.configure(text="高级设置   ▾")
            self.var_adv_open.set(False)
        else:
            self.adv_body.grid(row=1, column=0, sticky="ew", padx=4, pady=(0, 8))
            self.btn_adv.configure(text="高级设置   ▴")
            self.var_adv_open.set(True)

    def _show_tab(self, key: str) -> None:
        """分段标签切换：一次只显示一张卡片，布局清爽。"""
        self._tab_active = key
        for k, btn in self._tab_buttons.items():
            active = (k == key)
            btn.configure(
                fg_color=ACCENT_SOFT if active else "transparent",
                text_color=ACCENT if active else TEXT_DIM,
            )
        for k, card in self._tab_cards.items():
            if k == key:
                card.grid()
            else:
                card.grid_remove()
        if key == "adv" and not self.var_adv_open.get():
            self._toggle_adv()   # 进高级页自动展开内容

    def _form_row(self, parent, row: int, label: str, var: ctk.StringVar,
                  placeholder: str = "", show: str = "") -> None:
        ctk.CTkLabel(parent, text=label, font=FONT, text_color=TEXT_DIM,
                     fg_color="transparent").grid(row=row, column=0, sticky="w", padx=16, pady=6)
        ctk.CTkEntry(
            parent, textvariable=var, show=show, height=34, corner_radius=8,
            fg_color="#1B1D1F", border_color="#3A4044", border_width=1,
            text_color=TEXT, font=FONT, placeholder_text=placeholder,
            placeholder_text_color="#5C666B",
        ).grid(row=row, column=1, sticky="ew", padx=16, pady=6)

    # ================= 同步对列表 =================

    def _rebuild_pairs(self) -> None:
        for w in self.pairs_box.winfo_children():
            w.destroy()
        if not self.pairs:
            self.lbl_pair_hint.configure(text="还没有同步文件夹，点右边添加")
            return
        self.lbl_pair_hint.configure(text=f"共 {len(self.pairs)} 对")

        for idx, pair in enumerate(self.pairs):
            row = ctk.CTkFrame(self.pairs_box, fg_color=ROW, corner_radius=10)
            row.pack(fill="x", pady=4, padx=2)
            row.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(
                row, text=pair.local_path, font=FONT, text_color=TEXT,
                fg_color="transparent", anchor="w", justify="left",
                wraplength=360,
            ).grid(row=0, column=0, sticky="w", padx=(14, 6), pady=10)
            ctk.CTkLabel(row, text="→", font=FONT, text_color=ACCENT,
                         fg_color="transparent", width=22).grid(row=0, column=1, pady=10)
            ctk.CTkLabel(
                row, text=pair.normalized_remote(), font=FONT,
                text_color=TEXT_DIM, fg_color="transparent", anchor="w",
                justify="left", wraplength=170,
            ).grid(row=0, column=2, sticky="w", padx=(6, 2), pady=10)

            switch = ctk.CTkSwitch(
                row, text="", width=36, variable=ctk.BooleanVar(value=pair.enabled),
                progress_color=ACCENT, button_color=ACCENT, fg_color="#3A4044",
                command=lambda i=idx: self._toggle_pair(i),
            )
            switch.grid(row=0, column=3, padx=8, pady=10)

            ctk.CTkButton(
                row, text="✕", width=34, height=30, corner_radius=8,
                fg_color="transparent", hover_color="#44272A", text_color=DANGER,
                font=FONT, command=lambda i=idx: self._del_pair(i),
            ).grid(row=0, column=4, padx=(4, 10), pady=10)

    def _toggle_pair(self, idx: int) -> None:
        self.pairs[idx].enabled = not self.pairs[idx].enabled

    def _del_pair(self, idx: int) -> None:
        del self.pairs[idx]
        self._rebuild_pairs()

    def _add_pair(self) -> None:
        """双入口选择器：先问从哪一侧开始，然后各自走对应的浏览流程。"""
        win = ctk.CTkToplevel(self.root)
        win.title("添加同步文件夹")
        win.geometry("520x300")
        win.configure(fg_color=BG)
        win.resizable(False, False)
        win.transient(self.root.winfo_toplevel())
        win.grab_set()
        win.lift()
        from .branding import polish_window

        polish_window(win)

        ctk.CTkLabel(win, text="想从哪一侧开始？", font=FONT_TITLE, text_color=TEXT,
                     fg_color="transparent").pack(pady=(26, 2))
        ctk.CTkLabel(win, text="无论从哪边开始，建立后都是双向自动同步",
                     font=FONT_DIM, text_color=TEXT_DIM,
                     fg_color="transparent").pack(pady=(0, 16))

        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(pady=4)

        def card(parent, title, desc, command):
            c = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14,
                             border_width=1, border_color=CARD_LINE, width=216, height=140)
            c.pack(side="left", padx=10)
            c.pack_propagate(False)
            inner = ctk.CTkFrame(c, fg_color="transparent")
            inner.pack(expand=True)
            ctk.CTkLabel(inner, text=title, font=FONT_CARD, text_color=TEXT,
                         fg_color="transparent").pack(pady=(0, 4))
            ctk.CTkLabel(inner, text=desc, font=FONT_DIM, text_color=TEXT_DIM,
                         fg_color="transparent", wraplength=190,
                         justify="center").pack(padx=8)
            for w in (c, inner):
                w.bind("<Button-1>", lambda _e: command())
            for child in inner.winfo_children():
                child.bind("<Button-1>", lambda _e: command())

        def pick_local():
            win.destroy()
            self._add_from_local()

        def pick_nas():
            win.destroy()
            self._add_from_nas()

        card(row, "☁ → 本机", "选择 NAS 上的文件夹\n备份/同步到本地", pick_nas)
        card(row, "本机 → ☁", "选择本地的文件夹\n上传/同步到 NAS", pick_local)

        ctk.CTkButton(win, text="取消", width=100, height=32, corner_radius=8,
                      fg_color="transparent", hover_color=SURFACE_3, border_width=1,
                      border_color=CARD_LINE, text_color=TEXT_DIM, font=FONT,
                      command=win.destroy).pack(pady=(14, 18))

    def _connect_client(self, ok_cb, err_cb) -> None:
        """连接 WebDAV（后台线程），成功回调 client。"""
        cfg = self._collect()
        if not cfg.webdav.url:
            messagebox.showwarning(
                "还没配置 NAS", "请先填写 NAS 连接（服务器地址），才能浏览远端目录",
                parent=self.root)
            return
        from .webdav import connect_with_fallback

        self.lbl_conn_status.configure(text="正在连接 NAS…", text_color=TEXT_DIM)

        def work():
            try:
                client, _used = connect_with_fallback(
                    [cfg.webdav.url, cfg.webdav.url_backup],
                    cfg.webdav.username, cfg.webdav.password,
                    verify_ssl=cfg.webdav.verify_ssl,
                )
            except WebDavError as e:
                def bad():
                    self.lbl_conn_status.configure(text="")
                    messagebox.showerror("连接失败", str(e), parent=self.root)
                self.root.after(0, bad)
                return

            def good():
                self.lbl_conn_status.configure(text="")
                ok_cb(client)

            self.root.after(0, good)

        threading.Thread(target=work, daemon=True).start()

    def _add_from_local(self) -> None:
        """入口一：本地 → NAS（选本地目录，再选 NAS 目标）。"""
        local = filedialog.askdirectory(title="选择要同步的本地文件夹", parent=self.root)
        if not local:
            return

        def got_client(client):
            from .remote_picker import RemoteBrowserDialog

            dlg = RemoteBrowserDialog(self.root, client)
            if dlg.result is None:
                return
            remote = "/" + dlg.result if dlg.result else "/"
            self.pairs.append(SyncPair(local_path=local, remote_path=remote, enabled=True))
            self._rebuild_pairs()

        self._connect_client(got_client, None)

    def _add_from_nas(self) -> None:
        """入口二：NAS → 本地（选 NAS 目录，再定本地存放位置）。"""
        def got_client(client):
            from .remote_picker import RemoteBrowserDialog

            dlg = RemoteBrowserDialog(self.root, client)
            if dlg.result is None:
                return
            remote = "/" + dlg.result if dlg.result else "/"
            name = remote.strip("/").rsplit("/", 1)[-1] or "NAS同步"
            parent = filedialog.askdirectory(
                title="选择本地存放位置（将以该文件夹名建立子目录）", parent=self.root)
            if not parent:
                return
            local = str(Path(parent) / name)
            try:
                Path(local).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                messagebox.showerror("创建失败", f"无法建立本地目录：{e}", parent=self.root)
                return
            self.pairs.append(SyncPair(local_path=local, remote_path=remote, enabled=True))
            self._rebuild_pairs()

        self._connect_client(got_client, None)

    # ================= 表单往返 =================

    def _load_into_form(self) -> None:
        self.var_url.set(self.cfg.webdav.url)
        self.var_url_backup.set(self.cfg.webdav.url_backup)
        self.var_user.set(self.cfg.webdav.username)
        self.var_pass.set(self.cfg.webdav.password)
        self.var_verify_ssl.set(self.cfg.webdav.verify_ssl)
        self.var_ts_authkey.set(self.cfg.ts_authkey)
        self.var_ts_proxy.set(self.cfg.ts_proxy)
        self.var_autostart.set(self.cfg.autostart)
        # 间隔回显
        label = next((lb for lb, sec in INTERVAL_PRESETS if sec == self.cfg.interval_seconds), None)
        self.var_interval.set(label or f"{self.cfg.interval_seconds} 秒")

    def _collect(self) -> AppConfig:
        interval = next((sec for lb, sec in INTERVAL_PRESETS if lb == self.var_interval.get()), 60)
        return AppConfig(
            webdav=WebDavConfig(
                url=self.var_url.get().strip(),
                url_backup=self.var_url_backup.get().strip(),
                username=self.var_user.get().strip(),
                password=self.var_pass.get(),
                verify_ssl=bool(self.var_verify_ssl.get()),
            ),
            pairs=list(self.pairs),
            interval_seconds=interval,
            autostart=bool(self.var_autostart.get()),
            ts_authkey=self.var_ts_authkey.get().strip(),
            ts_proxy=self.var_ts_proxy.get().strip(),
        )

    # ================= 交互 =================

    def _test_conn(self) -> None:
        self.lbl_conn_status.configure(text="连接中…", text_color=TEXT_DIM)
        cfg = self._collect()

        def work():
            try:
                from .webdav import connect_with_fallback

                _client, used = connect_with_fallback(
                    [cfg.webdav.url, cfg.webdav.url_backup],
                    cfg.webdav.username, cfg.webdav.password,
                    verify_ssl=cfg.webdav.verify_ssl,
                )
                host = used.split("//", 1)[-1].split("/", 1)[0]
                msg, color = f"✓ 连接成功（{host}）", ACCENT
            except WebDavError as e:
                msg, color = f"✗ {str(e)[:48]}", DANGER
            self.root.after(0, lambda: self.lbl_conn_status.configure(text=msg, text_color=color))

        threading.Thread(target=work, daemon=True).start()

    def _save(self) -> None:
        cfg = self._collect()
        _set_autostart(cfg.autostart)
        save_config(cfg)
        if self.on_saved:
            self.on_saved(cfg)
        self.lbl_save_status.configure(text="✓ 已保存，后台同步自动生效")
        self.root.after(700, self.root.destroy)

    def run(self) -> None:
        if isinstance(self.root, ctk.CTk):
            self.root.mainloop()
        else:
            # 作为主窗口的子窗体：模态等待，事件循环继续跑动画
            self.root.grab_set()
            self.root.wait_window()


# ================= 系统集成 =================

def _set_autostart(enable: bool) -> None:
    """Windows 开机自启：写 HKCU Run 键。"""
    if sys.platform != "win32":
        return
    import winreg

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    app = "NasSyncHelper"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as k:
            if enable:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    # pythonw 不弹控制台窗口
                    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                    if not os.path.exists(pythonw):
                        pythonw = sys.executable
                    script = os.path.abspath(sys.argv[0])
                    cmd = f'"{pythonw}" "{script}"'
                winreg.SetValueEx(k, app, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, app)
                except FileNotFoundError:
                    pass
    except OSError:
        pass
