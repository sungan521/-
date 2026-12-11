"""双向同步引擎。

判定规则（以 state 里的上次成功同步快照为基准）：

| 本地 | 远端 | state | 动作 |
|------|------|-------|------|
| 有   | 无   | 无    | 上传（本地新增） |
| 有   | 无   | 有    | 删除本地（对端删了），进回收站 |
| 无   | 有   | 无    | 下载（远端新增） |
| 无   | 有   | 有    | 删除远端（本地删了） |
| 有   | 有   | —     | 只有一边变→单向覆盖；两边都变→冲突，新的做主文件，旧的改名留档 |
"""

from __future__ import annotations

import logging
import os
import shutil
import stat as statlib
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import SyncPair
from .state import StateDB
from .util import conflict_name, move_to_trash, rel_key, walk_local_files
from .webdav import RemoteEntry, WebDavClient, WebDavError

log = logging.getLogger("nassync.engine")

MTIME_TOL = 2.5  # HTTP Date 只有秒级，留点容差
NAME_MAX_BYTES = 240   # NAS 文件系统单文件名上限 255 字节（UTF-8），留余量
PATH_MAX_BYTES = 3000  # 相对路径总长上限（留余量）


def _path_limit_reason(rel: str) -> str | None:
    """Linux 文件系统按字节限长；中文 3 字节/字，超长文件名永远传不上 NAS。"""
    rel_b = rel.encode("utf-8")
    if len(rel_b) > PATH_MAX_BYTES:
        return "路径过长，NAS 无法存储"
    for seg in rel.split("/"):
        if len(seg.encode("utf-8")) > NAME_MAX_BYTES:
            return "文件名过长（NAS 文件名上限约 83 个汉字）"
    return None


@dataclass
class SyncAction:
    kind: str   # upload / download / delete_local / delete_remote / conflict
    relpath: str
    detail: str = ""


@dataclass
class SyncReport:
    pair_id: str
    actions: list[SyncAction] = field(default_factory=list)
    error: str | None = None

    def summary(self) -> str:
        if self.error:
            return f"失败: {self.error}"
        if not self.actions:
            return "已是最新"
        counts: dict[str, int] = {}
        for a in self.actions:
            counts[a.kind] = counts.get(a.kind, 0) + 1
        return "、".join(f"{k}×{v}" for k, v in counts.items())


def pair_id_of(pair: SyncPair) -> str:
    return f"{pair.local_path}|{pair.normalized_remote()}".lower()


def _local_unchanged(sig_now: tuple[int, float], sig_state: tuple[int, float]) -> bool:
    return sig_now[0] == sig_state[0] and abs(sig_now[1] - sig_state[1]) <= MTIME_TOL


def _remote_unchanged(entry: RemoteEntry, st_size: int, st_mtime: float, st_etag: str) -> bool:
    if entry.size != st_size:
        return False
    if st_etag and entry.etag and entry.etag == st_etag:
        return True
    if entry.mtime == 0 and not entry.etag:
        return True  # 服务器既不给时间也不给 etag，只能以大小为准，避免永久抖动
    return abs(entry.mtime - st_mtime) <= MTIME_TOL


