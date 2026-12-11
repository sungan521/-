"""本地文件监听：事件驱动的变更收集（微云式快路径）。

watchdog 用系统的 ReadDirectoryChangesW/inotify，成本远低于全量扫描。
事件先攒进脏集合（带防抖），同步线程来取走（drain）。
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("nassync.watcher")


class LocalWatcher:
    def __init__(self):
        self._lock = threading.Lock()
        self._dirty: dict[str, set[str]] = {}   # pair_id -> {rel, ...}
        self._roots: list[tuple[str, Path]] = []  # (pair_id, root)
        self._observer = None
        self._on_dirty = None
        self._last_event = 0.0

    def start(self, pairs, on_dirty) -> None:
        """pairs: [(pair_id, local_root), ...]；on_dirty() 在有新事件时被调用。"""
        self._on_dirty = on_dirty
        self._roots = [(pid, Path(root)) for pid, root in pairs if root and Path(root).is_dir()]
        if not self._roots:
            return
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError:
            log.warning("watchdog 未安装，退回全量扫描模式")
            return

        watcher_self = self

        class Handler(FileSystemEventHandler):
            def __init__(self, pair_id: str, root: Path):
                self.pair_id = pair_id
                self.root = root

            def on_any_event(self, event):
                try:
                    paths = [event.src_path]
                    if getattr(event, "dest_path", None):
                        paths.append(event.dest_path)
                    for raw in paths:
                        p = Path(raw)
                        if p.is_dir() and event.event_type != "moved":
                            continue
                        try:
                            rel = str(p.relative_to(self.root)).replace("\\", "/")
                        except ValueError:
                            continue
                        name = rel.rsplit("/", 1)[-1]
                        if name.startswith(".") or name.endswith((".tmp", ".part", "~")):
                            continue
                        watcher_self._add(self.pair_id, rel)
                except Exception:
                    pass

        try:
            from watchdog.observers import Observer

            obs = Observer()
            for pid, root in self._roots:
                obs.schedule(Handler(pid, root), str(root), recursive=True)
            obs.daemon = True
            obs.start()
            self._observer = obs
        except Exception as e:
            log.warning("文件监听启动失败（退回全量扫描）: %r", e)

    def _add(self, pair_id: str, rel: str) -> None:
        with self._lock:
            self._dirty.setdefault(pair_id, set()).add(rel)
        self._last_event = time.time()
        if self._on_dirty:
            try:
                self._on_dirty()
            except Exception:
                pass

    def pending(self) -> bool:
        """还有没取走的脏文件（事件聚合期用）。"""
        with self._lock:
            return bool(self._dirty)

    def drain(self, settle_seconds: float = 2.0) -> dict[str, set[str]]:
        """取走脏集合；事件风暴期稍等聚合，避免每个事件都触发一轮同步。"""
        if self._last_event and time.time() - self._last_event < settle_seconds:
            return {}
        with self._lock:
            out = self._dirty
            self._dirty = {}
        return out

    def stop(self) -> None:
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=3)
            except Exception:
                pass
