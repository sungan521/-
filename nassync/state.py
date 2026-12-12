"""上次成功同步的快照，用于区分「新增」和「对端已删除」。"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from .config import state_db_path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS synced_files (
    pair_id      TEXT NOT NULL,
    relpath      TEXT NOT NULL,
    size         INTEGER NOT NULL,
    mtime_local  REAL NOT NULL,
    mtime_remote REAL NOT NULL,
    etag         TEXT DEFAULT '',
    PRIMARY KEY (pair_id, relpath)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS sync_meta (
    pair_id   TEXT PRIMARY KEY,
    last_run  REAL,
    last_error TEXT
) WITHOUT ROWID;
"""


class StateDB:
    def __init__(self, path: Path | None = None):
        self._conn = sqlite3.connect(str(path or state_db_path()), check_same_thread=False)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        self._autocommit = True

    def close(self) -> None:
        self._conn.close()

    def pair_counts(self) -> dict[str, int]:
        """每个 pair_id 的已同步文件数（界面数据卡用）。"""
        cur = self._conn.execute(
            "SELECT pair_id, COUNT(*) FROM synced_files GROUP BY pair_id")
        return {r[0]: int(r[1]) for r in cur.fetchall()}

    def begin_batch(self) -> None:
        """批量写入模式：提交节奏交给调用方（避免逐文件 fsync）。"""
        self._autocommit = False

    def commit(self) -> None:
        self._conn.commit()

    def _maybe_commit(self) -> None:
        if self._autocommit:
            self._conn.commit()

    # ---- 快照 ----

    def load(self, pair_id: str) -> dict[str, tuple[int, float, float, str]]:
        """{relpath: (size, mtime_local, mtime_remote, etag)}"""
        cur = self._conn.execute(
            "SELECT relpath, size, mtime_local, mtime_remote, etag "
            "FROM synced_files WHERE pair_id = ?",
            (pair_id,),
        )
        return {r[0]: (r[1], r[2], r[3], r[4]) for r in cur.fetchall()}

    def replace(self, pair_id: str, snapshot: dict[str, tuple[int, float, float, str]]) -> None:
        self._conn.execute("DELETE FROM synced_files WHERE pair_id = ?", (pair_id,))
        self._conn.executemany(
            "INSERT INTO synced_files (pair_id, relpath, size, mtime_local, mtime_remote, etag) "
            "VALUES (?,?,?,?,?,?)",
            [(pair_id, rel, s, ml, mr, e) for rel, (s, ml, mr, e) in snapshot.items()],
        )
        self._conn.commit()

    def upsert(self, pair_id: str, relpath: str, size: int,
               mtime_local: float, mtime_remote: float, etag: str = "") -> None:
        self._conn.execute(
            "INSERT INTO synced_files (pair_id, relpath, size, mtime_local, mtime_remote, etag) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(pair_id, relpath) DO UPDATE SET "
            "size=excluded.size, mtime_local=excluded.mtime_local, "
            "mtime_remote=excluded.mtime_remote, etag=excluded.etag",
            (pair_id, relpath, size, mtime_local, mtime_remote, etag),
        )
        self._maybe_commit()

    def delete(self, pair_id: str, relpath: str) -> None:
        self._conn.execute(
            "DELETE FROM synced_files WHERE pair_id = ? AND relpath = ?", (pair_id, relpath)
        )
        self._maybe_commit()

    # ---- 元信息 ----

    def set_meta(self, pair_id: str, last_error: str | None = None) -> None:
        self._conn.execute(
            "INSERT INTO sync_meta (pair_id, last_run, last_error) VALUES (?,?,?) "
            "ON CONFLICT(pair_id) DO UPDATE SET last_run=excluded.last_run, last_error=excluded.last_error",
            (pair_id, time.time(), last_error),
        )
        self._conn.commit()

    def get_meta(self, pair_id: str) -> tuple[float | None, str | None]:
        cur = self._conn.execute(
            "SELECT last_run, last_error FROM sync_meta WHERE pair_id = ?", (pair_id,)
        )
        row = cur.fetchone()
        return (row[0], row[1]) if row else (None, None)
