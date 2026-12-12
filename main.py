"""NAS 同步助手：托盘常驻，后台循环把本地文件夹和 NAS(WebDAV) 双向同步。

用法:
    python main.py            # 启动托盘 + 后台同步
    python main.py --once     # 只跑一轮同步然后退出（调试用）
    python main.py --settings # 直接打开设置窗口
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from nassync.config import app_data_dir, load_config, state_db_path
from nassync.engine import SyncEngine, SyncReport, pair_id_of
from nassync.state import StateDB
from nassync.webdav import WebDavClient, WebDavError, connect_with_fallback

log = logging.getLogger("nassync")

_MUTEX_NAME = "Local\\NasSyncSingleInstance"
_SHOW_EVENT_NAME = "Local\\NasSyncShowWindow"
_win_handles: list = []  # 防止句柄被 GC


def _acquire_single_instance() -> bool:
    """全局唯一实例；重复启动返回 False。"""
    if sys.platform != "win32":
        return True
    import ctypes

    k32 = ctypes.windll.kernel32
    mutex = k32.CreateMutexW(None, False, _MUTEX_NAME)
    _win_handles.append(mutex)
    if k32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        ev = k32.OpenEventW(0x0002, False, _SHOW_EVENT_NAME)  # EVENT_MODIFY_STATE
        if ev:
            k32.SetEvent(ev)   # 唤起已有实例的主窗口
            k32.CloseHandle(ev)
        return False
    return True


def _watch_show_event(service, home) -> None:
    """监听「唤起主窗口」事件（第二次启动时触发）。"""
    if sys.platform != "win32":
        return
    import ctypes

    k32 = ctypes.windll.kernel32
    ev = k32.CreateEventW(None, False, False, _SHOW_EVENT_NAME)  # 自动重置
    _win_handles.append(ev)
    while not service.stop_event.wait(1.0):
        if k32.WaitForSingleObject(ev, 500) == 0:  # WAIT_OBJECT_0
            home.show_threadsafe()


def _write_reports(reports: list[SyncReport]) -> str:
    """写同步记录 + 过长文件名清单，返回清单路径（无跳过时返回空串）。"""
    from nassync.config import app_data_dir

    base = app_data_dir()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")

    # ① 逐轮追加的同步记录（超 2MB 轮转，防无限膨胀）
    rec = base / "同步记录.log"
    try:
        if rec.exists() and rec.stat().st_size > 2 * 1024 * 1024:
            rec.replace(base / "同步记录.log.1")
    except OSError:
        pass
    with rec.open("a", encoding="utf-8") as f:
        for r in reports:
            f.write(f"[{stamp}] {r.pair_id.split('|')[0]}  {r.summary()}\n")

    # ② 过长文件名清单（每轮重写，始终是最新全量）
    skipped = [(a.relpath, a.detail) for r in reports for a in r.actions
               if a.kind == "skipped" and "过长" in a.detail]
    if not skipped:
        return ""
    reports_dir = base / "reports"
    reports_dir.mkdir(exist_ok=True)
    path = reports_dir / "过长文件名清单.txt"
    lines = [
        f"NAS 同步助手 - 无法同步的文件清单",
        f"生成时间：{stamp}",
        f"原因：文件名超出 NAS 文件系统 255 字节限制（UTF-8 中文约 83 个汉字）",
        f"处理建议：把下列文件改短文件名后，下一轮会自动同步",
        "",
    ]
    for rel, detail in sorted(skipped):
        name_bytes = len(rel.rsplit("/", 1)[-1].encode("utf-8"))
        lines.append(f"{rel}    （文件名 {name_bytes} 字节）")
    lines.append("")
    lines.append(f"共 {len(skipped)} 个文件")
    path.write_text("\n".join(lines), encoding="utf-8")
    return str(path)


def _summarize(reports: list[SyncReport]) -> str:
    ups = downs = dels = confs = skipped = 0
    for r in reports:
        for a in r.actions:
            if a.kind == "upload":
                ups += 1
            elif a.kind == "download":
                downs += 1
            elif a.kind in ("delete_local", "delete_remote"):
                dels += 1
            elif a.kind == "conflict":
                confs += 1
            elif a.kind == "skipped":
                skipped += 1
    if not (ups or downs or dels or confs or skipped):
        return "所有文件都是最新的"
    parts = [f"↑上传 {ups}"] if ups else []
    if downs:
        parts.append(f"↓下载 {downs}")
    if dels:
        parts.append(f"删除 {dels}")
    if confs:
        parts.append(f"冲突留档 {confs}")
    if skipped:
        parts.append(f"跳过 {skipped}（名字过长）")
    return "本轮同步：" + " · ".join(parts)


def setup_logging() -> None:
    from logging.handlers import RotatingFileHandler

    logfile = app_data_dir() / "nas-sync.log"
    # 5MB 轮转留 1 份备份：日志不能无限膨胀吃磁盘
    handlers: list[logging.Handler] = [RotatingFileHandler(
        logfile, maxBytes=5 * 1024 * 1024, backupCount=1, encoding="utf-8")]
    if sys.stdout is not None:  # pythonw / 无控制台模式下 stdout 为 None
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )

    def _thread_excepthook(args) -> None:
        # 任何线程的未捕获异常都进日志（无控制台时 stderr 是黑洞）
        log.error("线程 %s 崩溃:\n%s", args.thread.name,
                  "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))

    threading.excepthook = _thread_excepthook


class SyncService:
    """后台同步循环 + 运行状态，托盘、主界面、GUI 都通过它操作。"""

    def __init__(self):
        self.cfg = load_config()
        self.db = StateDB(state_db_path())
        self.paused = False
        self._force_full = False   # 设置变更/继续同步后强制来一轮全量
        self._force_deletes = False  # 「立即同步」= 确认执行被保险丝拦下的删除
        self.pair_stats: dict = {}   # {local_path: (文件数, 字节, 上轮摘要)}
        self.last_elapsed = 0.0      # 上轮耗时（秒）
        self.last_files = 0      # 上轮统计：文件数
        self.last_bytes = 0      # 上轮统计：占用字节
        self.tx_up = 0           # 今日上传计数
        self.tx_down = 0         # 今日下载计数
        self._feed_seq: int | None = None   # 变更通道基准（None=无通道，全量模式）
        self._last_full_scan = 0.0          # 上次全量扫描时间（兜底周期用）
        self._last_incomplete = False       # 上轮扫描不完整 → 尽快补扫
        self._incomplete_streak = 0         # 连续不完整次数（超限放弃快补，回常规节奏）
        self.stop_event = threading.Event()
        self.last_status = "就绪"
        self.last_error = ""
        self.phase = "idle"        # idle / syncing / paused / error / empty
        self.current_file = ""
        self.progress = -1.0
        self.last_summary = ""
        self.last_skipped: list[tuple[str, str, str]] = []  # (local_root, rel, 原因)
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._last_good_url = ""   # 粘性：上次成功的地址优先
        self.tray = None  # 由 main 注入
        from nassync.watcher import LocalWatcher

        self.watcher = LocalWatcher()
        self.tsnet = None   # EmbeddedTailscale 实例（run_loop 里启动）

    # ---------- 循环 ----------

    def run_loop(self) -> None:
        log.info("同步循环启动：本地事件驱动快路径 + 全量扫描")
        self._start_tsnet()
        self._start_watcher()
        last_full = 0.0
        first = True
        while not self.stop_event.is_set():
            # 每轮重读：设置里改了扫描间隔/文件夹立即生效
            full_interval = max(60, self.cfg.interval_seconds)
            try:
                if self.paused:
                    self.phase = "paused"
                else:
                    now = time.time()
                    # 失败/扫描不完整 → 下个 30 秒唤醒真正补一轮（不只是醒来看一眼）
                    retry_now = (self.phase == "error"
                                 or (self._last_incomplete and self._incomplete_streak <= 3))
                    if first or self._force_full or retry_now or (now - last_full) >= full_interval:
                        force = self._force_full
                        self._force_full = False
                        # 全量兜底：首轮/强制/距上次全量超 24h；其余先走变更通道
                        need_full = (first or force
                                     or (time.time() - self._last_full_scan) >= 86400.0)
                        if need_full or not self.sync_incremental():
                            self.sync_all()
                        last_full = time.time()
                        first = False
                    else:
                        dirty = self.watcher.drain()
                        if dirty:
                            self.sync_dirty(dirty)
            except Exception:
                # 同步线程绝不能无声死亡：记全栈、恢复状态、下轮继续
                log.exception("同步轮次发生未预期异常（已恢复，下轮继续）")
                self.phase = "error"
                self.last_error = "同步出现内部错误，详见日志"
                self.current_file = ""
            # 可被「立即同步」或文件事件提前唤醒；事件聚合期用短间隔快取
            remaining = max(5.0, full_interval - (time.time() - last_full))
            wait = 3.0 if self.watcher.pending() else min(30.0, remaining)
            if self.phase == "error" or self._last_incomplete:
                wait = min(wait, 30.0)   # 刚失败/扫描不完整（如隧道未热）：半分钟内补一轮
            self._wake.wait(timeout=wait)
            self._wake.clear()
        log.info("同步循环退出")

    def _start_tsnet(self) -> None:
        """启动组网：优先系统 Tailscale，否则用内置的（用户零安装）。"""
        try:
            import socket as _socket

            from nassync.tailscale_embedded import EmbeddedTailscale

            cfg = load_config()
            self.tsnet = EmbeddedTailscale(
                app_data_dir(), authkey=cfg.ts_authkey,
                hostname=_socket.gethostname().lower(), proxy=cfg.ts_proxy)
            self.tsnet.start()
        except Exception:
            log.exception("组网启动失败（不影响内网同步）")

    def ts_status(self) -> tuple[str, bool, str]:
        """给 UI 用：(模式描述, 是否连接, 详情)。"""
        if self.tsnet is None:
            return ("组网未启动", False, "")
        mode = {"system": "系统模式", "embedded": "内置模式"}.get(self.tsnet.mode, "不可用")
        try:
            text, ok = self.tsnet.status_text()
        except Exception:
            text, ok = "未知", False
        return (f"{mode} · {text}", ok, self.tsnet.mode)

    def _start_watcher(self) -> None:
        cfg = load_config()
        pairs = [(pair_id_of(p), p.local_path) for p in cfg.pairs if p.enabled and p.local_path]
        self.watcher.start(pairs, on_dirty=self._wake.set)

    def sync_dirty(self, dirty: dict[str, set[str]]) -> None:
        """事件驱动快路径：只同步变化的文件，不全盘扫描。"""
        with self._lock:
            cfg = load_config()
            self.cfg = cfg
            try:
                client, used = connect_with_fallback(
                    [cfg.webdav.url, cfg.webdav.url_backup],
                    cfg.webdav.username, cfg.webdav.password,
                    verify_ssl=cfg.webdav.verify_ssl, prefer_url=self._last_good_url,
                    socks=self.tsnet.socks_proxy if self.tsnet else "",
                )
                self._last_good_url = used
                engine = SyncEngine(client, self.db)
            except WebDavError as e:
                self._set_status(f"连接失败: {e}")
                return
            self.phase = "syncing"
            for pair in cfg.pairs:
                pid = pair_id_of(pair)
                rels = dirty.get(pid)
                if not rels or not pair.enabled:
                    continue
                rep = engine.sync_pair(pair, progress_cb=self._on_file_progress, only=rels)
                if rep.actions:
                    log.info("[快路径 %s] %s", Path(pair.local_path).name, rep.summary())
            self.current_file = ""
            self.phase = "idle"
            self._set_status(time.strftime("已同步 %H:%M:%S"))

    def seconds_to_next(self) -> int:
        """距下轮全量扫描的秒数（界面上报用）。"""
        try:
            interval = max(60, self.cfg.interval_seconds)
        except Exception:
            interval = 300
        if not self._last_full_scan:
            return interval
        return max(0, int(interval - (time.time() - self._last_full_scan)))

    def sync_all(self) -> None:
        with self._lock:
            _t0 = time.time()
            force_del, self._force_deletes = self._force_deletes, False
            cfg = load_config()
            self.cfg = cfg
            if not cfg.webdav.url:
                self.phase = "empty"
                self._set_status("未配置 NAS 连接")
                return
            try:
                client, used_url = connect_with_fallback(
                    [cfg.webdav.url, cfg.webdav.url_backup],
                    cfg.webdav.username, cfg.webdav.password,
                    verify_ssl=cfg.webdav.verify_ssl,
                    prefer_url=self._last_good_url,
                    socks=self.tsnet.socks_proxy if self.tsnet else "",
                )
                self._last_good_url = used_url
                engine = SyncEngine(client, self.db)
                # 变更通道基准取在扫描开始前：扫描期间的事件下轮增量处理，不丢
                try:
                    _ev, self._feed_seq, _ok = client.changes(None)
                    if not _ok:
                        self._feed_seq = None
                except Exception:
                    self._feed_seq = None
            except WebDavError as e:
                self.phase = "error"
                self.last_error = str(e)
                self._set_status(f"连接失败: {e}")
                return

            reports: list[SyncReport] = []
            active = [p for p in cfg.pairs if p.enabled and p.local_path]
            if not active:
                self.phase = "empty"
                self._set_status("没有启用的同步文件夹")
                return

            self.phase = "syncing"
            done_pairs = 0
            pair_root = {}
            for pair in active:
                pair_root[pair_id_of(pair)] = pair.local_path
                self._set_status(f"同步中: {Path(pair.local_path).name}")
                rep = engine.sync_pair(pair, progress_cb=self._on_file_progress,
                                      status_cb=self._set_scan_status,
                                      allow_big_deletes=force_del)
                reports.append(rep)
                done_pairs += 1
                self.progress = done_pairs / len(active) if active else -1
                log.info("[%s] %s", pair.local_path, rep.summary())

            self.current_file = ""
            self.progress = -1.0
            self.last_elapsed = time.time() - _t0
            self._last_full_scan = time.time()
            for r in reports:
                local = r.pair_id.split("|")[0]
                self.pair_stats[local] = (r.total_files, r.total_bytes, r.summary())
            self._apply_reports(reports, pair_root)

    def _apply_reports(self, reports: list[SyncReport], pair_root: dict) -> None:
        """一轮同步的收尾：账面汇总、清单、状态与界面。"""
        self._last_incomplete = any(r.incomplete for r in reports)
        self._incomplete_streak = (self._incomplete_streak + 1) if self._last_incomplete else 0
        self.last_files = max((r.total_files for r in reports), default=self.last_files)
        self.last_bytes = max((r.total_bytes for r in reports), default=self.last_bytes)
        for r in reports:
            for a in r.actions:
                if a.kind == "upload":
                    self.tx_up += 1
                elif a.kind == "download":
                    self.tx_down += 1
        self.last_skipped = [
            (pair_root.get(r.pair_id, ""), a.relpath, a.detail)
            for r in reports for a in r.actions
            if a.kind == "skipped" and "过长" in a.detail
        ]
        report_path = _write_reports(reports)
        self.last_summary = _summarize(reports)
        if report_path:
            self.last_summary += " · 清单已生成"
        bad = [r for r in reports if r.error]
        if bad:
            self.phase = "error"
            self.last_error = bad[0].error or ""
            self._set_status(f"同步失败: {bad[0].error[:40]}")
        else:
            self.phase = "idle"
            self.last_error = ""
            blocked = sum(r.deleted_blocked for r in reports)
            if blocked:
                self._set_status(f"⚠ 已拦截 {blocked} 个删除（防误删），确认后点「立即同步」执行")
            else:
                self._set_status(time.strftime("已同步 %H:%M:%S"))

    def sync_incremental(self) -> bool:
        """适配器变更通道：只同步上次以来变化的路径（秒级，省掉全量扫描）。

        返回 False 表示通道不可用/失效/变化太多，调用方应转全量兜底。
        """
        with self._lock:
            if self._feed_seq is None:
                return False
            cfg = load_config()
            self.cfg = cfg
            active = [p for p in cfg.pairs if p.enabled and p.local_path]
            try:
                client, used_url = connect_with_fallback(
                    [cfg.webdav.url, cfg.webdav.url_backup],
                    cfg.webdav.username, cfg.webdav.password,
                    verify_ssl=cfg.webdav.verify_ssl,
                    prefer_url=self._last_good_url,
                    socks=self.tsnet.socks_proxy if self.tsnet else "",
                )
                self._last_good_url = used_url
                events, seq, ok = client.changes(self._feed_seq)
            except Exception as e:
                log.info("变更通道不可用（%r），本轮走全量", e)
                return False
            if not ok:
                log.warning("变更通道失效（适配器重启/积压），转全量兜底")
                self._feed_seq = None
                return False
            self._feed_seq = seq
            if not events:
                self._set_status("已是最新")
                return True
            if len(events) > 150:
                # 事件风暴（大批量拷贝等）：全量比逐个 stat 更划算
                log.info("变更事件 %d 个，转全量更划算", len(events))
                self._feed_seq = None
                return False

            engine = SyncEngine(client, self.db)
            self.phase = "syncing"
            reports: list[SyncReport] = []
            pair_root: dict = {}
            for pair in active:
                root = pair.normalized_remote().strip("/")
                full_pair = False
                only: set[str] = set()
                dir_subs: set[str] = set()
                for p, is_dir in events:
                    if p.startswith(root + "/"):
                        rel = p[len(root) + 1:]
                    elif p == root or root.startswith(p + "/"):
                        full_pair = True
                        break
                    else:
                        continue
                    (dir_subs if is_dir else only).add(rel)
                if not full_pair:
                    # 目录级事件：账本子树 + 远端子树全纳入（防 inotify 漏事件）
                    for sub in dir_subs:
                        only.update(k for k in self.db.load(pair_id_of(pair))
                                    if k == sub or k.startswith(sub + "/"))
                        try:
                            ents, _ = client.walk(f"{root}/{sub}" if root else sub)
                            only.update(f"{sub}/{k}" for k in ents)
                        except WebDavError:
                            full_pair = True
                if full_pair or only:
                    pair_root[pair_id_of(pair)] = pair.local_path
                    rep = engine.sync_pair(
                        pair, progress_cb=self._on_file_progress,
                        status_cb=self._set_scan_status,
                        only=None if full_pair else only)
                    reports.append(rep)
                    log.info("[增量 %s] %s", pair.local_path, rep.summary())

            self.current_file = ""
            self.progress = -1.0
            if reports:
                self._apply_reports(reports, pair_root)
            else:
                self._set_status("已是最新")
            return True

    def _on_file_progress(self, rel: str, index: int, total: int,
                          kind: str, frac: float = 1.0) -> None:
        verb = {
            "upload": "↑ 上传",
            "download": "↓ 下载",
            "delete_local": "↓ 移入回收站",
            "delete_remote": "↑ 删除远端",
            "conflict": "◆ 处理冲突",
            "skipped": "⊘ 跳过",
        }.get(kind)
        if verb:
            short = rel if len(rel) < 30 else "…" + rel[-29:]
            self.current_file = f"{verb}  {short}（{index + 1}/{total}）"
        if total:
            self.progress = (index + max(0.0, min(1.0, frac))) / total

    def _set_scan_status(self, text: str) -> None:
        """扫描/比对阶段的进度文本，直接进界面副标题。"""
        self.current_file = text

    def sync_now(self) -> None:
        self._force_deletes = True   # 用户主动点的这轮 = 确认执行删除
        self._force_full = True
        self._wake.set()

    def toggle_pause(self) -> None:
        self.paused = not self.paused
        self.phase = "paused" if self.paused else "idle"
        if not self.paused:
            # 继续后立刻来一轮，不让用户对着界面干等下个周期
            self._force_full = True
            self._wake.set()
        self._set_status("已暂停" if self.paused else "已恢复")

    def reload_config(self) -> None:
        """设置保存后立即生效：重读配置、重建目录监听、唤醒循环马上同步。"""
        def work():
            self.cfg = load_config()
            try:
                self.watcher.stop()
            except Exception:
                pass
            self._start_watcher()
            self._force_full = True
            self._wake.set()
            log.info("配置已重载，按新配置立即同步")
        threading.Thread(target=work, daemon=True).start()

    def _set_status(self, text: str) -> None:
        self.last_status = text
        (log.warning if "失败" in text else log.info)("状态: %s", text)
        if self.tray:
            self.tray.set_status(text)

    def shutdown(self) -> None:
        self.stop_event.set()
        self._wake.set()
        try:
            self.watcher.stop()
        except Exception:
            pass
        try:
            if self.tsnet is not None:
                self.tsnet.stop()
        except Exception:
            pass
        self.db.close()


def open_first_sync_folder() -> None:
    cfg = load_config()
    for p in cfg.pairs:
        if p.local_path and os.path.isdir(p.local_path):
            if sys.platform == "win32":
                os.startfile(p.local_path)  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", p.local_path])
            else:
                subprocess.Popen(["xdg-open", p.local_path])
            return


def main() -> int:
    parser = argparse.ArgumentParser(description="NAS 同步助手")
    parser.add_argument("--once", action="store_true", help="只同步一轮后退出")
    parser.add_argument("--settings", action="store_true", help="打开设置窗口后退出")
    args = parser.parse_args()

    setup_logging()

    if not _acquire_single_instance():
        log.info("已有实例在运行，唤起其主窗口后退出")
        return 0

    if args.settings:
        from nassync.gui import SettingsWindow

        SettingsWindow().run()
        return 0

    service = SyncService()

    if args.once:
        service.sync_all()
        service.shutdown()
        return 0

    # ---- 主界面 + 托盘常驻 ----
    from nassync.home import HomeWindow
    from nassync.tray import TrayIcon

    def open_settings():
        from nassync.gui import SettingsWindow

        SettingsWindow(on_saved=lambda _cfg: service.reload_config(), master=home.root).run()

    home = HomeWindow(service, on_settings=open_settings)

    threading.Thread(target=_watch_show_event, args=(service, home), daemon=True).start()

    def on_exit():
        service.shutdown()
        home.destroy_threadsafe()

    def open_net_panel():
        from nassync.netpanel import NetPanel

        NetPanel.open(home.root, nas_hint="nas")

    tray = TrayIcon(
        on_show=home.show_threadsafe,
        on_settings=lambda: home.root.after(0, open_settings),
        on_net=lambda: home.root.after(0, open_net_panel),
        on_sync_now=service.sync_now,
        on_toggle_pause=service.toggle_pause,
        on_open_folder=open_first_sync_folder,
        on_exit=on_exit,
    )
    service.tray = tray

    threading.Thread(target=service.run_loop, daemon=True).start()
    threading.Thread(target=tray.run, daemon=True).start()
    log.info("主界面启动")
    home.run()
    service.shutdown()
    try:
        tray.stop()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