class SyncEngine:
    def __init__(self, client: WebDavClient, db: StateDB):
        self.client = client
        self.db = db
        self.remote_root = ""

    # ------------------------------------------------------------------

    def sync_pair(self, pair: SyncPair, progress_cb=None,
                  only: set[str] | None = None) -> SyncReport:
        """only 非空时走快速通道：只检查/同步这些相对路径（事件驱动增量）。"""
        pid = pair_id_of(pair)
        report = SyncReport(pair_id=pid)
        local_root = Path(pair.local_path)
        self.remote_root = pair.normalized_remote().strip("/")

        if not local_root.is_dir():
            report.error = f"本地目录不存在: {local_root}"
            self.db.set_meta(pid, report.error)
            return report

        try:
            if only is not None:
                # 快速通道：逐个 stat，不扫全盘
                local = {}
                for rel in only:
                    lp = local_root / rel
                    try:
                        st_obj = lp.stat()
                        if statlib.S_ISREG(st_obj.st_mode):
                            local[rel] = (st_obj.st_size, st_obj.st_mtime)
                    except OSError:
                        pass
                remote: dict = {}
                remote_ok = True
                for rel in only:
                    try:
                        ent = self.client.stat(self._rpath(rel))
                    except WebDavError:
                        remote_ok = False
                        ent = None
                    if ent is not None and not ent.is_dir:
                        remote[rel] = ent
                local_ok = True
                allow_deletes = remote_ok
                all_rels = sorted(only)
            else:
                self.client.ensure_dir(self.remote_root)
                local, local_ok = walk_local_files(local_root)
                remote, remote_ok = self.client.walk(self.remote_root)
                # 任一端扫描不完整 → 本轮禁止删除传播（防止把「没扫到」当「已删除」）
                allow_deletes = local_ok and remote_ok
                all_rels = sorted(set(local) | set(remote) | set(self.db.load(pid)))
        except WebDavError as e:
            report.error = str(e)
            self.db.set_meta(pid, report.error)
            return report

        if not allow_deletes:
            log.warning("扫描不完整（本地=%s 远端=%s），本轮暂停删除操作", local_ok, remote_ok)

        state = self.db.load(pid)

        # 结束后要写回的新快照
        new_state: dict[str, tuple[int, float, float, str]] = {}

        total = len(all_rels)

        def make_notify(rel: str, i: int):
            def notify(kind: str, frac: float = 1.0) -> None:
                if progress_cb:
                    try:
                        progress_cb(rel, i, total, kind, frac)
                    except Exception:
                        pass
            return notify

        for i, rel in enumerate(all_rels):
            notify = make_notify(rel, i)
            try:
                self._sync_one(pair, pid, rel, local, remote, state, new_state,
                               report, notify, allow_deletes)
            except Exception as e:
                # 任何单个文件的意外异常都不允许杀死整轮同步
                log.warning("同步 %s 失败: %r", rel, e)
                report.actions.append(SyncAction("error", rel, str(e)))
                # 失败的文件保留旧 state，下轮重试
                if rel in state:
                    new_state[rel] = state[rel]

            # 逐文件落账：中途被杀也不丢进度，下轮接着干而不是从零重来
            if rel in new_state:
                s = new_state[rel]
                self.db.upsert(pid, rel, s[0], s[1], s[2], s[3])
            else:
                self.db.delete(pid, rel)

        if only is None:
            # 全量轮做一次归一化（清理两端都消失的行）；快速通道只动脏文件的账
            self.db.replace(pid, new_state)
        self.db.set_meta(pid, report.error)
        return report

    # ------------------------------------------------------------------

    def _sync_one(self, pair, pid, rel, local, remote, state, new_state,
                  report, notify, allow_deletes: bool = True) -> None:
        local_root = Path(pair.local_path)
        lp = local_root / rel
        l_sig = local.get(rel)
        r_ent = remote.get(rel)
        st = state.get(rel)

        # ---- 只在一边 ----
        if l_sig and not r_ent:
            if st:
                # 对端删了 → 本地进回收站
                if not allow_deletes:
                    notify("skipped")
                    report.actions.append(SyncAction("skipped", rel, "扫描不完整，本轮不执行删除"))
                    new_state[rel] = st
                    return
                notify("delete_local")
                if lp.exists():
                    move_to_trash(lp)
                report.actions.append(SyncAction("delete_local", rel, "对端已删除"))
            else:
                meta, reason = self._upload_tracked(rel, lp, l_sig, notify)
                if meta is None:
                    notify("skipped")
                    report.actions.append(SyncAction("skipped", rel, reason))
                    return
                notify("upload", 1.0)
                new_state[rel] = meta
                report.actions.append(SyncAction("upload", rel))
            return

        if r_ent and not l_sig:
            if st:
                # 本地删了 → 远端删
                if not allow_deletes:
                    notify("skipped")
                    report.actions.append(SyncAction("skipped", rel, "扫描不完整，本轮不执行删除"))
                    new_state[rel] = st
                    return
                notify("delete_remote")
                self.client.delete(self._rpath(rel))
                report.actions.append(SyncAction("delete_remote", rel, "本地已删除"))
            else:
                notify("download", 0.0)
                self.client.download(self._rpath(rel), lp,
                                     progress=self._byte_progress(notify, "download"))
                try:
                    os.utime(lp, (r_ent.mtime or time.time(), r_ent.mtime or time.time()))
                except OSError:
                    pass
                new_state[rel] = (r_ent.size, lp.stat().st_mtime, r_ent.mtime, r_ent.etag)
                report.actions.append(SyncAction("download", rel))
            return

        if not l_sig and not r_ent:
            return  # 只在 state 里，两端都没了，清掉即可

        # ---- 两边都有 ----
        l_now = (l_sig[0], l_sig[1])
        l_prev = (st[0], st[1]) if st else None
        l_changed = (l_prev is None) or not _local_unchanged(l_now, l_prev)
        r_changed = (st is None) or not _remote_unchanged(r_ent, st[0], st[2], st[3])

        if st and not l_changed and not r_changed:
            new_state[rel] = st
            return

        if l_changed and not r_changed:
            meta, reason = self._upload_tracked(rel, lp, l_sig, notify)
            if meta is None:
                notify("skipped")
                report.actions.append(SyncAction("skipped", rel, reason))
                return
            notify("upload", 1.0)
            new_state[rel] = meta
            report.actions.append(SyncAction("upload", rel, "本地有改动"))
            return

        if r_changed and not l_changed:
            notify("download", 0.0)
            self.client.download(self._rpath(rel), lp,
                                 progress=self._byte_progress(notify, "download"))
            try:
                os.utime(lp, (r_ent.mtime, r_ent.mtime))
            except OSError:
                pass
            new_state[rel] = (r_ent.size, lp.stat().st_mtime, r_ent.mtime, r_ent.etag)
            report.actions.append(SyncAction("download", rel, "远端有改动"))
            return

        # ---- 两边都变（或都没见过）----
        # 大小相同 → 视为同一份内容，直接对账。
        # 拷贝工具往往不保留 mtime（NAS 上传时间 vs 本地原始时间差几年），
        # 按时间判冲突会造成海量假冲突 + 全量重传（rsync --size-only 同款语义）。
        if l_sig[0] == r_ent.size:
            new_state[rel] = (l_sig[0], l_sig[1], r_ent.mtime, r_ent.etag)
            return
        if _path_limit_reason(rel) or _path_limit_reason(conflict_name(rel, "本机")):
            notify("skipped")
            report.actions.append(SyncAction("skipped", rel, "文件名过长，冲突无法留档，请手动处理"))
            return
        notify("conflict", 0.0)
        self._resolve_conflict(pair, rel, lp, l_sig, r_ent, new_state, report, notify)

    # ------------------------------------------------------------------

    def _resolve_conflict(self, pair, rel, lp, l_sig, r_ent, new_state, report, notify=None) -> None:
        """谁的新谁当主文件，旧的那侧改名留档。

        事务化顺序：先把「赢的版本」落到临时名/临时文件，再切换主文件名。
        中途任何一步失败都回滚，保证两边主文件不丢。
        """
        local_newer = l_sig[1] >= (r_ent.mtime or 0)

        if local_newer:
            # 本地为主：本地新版 → 临时名 → 挪正；远端旧版改名留档
            keep_rel = conflict_name(rel, "远端")
            tmp_rel = rel + ".nas-sync.tmp"
            etag = self.client.upload(self._rpath(tmp_rel), lp,
                                      progress=self._byte_progress(notify, "conflict"))
            try:
                self.client.move(self._rpath(rel), self._rpath(keep_rel))
                self.client.move(self._rpath(tmp_rel), self._rpath(rel))
            except WebDavError:
                try:
                    self.client.move(self._rpath(keep_rel), self._rpath(rel))
                except Exception:
                    pass
                try:
                    self.client.delete(self._rpath(tmp_rel))
                except Exception:
                    pass
                raise
            new_state[rel] = self._state_after_upload(rel, l_sig, etag)
            report.actions.append(SyncAction("conflict", rel, f"本地较新，远端旧版存为 {keep_rel}"))
        else:
            # 远端为主：远端新版 → 本地临时文件 → 挪正；本地旧版改名留档
            keep_rel = conflict_name(rel, "本机")
            keep_path = lp.parent / keep_rel
            tmp_path = lp.parent / (lp.name + ".nas-sync.tmp")
            self.client.download(self._rpath(rel), tmp_path,
                                 progress=self._byte_progress(notify, "conflict"))
            try:
                shutil.move(str(lp), str(keep_path))
            except OSError:
                tmp_path.unlink(missing_ok=True)
                raise
            try:
                tmp_path.replace(lp)
            except OSError:
                shutil.move(str(keep_path), str(lp))
                tmp_path.unlink(missing_ok=True)
                raise
            try:
                os.utime(lp, (r_ent.mtime, r_ent.mtime))
            except OSError:
                pass
            new_state[rel] = (r_ent.size, lp.stat().st_mtime, r_ent.mtime, r_ent.etag)
            report.actions.append(SyncAction("conflict", rel, f"远端较新，本机旧版存为 {keep_rel}"))

    def _rpath(self, rel: str) -> str:
        """相对路径 → 带远端根的 WebDAV 路径。"""
        key = rel_key(rel)
        return f"{self.remote_root}/{key}" if self.remote_root else key

    def _state_after_upload(self, rel: str, l_sig: tuple, etag: str) -> tuple:
        """上传后向 NAS 核对真实元信息记账。"""
        try:
            ent = self.client.stat(self._rpath(rel))
        except WebDavError:
            ent = None
        if ent is not None:
            return (l_sig[0], l_sig[1], ent.mtime or l_sig[1], ent.etag or etag)
        return (l_sig[0], l_sig[1], l_sig[1], etag)

    @staticmethod
    def _byte_progress(notify, kind: str):
        """字节级进度回调：让进度条在大文件传输中持续走动。"""
        if notify is None:
            return None
        return lambda done, total: notify(kind, (done / total) if total else 0.5)

    def _upload_tracked(self, rel: str, lp: Path, l_sig: tuple, notify=None) -> tuple:
        """上传并核账。返回 (state元组, None)；名字超长返回 (None, 原因)。"""
        reason = _path_limit_reason(rel)
        if reason:
            return None, reason
        etag = self.client.upload(self._rpath(rel), lp,
                                  progress=self._byte_progress(notify, "upload"))
        return self._state_after_upload(rel, l_sig, etag), None
