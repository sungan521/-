"""双向同步引擎。

判定规则（以 state 里的上次成功同步快照为基准）：

| 本地 | 远端 | state | 动作 |
|------|------|-------|------|
| 有   | 无   | 无    | 上传（本地新增） |
| 有   | 无   | 有    | 删除本地（对端删了），进回收站 |
| 无   | 有   | 无    | 下载（远端新增） |
| 无   | 有   | 有    | 删除远端（本地删了） |
| 有   | 有   | —     | 同名同修改时间→跳过；只有一边变→单向覆盖；两边都变→修改时间新的覆盖旧的（不留副本） |
"""

from __future__ import annotations

import logging
import os
import stat as statlib
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import SyncPair
from .state import StateDB
from .util import move_to_trash, rel_key, walk_local_files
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
    kind: str   # upload / download / delete_local / delete_remote / skipped
    relpath: str
    detail: str = ""


@dataclass
class SyncReport:
    pair_id: str
    actions: list[SyncAction] = field(default_factory=list)
    error: str | None = None
    deleted_blocked: int = 0   # 被批量删除保险丝拦下的删除数
    incomplete: bool = False   # 任一端扫描不完整（应尽快补扫）
    total_files: int = 0       # 本地文件总数（界面上报用）
    total_bytes: int = 0       # 本地占用字节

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
                  only: set[str] | None = None, status_cb=None,
                  allow_big_deletes: bool = False) -> SyncReport:
        """only 非空时走快速通道：只检查/同步这些相对路径（事件驱动增量）。

        status_cb(文本) 用于把「正在扫描/比对到哪了」回传给界面，让长等待可见。
        allow_big_deletes=True 时跳过批量删除保险丝（用户点「立即同步」确认后）。
        """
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
                if status_cb:
                    status_cb("正在扫描本地文件…")
                local, local_ok = walk_local_files(
                    local_root,
                    progress_cb=(lambda n: status_cb(f"正在扫描本地文件…已发现 {n} 个"))
                    if status_cb else None)
                if status_cb:
                    status_cb("正在扫描 NAS 文件列表…")
                remote, remote_ok = self.client.walk(
                    self.remote_root,
                    progress_cb=(lambda n: status_cb(f"正在扫描 NAS 文件列表…已发现 {n} 个"))
                    if status_cb else None)
                # 任一端扫描不完整 → 本轮禁止删除传播（防止把「没扫到」当「已删除」）
                allow_deletes = local_ok and remote_ok
                all_rels = sorted(set(local) | set(remote) | set(self.db.load(pid)))
                if status_cb:
                    status_cb(f"正在比对 {len(all_rels)} 个文件…")
        except WebDavError as e:
            report.error = str(e)
            self.db.set_meta(pid, report.error)
            return report

        if not allow_deletes:
            log.warning("扫描不完整（本地=%s 远端=%s），本轮暂停删除操作", local_ok, remote_ok)
        if not (local_ok and remote_ok):
            report.incomplete = True

        report.total_files = len(local)
        report.total_bytes = sum(v[0] for v in local.values())

        state = self.db.load(pid)

        # ---- 批量删除保险丝 ----
        # 单轮要删超过 50 个且超过总量 10%——很可能是误删/目录配错，先拦下。
        # 确认无误后点「立即同步」（allow_big_deletes）才会真正执行。
        if allow_deletes and not allow_big_deletes:
            planned_del = sum(
                1 for rel in all_rels
                if rel in state and ((rel in local) != (rel in remote))
            )
            if planned_del > 50 and planned_del > 0.10 * max(1, len(all_rels)):
                allow_deletes = False
                report.deleted_blocked = planned_del
                log.warning(
                    "本轮计划删除 %d 个文件（超安全阈值），已拦截防误删；确认后点「立即同步」执行",
                    planned_del)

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

        self.db.begin_batch()
        for i, rel in enumerate(all_rels):
            notify = make_notify(rel, i)
            if status_cb and i and i % 200 == 0:
                status_cb(f"正在比对 {i}/{total} 个文件…")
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

            # 逐文件落账（批量提交）：中途被杀最多丢一小批进度，下轮接着干
            if rel in new_state:
                s = new_state[rel]
                self.db.upsert(pid, rel, s[0], s[1], s[2], s[3])
            else:
                self.db.delete(pid, rel)
            if i and i % 200 == 0:
                self.db.commit()
        self.db.commit()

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
        # 方向：upload=本地为唯一真源（只推不拉）| download=远端为唯一真源（只拉不推）| both
        direction = getattr(pair, "direction", "both") or "both"
        push_only = direction == "upload"
        pull_only = direction == "download"

        # ---- 只在一边 ----
        if l_sig and not r_ent:
            if st:
                # 对端删了 → 双向/仅下载：本地进回收站；仅上传（备份）：本地是主，重新推上去
                if push_only:
                    meta, reason = self._upload_tracked(rel, lp, l_sig, notify)
                    if meta is None:
                        notify("skipped")
                        report.actions.append(SyncAction("skipped", rel, reason))
                        return
                    notify("upload", 1.0)
                    new_state[rel] = meta
                    report.actions.append(SyncAction("upload", rel, "远端已删除，按仅上传重新备份"))
                    return
                if not allow_deletes:
                    notify("skipped")
                    report.actions.append(SyncAction("skipped", rel, "本轮暂停删除（防误删保护）"))
                    new_state[rel] = st
                    return
                notify("delete_local")
                if lp.exists():
                    move_to_trash(lp)
                report.actions.append(SyncAction("delete_local", rel, "对端已删除"))
            elif not pull_only:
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
                # 本地删了 → 双向：远端删；仅上传（备份）：远端保留；仅下载：本地恢复
                if push_only:
                    new_state[rel] = st
                    return
                if not pull_only and not allow_deletes:
                    notify("skipped")
                    report.actions.append(SyncAction("skipped", rel, "本轮暂停删除（防误删保护）"))
                    new_state[rel] = st
                    return
                if not pull_only:
                    notify("delete_remote")
                    self.client.delete(self._rpath(rel))
                    report.actions.append(SyncAction("delete_remote", rel, "本地已删除"))
                    return
            if not push_only:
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
        # 同名、同大小、且修改时间接近 → 同一份文件，零传输直接对账。
        # 注意必须校验大小：只比时间会在「同步后 2.5 秒内又改了文件」时
        # 静默丢弃本地改动（数据丢失级 bug）。
        if r_ent.mtime and l_sig[0] == r_ent.size and abs(l_sig[1] - r_ent.mtime) <= MTIME_TOL:
            new_state[rel] = (l_sig[0], l_sig[1], r_ent.mtime, r_ent.etag)
            return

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
        # 内容确实不同：按修改时间留新弃旧，新者直接覆盖旧者，不留副本（省空间）
        # 时间差在 MTIME_TOL 内分不出先后（如同步后随即改动）→ 倾向上传，
        # 避免下载覆盖把本地刚做的改动静默吞掉。
        # 方向约束：仅上传＝本地是主（覆盖远端）；仅下载＝远端是主（覆盖本地）。
        if push_only or (not pull_only and l_sig[1] >= (r_ent.mtime or 0) - MTIME_TOL):
            meta, reason = self._upload_tracked(rel, lp, l_sig, notify)
            if meta is None:
                notify("skipped")
                report.actions.append(SyncAction("skipped", rel, reason))
                return
            notify("upload", 1.0)
            new_state[rel] = meta
            report.actions.append(SyncAction("upload", rel, "两边都改，本地较新，已覆盖远端"))
        else:
            notify("download", 0.0)
            self.client.download(self._rpath(rel), lp,
                                 progress=self._byte_progress(notify, "download"))
            try:
                os.utime(lp, (r_ent.mtime, r_ent.mtime))
            except OSError:
                pass
            new_state[rel] = (r_ent.size, lp.stat().st_mtime, r_ent.mtime, r_ent.etag)
            report.actions.append(SyncAction("download", rel, "两边都改，远端较新，已覆盖本地"))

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
